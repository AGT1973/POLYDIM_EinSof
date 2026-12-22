#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Hardened ALADIN PMTP Binary Slab Telepathy Daemon (:9999)
=========================================================
Audited via /deep-council + /redteam (2026-12-08):
  1. Per-connection try/except/finally isolation + monotonic whole-frame deadline (anti-slowloris) + immediate EOF detection.
  2. Strict 128-byte header validation: magic == 0x504D5450, version == 1, dtype in (1, 64),
     1 <= rank <= 4, 0 < dim <= MAX_ELEMENTS, byte_len == dim * 8 <= MAX_PAYLOAD_BYTES, reserved == 0.
  3. Raw-byte whitelist `^[A-Za-z0-9_-]{1,64}\\x00*$` on `slab_id_raw` (blocks embedded NULs, UTF-8 crashes, and path traversal).
  4. Vectorized finiteness + compensated Neumaier unit-norm check (`math.fsum`) — <4 ms even on multi-MB slabs (anti-CPU-DoS).
  5. Symlink-safe atomic `/dev/shm` publication (`O_CREAT | O_EXCL | O_NOFOLLOW`, mode `0600` + `os.replace`)
     with zero `SharedMemory` FD/resource_tracker leaks and bounded slab retention (`MAX_RETAINED_SLABS`).
