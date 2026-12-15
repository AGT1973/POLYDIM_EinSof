"""Neutral, reproducible local IPC & Stiefel projection benchmark.

Addresses external review P-01, P-07, P-12, P-19:
- Compares PMTP against fair local baselines (multiprocessing.shared_memory,
  binary pickle, and JSON over TCP loopback) on identical payloads.
- Reports P50, P95, P99, mean, min, max over measured iterations after warm-up.
- Computes effective throughput strictly from real bytes read/written (2 * nbytes / t).
- Separates control/transport latency (T_ipc) from geometric projection (T_proj).
"""

import csv
import json
import os
import pickle
import platform
import socket
import sys
import threading
import time
import multiprocessing as mp
from multiprocessing import shared_memory
from typing import Dict, List

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from pmtp.pmtp_shm_bus import PmtpShmBus
from pmtp.pmtp_stiefel import PmtpStiefelAdapter
from pmtp.pmtp_types import (
    HEADER_COMPACT_SIZE,
    derive_pmtp_key16,
    inspect_header_64b,
    pack_atelier_slab,
    verify_atelier_slab_mac64,
)


def percentile_stats(samples_us: List[float], payload_bytes: int) -> Dict[str, float]:
    arr = np.asarray(samples_us, dtype=np.float64)
    p50 = float(np.percentile(arr, 50))
    p95 = float(np.percentile(arr, 95))
    p99 = float(np.percentile(arr, 99))
    mean = float(np.mean(arr))
    # Bidirectional transfer (write + read) = 2 * payload_bytes
    eff_gbps_p50 = (2.0 * payload_bytes) / (p50 * 1e-6) / 1e9 if p50 > 0 else 0.0
    return {
        "n": int(arr.size),
        "p50_us": round(p50, 2),
        "p95_us": round(p95, 2),
        "p99_us": round(p99, 2),
        "mean_us": round(mean, 2),
        "min_us": round(float(np.min(arr)), 2),
        "max_us": round(float(np.max(arr)), 2),
        "eff_rw_gbps_p50": round(eff_gbps_p50, 4),
    }


def bench_json_tcp(vec: np.ndarray, warmup: int, trials: int) -> List[float]:
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    stop_flag = threading.Event()

    def echo_worker():
        conn, _ = srv.accept()
        with conn:
            while not stop_flag.is_set():
                hdr = conn.recv(4)
                if not hdr:
                    break
                length = int.from_bytes(hdr, "little")
                buf = bytearray()
                while len(buf) < length:
                    chunk = conn.recv(length - len(buf))
                    if not chunk:
                        break
                    buf.extend(chunk)
                _ = json.loads(buf.decode("utf-8"))
                conn.sendall(b"\x01")

    th = threading.Thread(target=echo_worker, daemon=True)
    th.start()
    cli = socket.create_connection(("127.0.0.1", port))
    samples = []
    try:
        for i in range(warmup + trials):
            t0 = time.perf_counter_ns()
            raw = json.dumps(vec.tolist()).encode("utf-8")
            cli.sendall(len(raw).to_bytes(4, "little") + raw)
            _ = cli.recv(1)
            dt_us = (time.perf_counter_ns() - t0) / 1e3
            if i >= warmup:
                samples.append(dt_us)
    finally:
        stop_flag.set()
        cli.close()
        srv.close()
    return samples


def bench_pickle_bytes(vec: np.ndarray, warmup: int, trials: int) -> List[float]:
    samples = []
    for i in range(warmup + trials):
        t0 = time.perf_counter_ns()
        blob = pickle.dumps(vec, protocol=pickle.HIGHEST_PROTOCOL)
        out = pickle.loads(blob)
        _ = out[0]
        dt_us = (time.perf_counter_ns() - t0) / 1e3
        if i >= warmup:
            samples.append(dt_us)
    return samples


def bench_raw_shm(vec: np.ndarray, warmup: int, trials: int) -> List[float]:
    shm = shared_memory.SharedMemory(create=True, size=vec.nbytes)
    try:
        dst = np.ndarray(vec.shape, dtype=vec.dtype, buffer=shm.buf)
        src_view = np.ndarray(vec.shape, dtype=vec.dtype, buffer=shm.buf)
        out = np.empty_like(vec)
        samples = []
        for i in range(warmup + trials):
            t0 = time.perf_counter_ns()
            np.copyto(dst, vec)
            np.copyto(out, src_view)
            dt_us = (time.perf_counter_ns() - t0) / 1e3
            if i >= warmup:
                samples.append(dt_us)
        return samples
    finally:
        shm.close()
        shm.unlink()


