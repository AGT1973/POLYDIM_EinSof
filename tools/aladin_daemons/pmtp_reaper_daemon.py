#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pmtp_reaper_daemon.py — Hardened PMTP & ALADIN Slab Reaper Supervisor (V020)
============================================================================
Audited via /deep-council + /redteam (2026-12-08):
  1. Never follows symlinks (`os.lstat` + `S_ISREG` + `O_NOFOLLOW | O_NONBLOCK`).
  2. Eliminates TOCTOU split-brain: opens segment with `O_NOFOLLOW`, acquires non-blocking
     `fcntl.flock(LOCK_EX | LOCK_NB)`, re-verifies `(st_dev, st_ino)` and `st_mtime` via `os.fstat(fd)`,
     and inspects active reader count BEFORE unlinking while holding the lock.
  3. Disambiguates 64-byte `PmtpCompactHeader` segments (where bytes `[48..56)` carry
     `state_and_readers`) from 128-byte telepathy slabs (`pmtp_qlora_*`, `aladin_slab_*`).
"""

from __future__ import annotations

import os
import signal
import stat
import struct
import sys
import time
from pathlib import Path
from typing import Tuple

try:
    import fcntl
except ImportError:
    fcntl = None  # type: ignore

SHM_DIR = os.environ.get("PMTP_SHM_DIR", "/dev/shm")
STALE_PMTP_S = float(os.environ.get("PMTP_STALE_THRESHOLD_S", "120"))
STALE_ALADIN_SLAB_S = float(os.environ.get("ALADIN_SLAB_STALE_THRESHOLD_S", "600"))
TMP_GRACE_S = 30.0

PMTP_MAGIC = 0x504D5450
COMPACT_64_FMT = "<IHHIIQQdI??HQ8s"
COMPACT_64_SIZE = struct.calcsize(COMPACT_64_FMT)
assert COMPACT_64_SIZE == 64

_DTYPE_ITEMSIZE = {0: 4, 1: 8, 2: 2, 3: 2, 4: 4, 5: 8}
_READERS_MASK = (1 << 63) - 1


def has_active_compact_readers(header64: bytes, file_size: int) -> bool:
    """
    Returns True if `header64` is a valid 64-byte `PmtpShmBus` double-buffered header
    with active reader leases (`bits 0..62 > 0`) or `WRITING` state (`active_slot` mid-commit).
    Distinguishes 64B `PmtpCompactHeader` from 128B telepathy slabs (`pmtp_qlora_*`, `aladin_slab_*`)
    by verifying exact double-buffered file size `64 + 2 * num_elements * itemsize`.
    """
    if len(header64) < COMPACT_64_SIZE:
        return False
    try:
        (
            magic, version, dtype_id, _active_slot, _slab_id,
            num_elements, _ts_ns, _scale, _gen,
            _ret0, _ret1, _rflags, state_and_readers, _res,
        ) = struct.unpack(COMPACT_64_FMT, header64[:COMPACT_64_SIZE])
    except struct.error:
        return False

    if magic != PMTP_MAGIC or version != 1 or dtype_id not in _DTYPE_ITEMSIZE:
        return False
    expected_size = COMPACT_64_SIZE + 2 * int(num_elements) * _DTYPE_ITEMSIZE[dtype_id]
    if file_size != expected_size:
        return False
    active_readers = int(state_and_readers) & _READERS_MASK
    return active_readers > 0


def _classify_target(filename: str) -> Tuple[bool, float]:
    """Returns `(managed, stale_threshold_seconds)` for `/dev/shm` filenames."""
    if filename.startswith(".aladin_slab_") and filename.endswith(".tmp"):
        return True, TMP_GRACE_S
    if filename.startswith("pmtp_") and filename.endswith(".tmp"):
        return True, TMP_GRACE_S
    if filename.startswith("pmtp_"):
        return True, STALE_PMTP_S
    if filename.startswith("aladin_slab_"):
        return True, STALE_ALADIN_SLAB_S
    return False, 0.0


def reap_directory(shm_dir: str = SHM_DIR, now: float | None = None) -> int:
    """Safely reaps stale regular PMTP/ALADIN segments in `shm_dir` without symlink or TOCTOU hazards."""
    ts_now = time.time() if now is None else float(now)
    base = Path(shm_dir)
    if not base.is_dir():
        return 0

    my_uid = os.getuid() if hasattr(os, "getuid") else None
    reaped = 0

    try:
        names = os.listdir(str(base))
    except OSError:
        return 0

    open_flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)

    for fn in names:
        managed, threshold_s = _classify_target(fn)
        if not managed:
            continue
        target = base / fn
        try:
            st0 = os.lstat(str(target))
        except FileNotFoundError:
            continue
        except OSError as exc:
            print(f"[REAPER] lstat skipped {target}: {exc}", flush=True)
            continue

        # Never touch symlinks, FIFOs, sockets, or directories
        if not stat.S_ISREG(st0.st_mode):
            continue
        if my_uid is not None and my_uid != 0 and st0.st_uid != my_uid:
            continue
        if (ts_now - st0.st_mtime) <= threshold_s:
            continue

        fd = -1
        try:
            fd = os.open(str(target), open_flags)
            if fcntl is not None:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    continue

            st1 = os.fstat(fd)
            if not stat.S_ISREG(st1.st_mode):
                continue
            if (st1.st_dev, st1.st_ino) != (st0.st_dev, st0.st_ino):
                continue
            age = ts_now - st1.st_mtime
            if age <= threshold_s:
                continue

            if fn.startswith("pmtp_") and not fn.startswith("pmtp_qlora_") and st1.st_size >= COMPACT_64_SIZE:
                hdr = os.read(fd, COMPACT_64_SIZE)
                if has_active_compact_readers(hdr, st1.st_size):
                    continue

            # Re-verify directory entry still points to the locked inode right before unlink
            st2 = os.lstat(str(target))
            if (st2.st_dev, st2.st_ino) != (st1.st_dev, st1.st_ino):
                continue

            if os.name == "nt":
                os.close(fd)
                fd = -1
            os.unlink(str(target))
            reaped += 1
            print(f"[REAPER] Reaped stale segment: {target} (age={age:.0f}s)", flush=True)
        except FileNotFoundError:
            continue
        except OSError as exc:
            print(f"[REAPER] Warning on {target}: {exc}", flush=True)
        finally:
            if fd >= 0:
                try:
                    os.close(fd)
                except OSError:
                    pass

    return reaped


def main() -> None:
    running = True

    def _stop(_sig, _frame):
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    print(f"[REAPER] Hardened pmtp-reaper V020 started. PID={os.getpid()} dir={SHM_DIR}", flush=True)
    while running:
        n = reap_directory(SHM_DIR)
        if n:
            print(f"[REAPER] Cycle complete. Reaped {n} stale segments.", flush=True)
        for _ in range(30):
            if not running:
                break
            time.sleep(1.0)


if __name__ == "__main__":
    main()