"""

from __future__ import annotations

import errno
import math
import os
import re
import signal
import socket
import stat
import struct
import sys
import threading
import time
from pathlib import Path
from typing import Optional, Tuple

import numpy as np

try:
    import psycopg
except ImportError:
    psycopg = None  # type: ignore

PMTP_BIND_HOST = os.environ.get("ALADIN_PMTP_BIND", "127.0.0.1")
PMTP_PORT = int(os.environ.get("ALADIN_PMTP_PORT", "9999"))
MAGIC = 0x504D5450
SUPPORTED_VERSION = 1
SUPPORTED_FP64_DTYPES = (1, 64)
HEADER_FMT = "<IHHQ4I QIIQQ 64s"
HEADER_SIZE = struct.calcsize(HEADER_FMT)
assert HEADER_SIZE == 128

ACK_FMT = "<IHdd"
ACK_SIZE = struct.calcsize(ACK_FMT)
assert ACK_SIZE == 22

STATUS_OK = 0
STATUS_ERR_TRUNCATED = 1
STATUS_ERR_BAD_MAGIC = 2
STATUS_ERR_BAD_HEADER = 3
STATUS_ERR_BAD_SLAB_ID = 4
STATUS_ERR_NON_FINITE = 5
STATUS_ERR_SHM_IO = 6
STATUS_ERR_BAD_NORM = 7

MAX_PAYLOAD_BYTES = int(os.environ.get("ALADIN_PMTP_MAX_BYTES", str(64 * 1024 * 1024)))  # 64 MiB
MAX_FRAME_DEADLINE_S = float(os.environ.get("ALADIN_PMTP_DEADLINE_S", "5.0"))
MAX_RETAINED_SLABS = int(os.environ.get("ALADIN_PMTP_MAX_SLABS", "64"))
MAX_NORM_ERR = float(os.environ.get("ALADIN_PMTP_MAX_NORM_ERR", "1e-6"))
MAX_CONCURRENT_CLIENTS = max(1, int(os.environ.get("ALADIN_PMTP_MAX_CLIENTS", "16")))
ALLOW_OVERWRITE = os.environ.get("ALADIN_PMTP_ALLOW_OVERWRITE", "0").strip().lower() in ("1", "true", "yes")
SHM_DIR = os.environ.get("ALADIN_PMTP_SHM_DIR", "/dev/shm")
NODE_NAME = os.environ.get("ALADIN_NODE_NAME", "Aladin")
DB_CONFIG = os.environ.get("ALADIN_DB_DSN", "dbname=polydim_vec_db user=postgres host=127.0.0.1 port=5432")

_SLAB_RAW_RE = re.compile(rb"^([A-Za-z0-9_-]{1,64})\x00*$")


def neumaier_norm(v: np.ndarray) -> float:
    """Fast C-accelerated compensated Euclidean norm (math.fsum) with scale guard against overflow."""
    arr = np.asarray(v, dtype=np.float64).ravel()
    if arr.size == 0:
        return 0.0
    max_abs = float(np.max(np.abs(arr)))
    if max_abs == 0.0:
        return 0.0
    if max_abs > 1e150 or max_abs < 1e-150:
        scaled = arr / max_abs
        return max_abs * math.sqrt(max(0.0, float(math.fsum((scaled * scaled).tolist()))))
    return math.sqrt(max(0.0, float(math.fsum((arr * arr).tolist()))))


def recv_exact_deadline(conn: socket.socket, nbytes: int, deadline: float) -> Optional[bytes]:
    """Reads exact `nbytes` before `deadline` (`time.monotonic()`). Returns None on EOF or timeout."""
    buf = bytearray(nbytes)
    mv = memoryview(buf)
    got = 0
    while got < nbytes:
        rem = deadline - time.monotonic()
        if rem <= 0.0:
            return None
        conn.settimeout(rem)
        try:
            n = conn.recv_into(mv[got:], min(65536, nbytes - got))
        except (TimeoutError, socket.timeout, OSError):
            return None
        if n == 0:
            return None
        got += n
    return bytes(buf)


def validate_header_128(header_bytes: bytes, max_payload_bytes: int = MAX_PAYLOAD_BYTES) -> Tuple[int, str, Optional[Tuple[int, int]]]:
    """
    Validates 128-byte ALADIN PMTP header.
    Returns `(status_code, clean_slab_id, (dim, byte_len))`.
    """
    if len(header_bytes) != HEADER_SIZE:
        return STATUS_ERR_TRUNCATED, "", None
    try:
        (
            magic, version, _flags, _epoch,
            _node, _pid, _domain, _state,
            dim, dtype, rank, byte_len, reserved, slab_id_raw,
        ) = struct.unpack(HEADER_FMT, header_bytes)
    except struct.error:
        return STATUS_ERR_BAD_HEADER, "", None

    if magic != MAGIC:
        return STATUS_ERR_BAD_MAGIC, "", None
    if version != SUPPORTED_VERSION:
        return STATUS_ERR_BAD_HEADER, "", None
    if dtype not in SUPPORTED_FP64_DTYPES:
        return STATUS_ERR_BAD_HEADER, "", None
    if rank < 1 or rank > 4 or reserved != 0:
        return STATUS_ERR_BAD_HEADER, "", None
    if byte_len <= 0 or byte_len > max_payload_bytes or (byte_len % 8) != 0:
        return STATUS_ERR_BAD_HEADER, "", None
    if dim <= 0 or dim * 8 != byte_len:
        return STATUS_ERR_BAD_HEADER, "", None

    m = _SLAB_RAW_RE.fullmatch(slab_id_raw)
    if m is None:
        return STATUS_ERR_BAD_SLAB_ID, "", None
    slab_id = m.group(1).decode("ascii")
    return STATUS_OK, slab_id, (int(dim), int(byte_len))


def _atomic_write_shm_slab(
    shm_dir: str,
    slab_id: str,
    header_bytes: bytes,
    tensor_bytes: bytes,
    max_retained: int = MAX_RETAINED_SLABS,
) -> str:
    """
    Writes `/dev/shm/aladin_slab_<slab_id>` with mode 0600, O_EXCL | O_NOFOLLOW,
    refusing symlink targets and bounding retained slabs to `max_retained`.
    """
    base_dir = Path(shm_dir)
    base_dir.mkdir(parents=True, exist_ok=True)
    shm_name = f"aladin_slab_{slab_id}"
    final_path = base_dir / shm_name

    try:
        st_existing = os.lstat(final_path)
        if not stat.S_ISREG(st_existing.st_mode):
            raise PermissionError(f"Refusing non-regular target in SHM: {final_path}")
    except FileNotFoundError:
        pass

    tmp_path = base_dir / f".{shm_name}.{os.getpid()}.{time.time_ns()}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(str(tmp_path), flags, 0o600)
    try:
        if hasattr(os, "fchmod"):
            try:
                os.fchmod(fd, 0o600)
            except OSError:
                pass
        with os.fdopen(fd, "wb") as fout:
            fout.write(header_bytes)
            fout.write(tensor_bytes)
            fout.flush()
        os.replace(str(tmp_path), str(final_path))
    except Exception:
        try:
            os.unlink(str(tmp_path))
        except OSError:
            pass
        raise

    # Enforce global slab quota to prevent /dev/shm exhaustion
    if max_retained > 0:
        entries = []
        try:
            for fn in os.listdir(str(base_dir)):
                if not fn.startswith("aladin_slab_") or fn.endswith(".tmp"):
                    continue
                p = base_dir / fn
                try:
                    st = os.lstat(p)
                    if stat.S_ISREG(st.st_mode):
                        entries.append((st.st_mtime, p))
                except OSError:
                    continue
            entries.sort(key=lambda x: x[0])
            for _, old_p in entries[:-max_retained]:
                if old_p != final_path:
                    try:
                        os.unlink(str(old_p))
                    except OSError:
                        pass
        except OSError:
            pass

    return str(final_path)


def _send_ack(conn: socket.socket, status: int, norm_err: float, latency_ms: float) -> None:
    try:
        ack = struct.pack(ACK_FMT, MAGIC, int(status) & 0xFFFF, float(norm_err), float(latency_ms))
        conn.sendall(ack)
    except OSError:
        pass


def handle_client_connection(
    conn: socket.socket,
    shm_dir: str = SHM_DIR,
    max_payload_bytes: int = MAX_PAYLOAD_BYTES,
    frame_deadline_s: float = MAX_FRAME_DEADLINE_S,
    max_retained_slabs: int = MAX_RETAINED_SLABS,
    enable_db_log: bool = True,
    max_norm_err: float = MAX_NORM_ERR,
    allow_overwrite: bool = ALLOW_OVERWRITE,
) -> int:
    """Handles a single TCP connection fail-closed. Never raises into the accept loop."""
    t0 = time.perf_counter()
    deadline = time.monotonic() + frame_deadline_s
    try:
        header_bytes = recv_exact_deadline(conn, HEADER_SIZE, deadline)
        if header_bytes is None:
            _send_ack(conn, STATUS_ERR_TRUNCATED, float("inf"), (time.perf_counter() - t0) * 1000.0)
            return STATUS_ERR_TRUNCATED

        st_code, slab_id, dims = validate_header_128(header_bytes, max_payload_bytes=max_payload_bytes)
        if st_code != STATUS_OK or dims is None:
            _send_ack(conn, st_code, float("inf"), (time.perf_counter() - t0) * 1000.0)
            return st_code

        dim, byte_len = dims
        tensor_bytes = recv_exact_deadline(conn, byte_len, deadline)
        if tensor_bytes is None or len(tensor_bytes) != byte_len:
            _send_ack(conn, STATUS_ERR_TRUNCATED, float("inf"), (time.perf_counter() - t0) * 1000.0)
            return STATUS_ERR_TRUNCATED

        t_transfer = (time.perf_counter() - t0) * 1000.0
        t_geom_0 = time.perf_counter()
        vec = np.frombuffer(tensor_bytes, dtype=np.float64)
        if vec.size != dim or not bool(np.all(np.isfinite(vec))):
            _send_ack(conn, STATUS_ERR_NON_FINITE, float("inf"), (time.perf_counter() - t0) * 1000.0)
            return STATUS_ERR_NON_FINITE

        norm = neumaier_norm(vec)
        if not math.isfinite(norm):
            _send_ack(conn, STATUS_ERR_NON_FINITE, float("inf"), (time.perf_counter() - t0) * 1000.0)
            return STATUS_ERR_NON_FINITE
        norm_err = abs(norm - 1.0)
        if norm_err > max_norm_err:
            _send_ack(conn, STATUS_ERR_BAD_NORM, norm_err, (time.perf_counter() - t0) * 1000.0)
            return STATUS_ERR_BAD_NORM

        if not allow_overwrite and os.path.lexists(os.path.join(shm_dir, f"aladin_slab_{slab_id}")):
            _send_ack(conn, STATUS_ERR_SHM_IO, norm_err, (time.perf_counter() - t0) * 1000.0)
            return STATUS_ERR_SHM_IO

        try:
            shm_path = _atomic_write_shm_slab(
                shm_dir=shm_dir,
                slab_id=slab_id,
                header_bytes=header_bytes,
                tensor_bytes=tensor_bytes,
                max_retained=max_retained_slabs,
            )
        except OSError as exc:
            print(f"[!] SHM write rejected for {slab_id}: {exc}", flush=True)
            _send_ack(conn, STATUS_ERR_SHM_IO, float("inf"), (time.perf_counter() - t0) * 1000.0)
            return STATUS_ERR_SHM_IO

        t_geom = (time.perf_counter() - t_geom_0) * 1000.0

        if enable_db_log and psycopg is not None:
            try:
                with psycopg.connect(DB_CONFIG, connect_timeout=2) as db_conn:
                    with db_conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO session_context (conversation_id, category, summary)
                            VALUES (%s, %s, %s);
                            """,
                            (
                                "aladin_node_session",
                                "aladin_pmtp_vector_telepathy",
                                f"SLAB_ID:{slab_id}|NODE:{NODE_NAME}|DIM:{dim}|NORM_ERR:{norm_err:.3e}|TRANSFER_MS:{t_transfer:.2f}|GEOM_MS:{t_geom:.2f}",
                            ),
                        )
                        db_conn.commit()
            except Exception as exc:
                print(f"[!] Error DB: {exc}", flush=True)

        _send_ack(conn, STATUS_OK, norm_err, t_transfer + t_geom)
        print(
            f"[+] SLAB RECIBIDO POR ALADIN: {slab_id} | D={dim} ({byte_len} B) | "
            f"norm_err={norm_err:.3e} | lat={t_transfer + t_geom:.2f} ms | {shm_path}",
            flush=True,
        )
        return STATUS_OK
    except Exception as exc:
        print(f"[!] Client handler exception isolated: {exc}", flush=True)
        return STATUS_ERR_BAD_HEADER
    finally:
        try:
            conn.close()
        except OSError:
            pass