def bench_pmtp_shm(vec: np.ndarray, warmup: int, trials: int, verify_mac: bool = True) -> List[float]:
    bus = PmtpShmBus(max_slabs=4, max_dim=max(8192, vec.size))
    try:
        bus.allocate_tensor_slab(1, vec.size, dtype=np.float64, scale=1.0)
        samples = []
        for i in range(warmup + trials):
            t0 = time.perf_counter_ns()
            bus.publish_snapshot_atomic(1, vec)
            arr, _gen = bus.read_snapshot_leased(1, verify_mac=verify_mac)
            _ = arr[0]
            dt_us = (time.perf_counter_ns() - t0) / 1e3
            if i >= warmup:
                samples.append(dt_us)
        return samples
    finally:
        bus.cleanup()


def _cross_proc_consumer_worker(shm_name: str, total_bytes: int, key16: bytes, conn) -> None:
    """Independent OS process consumer: attaches SHM, copies private snapshot, verifies 64B ABI + SipHash-2-4 MAC64."""
    shm = shared_memory.SharedMemory(name=shm_name, create=False)
    try:
        conn.send(("READY", os.getpid()))
        while True:
            cmd = conn.recv()
            if cmd == "STOP":
                break
            # Private TOCTOU-safe snapshot copy + 64B ABI + keyed SipHash-2-4 MAC64 check
            snap = bytes(shm.buf[:total_bytes])
            _kind, hdr = inspect_header_64b(snap)
            ok, _hdr2 = verify_atelier_slab_mac64(snap, key16)
            if not ok:
                conn.send(("ERR_MAC", 0.0))
                break
            arr = np.frombuffer(snap[HEADER_COMPACT_SIZE:], dtype=np.float64)
            conn.send(("ACK", float(arr[0])))
    finally:
        shm.close()
        conn.close()


def bench_pmtp_cross_process_os_ipc(vec: np.ndarray, warmup: int, trials: int) -> tuple[List[float], int]:
    """True inter-process OS IPC between two distinct PIDs (framing + SHM write + Pipe sync + private snapshot + MAC64)."""
    payload_len = vec.nbytes
    total_bytes = HEADER_COMPACT_SIZE + payload_len
    key16 = derive_pmtp_key16(os.urandom(32))
    shm = shared_memory.SharedMemory(create=True, size=total_bytes)
    parent_conn, child_conn = mp.Pipe(duplex=True)
    ctx = mp.get_context("spawn")
    proc = ctx.Process(
        target=_cross_proc_consumer_worker,
        args=(shm.name, total_bytes, key16, child_conn),
        daemon=True,
    )
    proc.start()
    child_conn.close()
    samples: List[float] = []
    worker_pid = -1
    try:
        tag, worker_pid = parent_conn.recv()
        if tag != "READY" or worker_pid == os.getpid():
            raise RuntimeError(f"Cross-process worker failed to isolate PID (tag={tag}, pid={worker_pid})")
        D = int(vec.size)
        for i in range(warmup + trials):
            t0 = time.perf_counter_ns()
            framed = pack_atelier_slab(
                payload_bytes=vec.tobytes(),
                D=D,
                k=1,
                auth_key16=key16,
                sequence=i + 1,
            )
            shm.buf[:total_bytes] = framed
            parent_conn.send("STEP")
            ack_tag, first_val = parent_conn.recv()
            dt_us = (time.perf_counter_ns() - t0) / 1e3
            if ack_tag != "ACK" or abs(first_val - float(vec.ravel()[0])) > 1e-15:
                raise RuntimeError(f"Cross-process IPC verification failed: {ack_tag}")
            if i >= warmup:
                samples.append(dt_us)
        parent_conn.send("STOP")
        proc.join(timeout=5.0)
        return samples, int(worker_pid)
    finally:
        if proc.is_alive():
            proc.terminate()
            proc.join(timeout=2.0)
        parent_conn.close()
        shm.close()
        shm.unlink()


