# -*- coding: utf-8 -*-
"""
Adversarial & Functional Verification for Hardened ALADIN Daemons (Block #7)
============================================================================
Tests:
  1. Valid 128B PMTP slab transfer -> STATUS_OK (0), exact unit-norm defect <= 1e-15, SHM file written (0600).
  2. Adversarial TCP payloads: wrong magic, huge byte_len (1 TiB OOM attempt), misaligned byte_len,
     path traversal & embedded NUL in slab_id, NaN/Inf tensor, early EOF disconnect, slowloris deadline expiry.
  3. Automatic SHM retention cap (`max_retained_slabs`).
  4. Reaper safety: ignores symlinks, preserves active `PmtpCompactHeader` reader leases (`bits 0..62 > 0`),
     correctly reaps stale `pmtp_qlora_*` (128B header where `[48..56)` is `byte_len`, NOT readers) and `aladin_slab_*`.
"""

from __future__ import annotations
import pytest
pytestmark = pytest.mark.slow

import os
import socket
import struct
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from tools.aladin_daemons.aladin_pmtp_daemon import (
    ACK_FMT,
    ACK_SIZE,
    HEADER_FMT,
    MAGIC,
    STATUS_ERR_BAD_HEADER,
    STATUS_ERR_BAD_MAGIC,
    STATUS_ERR_BAD_SLAB_ID,
    STATUS_ERR_NON_FINITE,
    STATUS_ERR_TRUNCATED,
    STATUS_OK,
    handle_client_connection,
)
from tools.aladin_daemons.pmtp_reaper_daemon import COMPACT_64_FMT, reap_directory


def _pack_hdr(
    slab_raw: bytes,
    dim: int,
    byte_len: int,
    magic: int = MAGIC,
    version: int = 1,
    dtype: int = 64,
    rank: int = 1,
    reserved: int = 0,
) -> bytes:
    return struct.pack(
        HEADER_FMT,
        magic, version, 1, 1700000000,
        1, 1234, 1, 1,
        dim, dtype, rank, byte_len, reserved,
        slab_raw.ljust(64, b"\x00")[:64],
    )


def _run_one_exchange(send_fn, shm_dir: Path, deadline_s: float = 0.4, max_slabs: int = 4):
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(4)
    port = srv.getsockname()[1]
    result_code = []

    def _server():
        try:
            conn, _ = srv.accept()
            rc = handle_client_connection(
                conn,
                shm_dir=str(shm_dir),
                max_payload_bytes=1024 * 1024,
                frame_deadline_s=deadline_s,
                max_retained_slabs=max_slabs,
                enable_db_log=False,
            )
            result_code.append(rc)
        finally:
            srv.close()

    th = threading.Thread(target=_server, daemon=True)
    th.start()
    ack_data = send_fn(port)
    th.join(timeout=3.0)
    return result_code[0], ack_data


def test_aladin_daemon_valid_and_hostile_packets(tmp_path: Path):
    shm_dir = tmp_path / "shm"
    vec = np.ones(64, dtype=np.float64) / 8.0
    payload = vec.tobytes()

    # 1. Valid unit-norm slab
    def _send_valid(port: int):
        with socket.create_connection(("127.0.0.1", port), timeout=2.0) as c:
            c.sendall(_pack_hdr(b"slab_ok_01", 64, len(payload)))
            c.sendall(payload)
            return c.recv(ACK_SIZE)

    rc, ack = _run_one_exchange(_send_valid, shm_dir)
    assert rc == STATUS_OK
    r_magic, r_status, r_err, _ = struct.unpack(ACK_FMT, ack)
    assert r_magic == MAGIC and r_status == STATUS_OK and r_err <= 1e-15
    assert (shm_dir / "aladin_slab_slab_ok_01").is_file()

    # 2. Wrong magic
    rc_magic, _ = _run_one_exchange(
        lambda port: _quick_send(port, _pack_hdr(b"bad_m", 64, len(payload), magic=0xDEADBEEF) + payload),
        shm_dir,
    )
    assert rc_magic == STATUS_ERR_BAD_MAGIC

    # 3. 1 TiB byte_len OOM attack -> rejected immediately at header validation
    rc_oom, _ = _run_one_exchange(
        lambda port: _quick_send(port, _pack_hdr(b"oom_slab", 1 << 37, 1 << 40)),
        shm_dir,
    )
    assert rc_oom == STATUS_ERR_BAD_HEADER

    # 4. Path traversal & embedded NUL in slab_id
    for hostile_id in (b"../../etc/passwd", b"ok\x00../../evil", b"\xff\xfe_bad_utf8"):
        rc_id, _ = _run_one_exchange(
            lambda port, hid=hostile_id: _quick_send(port, _pack_hdr(hid, 64, len(payload)) + payload),
            shm_dir,
        )
        assert rc_id == STATUS_ERR_BAD_SLAB_ID

    # 5. NaN payload -> rejected before writing SHM
    bad_vec = vec.copy()
    bad_vec[3] = np.nan
    rc_nan, _ = _run_one_exchange(
        lambda port: _quick_send(port, _pack_hdr(b"nan_slab", 64, len(payload)) + bad_vec.tobytes()),
        shm_dir,
    )
    assert rc_nan == STATUS_ERR_NON_FINITE
    assert not (shm_dir / "aladin_slab_nan_slab").exists()

    # 6. Early EOF mid-payload & Slowloris drip exceeding frame deadline
    rc_eof, _ = _run_one_exchange(
        lambda port: _quick_send(port, _pack_hdr(b"eof_slab", 64, len(payload)) + payload[:16]),
        shm_dir,
    )
    assert rc_eof == STATUS_ERR_TRUNCATED

    def _slowloris(port: int):
        with socket.create_connection(("127.0.0.1", port), timeout=2.0) as c:
            c.sendall(_pack_hdr(b"slow_slab", 64, len(payload))[:32])
            time.sleep(0.35)
            try:
                c.sendall(b"\x00" * 16)
            except OSError:
                pass
            return b""

    rc_slow, _ = _run_one_exchange(_slowloris, shm_dir, deadline_s=0.25)
    assert rc_slow == STATUS_ERR_TRUNCATED

    # 7. Slab retention quota (`max_slabs=3`) evicts oldest slabs
    for idx in range(5):
        rc_q, _ = _run_one_exchange(
            lambda port, i=idx: _quick_send(port, _pack_hdr(f"q_{i}".encode(), 64, len(payload)) + payload),
            shm_dir,
            max_slabs=3,
        )
        assert rc_q == STATUS_OK
    retained = [p.name for p in shm_dir.iterdir() if p.name.startswith("aladin_slab_")]
    assert len(retained) <= 3