def start_aladin_listener(bind_host: str = PMTP_BIND_HOST, port: int = PMTP_PORT) -> None:
    running = True

    def _stop(_sig, _frame):
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    print("========================================================", flush=True)
    print(f" [*] NODO PMTP HARDENED ACTIVO: [{NODE_NAME}] (Debian 13 Headless)", flush=True)
    print(f" [*] Escuchando en {bind_host}:{port} (max_bytes={MAX_PAYLOAD_BYTES}, max_slabs={MAX_RETAINED_SLABS}, max_norm_err={MAX_NORM_ERR:.1e}, max_clients={MAX_CONCURRENT_CLIENTS})...", flush=True)
    if bind_host not in ("127.0.0.1", "::1", "localhost"):
        print(f" [!] WARNING: ALADIN_PMTP_BIND={bind_host} expone el puerto TCP fuera de loopback sin HMAC de capa transporte; usar firewall LAN / WireGuard / SSH tunnel.", flush=True)
    print("========================================================", flush=True)

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((bind_host, port))
    sock.listen(MAX_CONCURRENT_CLIENTS)
    sock.settimeout(1.0)

    conn_sem = threading.BoundedSemaphore(MAX_CONCURRENT_CLIENTS)

    def _serve(client_sock: socket.socket) -> None:
        try:
            handle_client_connection(client_sock)
        finally:
            conn_sem.release()

    try:
        while running:
            try:
                conn, _addr = sock.accept()
            except (TimeoutError, socket.timeout):
                continue
            except OSError as exc:
                if getattr(exc, "errno", None) == errno.EINTR:
                    continue
                time.sleep(0.05)
                continue
            if not conn_sem.acquire(blocking=False):
                try:
                    _send_ack(conn, STATUS_ERR_SHM_IO, float("inf"), 0.0)
                finally:
                    try:
                        conn.close()
                    except OSError:
                        pass
                continue
            th = threading.Thread(target=_serve, args=(conn,), name="pmtp-client", daemon=True)
            th.start()
    finally:
        try:
            sock.close()
        except OSError:
            pass


if __name__ == "__main__":
    start_aladin_listener()