def bench_stiefel_ablation(D: int, k: int, trials: int = 50) -> Dict[str, dict]:
    rng = np.random.default_rng(42)
    X = rng.standard_normal((D, k), dtype=np.float64)
    # Deliberately mildly ill-conditioned test sample
    X[:, -1] = X[:, 0] + 1e-4 * X[:, -1]

    res = {}
    # 1. Column L2 norm only (no orthogonalization)
    t_l2 = []
    for _ in range(trials):
        t0 = time.perf_counter_ns()
        Y = X / np.linalg.norm(X, axis=0, keepdims=True)
        t_l2.append((time.perf_counter_ns() - t0) / 1e3)
    err = Y.T @ Y - np.eye(k)
    res["L2_column_norm"] = {
        **percentile_stats(t_l2, X.nbytes),
        "err_linf": float(np.max(np.abs(err))),
        "err_fro": float(np.linalg.norm(err, "fro")),
    }

    # 2. QR retraction
    t_qr = []
    for _ in range(trials):
        t0 = time.perf_counter_ns()
        Q, _R = np.linalg.qr(X, mode="reduced")
        t_qr.append((time.perf_counter_ns() - t0) / 1e3)
    err = Q.T @ Q - np.eye(k)
    res["QR_reduced"] = {
        **percentile_stats(t_qr, X.nbytes),
        "err_linf": float(np.max(np.abs(err))),
        "err_fro": float(np.linalg.norm(err, "fro")),
    }

    # 3. PMTP Polar QDWH/NS order-5
    t_pol = []
    for _ in range(trials):
        t0 = time.perf_counter_ns()
        W, _kappa, _r_rel, _status = PmtpStiefelAdapter.polar_safe_v2(X)
        t_pol.append((time.perf_counter_ns() - t0) / 1e3)
    err = W.T @ W - np.eye(k)
    res["PMTP_polar_safe_v2"] = {
        **percentile_stats(t_pol, X.nbytes),
        "err_linf": float(np.max(np.abs(err))),
        "err_fro": float(np.linalg.norm(err, "fro")),
    }
    return res


def main():
    rng = np.random.default_rng(20261206)
    warmup = 20
    trials = 200
    dims = [1024, 4096, 16384]

    report = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "environment": {
            "platform": platform.platform(),
            "processor": platform.processor(),
            "python": platform.python_version(),
            "numpy": np.__version__,
            "dtype": "float64",
            "warmup": warmup,
            "trials": trials,
        },
        "ipc_benchmarks": {},
        "stiefel_ablations": {},
    }

    csv_rows = []
    for D in dims:
        vec = rng.standard_normal(D, dtype=np.float64)
        vec /= np.linalg.norm(vec)
        nbytes = vec.nbytes
        xproc_samples, worker_pid = bench_pmtp_cross_process_os_ipc(vec, warmup, trials)
        methods = {
            "json_tcp_loopback": bench_json_tcp(vec, warmup, trials),
            "pickle_bytes_intraprocess": bench_pickle_bytes(vec, warmup, trials),
            "raw_shm_intraprocess_memcpy": bench_raw_shm(vec, warmup, trials),
            "pmtp_shm_intraprocess_seqlock_nomac": bench_pmtp_shm(vec, warmup, trials, verify_mac=False),
            "pmtp_shm_intraprocess_mac_seqlock": bench_pmtp_shm(vec, warmup, trials, verify_mac=True),
            "pmtp_shm_cross_process_os_ipc_mac": xproc_samples,
        }
        report["ipc_benchmarks"][str(D)] = {
            "payload_bytes": nbytes,
            "parent_pid": os.getpid(),
            "worker_pid": worker_pid,
            "methods": {},
        }
        for name, samples in methods.items():
            stats = percentile_stats(samples, nbytes)
            report["ipc_benchmarks"][str(D)]["methods"][name] = stats
            csv_rows.append({"D": D, "payload_bytes": nbytes, "method": name, **stats})
            print(f"D={D:<5} {name:<36} p50={stats['p50_us']:>8.2f}us p95={stats['p95_us']:>8.2f}us p99={stats['p99_us']:>8.2f}us rw_GBps={stats['eff_rw_gbps_p50']:.4f}")

    for D, k in [(1024, 8), (4096, 16)]:
        ab = bench_stiefel_ablation(D, k, trials=50)
        report["stiefel_ablations"][f"St({k},{D})"] = ab
        print(f"Ablation St({k},{D}):")
        for m, st in ab.items():
            print(f"  {m:<20} p50={st['p50_us']:>8.2f}us linf={st['err_linf']:.2e} fro={st['err_fro']:.2e}")

    out_json = os.path.join(os.path.dirname(os.path.abspath(__file__)), "benchmark_ipc_neutral_results.json")
    out_csv = os.path.join(os.path.dirname(os.path.abspath(__file__)), "benchmark_ipc_neutral_results.csv")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    with open(out_csv, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(csv_rows[0].keys()))
        w.writeheader()
        w.writerows(csv_rows)
    print(f"Saved: {out_json} & {out_csv}")


if __name__ == "__main__":
    main()