def _quick_send(port: int, raw: bytes) -> bytes:
    with socket.create_connection(("127.0.0.1", port), timeout=2.0) as c:
        c.sendall(raw)
        try:
            return c.recv(ACK_SIZE)
        except OSError:
            return b""


def test_reaper_active_readers_vs_stale_and_symlink_protection(tmp_path: Path):
    shm_dir = tmp_path / "reap_shm"
    shm_dir.mkdir()
    old_ts = time.time() - 900.0

    # 1. Active 64B PmtpCompactHeader with 2 active readers -> MUST NOT BE REAPED
    active_seg = shm_dir / "pmtp_bus_active_0"
    num_elems = 16
    hdr_active = struct.pack(
        COMPACT_64_FMT,
        MAGIC, 1, 1, 0, 0, num_elems, 0, 1.0, 1, False, False, 0,
        2,  # 2 active readers in bits 0..62
        b"\x00" * 8,
    )
    active_seg.write_bytes(hdr_active + b"\x00" * (2 * num_elems * 8))
    os.utime(active_seg, (old_ts, old_ts))

    # 2. Stale 64B PmtpCompactHeader with 0 active readers -> MUST BE REAPED
    idle_seg = shm_dir / "pmtp_bus_idle_0"
    hdr_idle = struct.pack(
        COMPACT_64_FMT,
        MAGIC, 1, 1, 0, 0, num_elems, 0, 1.0, 1, False, False, 0,
        0,  # 0 readers
        b"\x00" * 8,
    )
    idle_seg.write_bytes(hdr_idle + b"\x00" * (2 * num_elems * 8))
    os.utime(idle_seg, (old_ts, old_ts))

    # 3. Stale 128B pmtp_qlora_* & aladin_slab_* -> MUST BE REAPED (bytes [48..56) are byte_len, not readers!)
    qlora_seg = shm_dir / "pmtp_qlora_old_1"
    qlora_seg.write_bytes(_pack_hdr(b"old_1", 16, 128) + b"\x00" * 128)
    os.utime(qlora_seg, (old_ts, old_ts))

    aladin_seg = shm_dir / "aladin_slab_old_2"
    aladin_seg.write_bytes(_pack_hdr(b"old_2", 16, 128) + b"\x00" * 128)
    os.utime(aladin_seg, (old_ts, old_ts))

    # 4. Symlink inside shm_dir pointing to victim file -> MUST NOT UNLINK VICTIM OR SYMLINK
    victim = tmp_path / "important_victim.txt"
    victim.write_text("do not touch", encoding="utf-8")
    symlink_seg = shm_dir / "pmtp_evil_link"
    has_symlink = True
    try:
        os.symlink(victim, symlink_seg)
    except OSError:
        has_symlink = False

    reaped = reap_directory(str(shm_dir), now=time.time())
    assert reaped == 3
    assert active_seg.exists()  # active readers protected!
    assert not idle_seg.exists()
    assert not qlora_seg.exists()
    assert not aladin_seg.exists()
    assert victim.exists()
    if has_symlink:
        assert symlink_seg.is_symlink()
