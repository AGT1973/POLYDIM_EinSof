#!/usr/bin/env python3
import importlib.util
import json
import os
import pickle
import struct
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pmtp.pmtp_shm_bus import PmtpShmBus
from pmtp.pmtp_stiefel import PmtpStiefelAdapter


def main() -> None:
    rng = np.random.default_rng(2026)
    W, _, _, _ = PmtpStiefelAdapter.polar_safe_v2(rng.standard_normal((4096, 8)))
    flat = W.ravel()
    raw_bytes_len = W.nbytes  # 4096 * 8 * 8 = 262,144 B

    json_lat_ms = []
    json_bytes = 0
    for i in range(110):
        t0 = time.perf_counter()
        s = json.dumps(W.tolist())
        arr = np.asarray(json.loads(s), dtype=np.float64)
        dt = (time.perf_counter() - t0) * 1000.0
        if i >= 10:
            json_lat_ms.append(dt)
            json_bytes = len(s.encode("utf-8"))
        assert arr.shape == (4096, 8)
    json_tokens_est = round(json_bytes / 4.0)

    pipe_lines = [
        "import pickle, struct, sys",
        "while True:",
        "    hdr = sys.stdin.buffer.read(4)",
        "    if not hdr:",
        "        break",
        '    ln = struct.unpack("<I", hdr)[0]',
        "    arr = pickle.loads(sys.stdin.buffer.read(ln))",
        '    sys.stdout.buffer.write(struct.pack("<d", float(arr[0, 0])))',
        "    sys.stdout.buffer.flush()",
    ]
    p_pipe = subprocess.Popen([sys.executable, "-c", "\n".join(pipe_lines)], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    pipe_lat_ms = []
    try:
        for i in range(110):
            t0 = time.perf_counter()
            b = pickle.dumps(W, protocol=pickle.HIGHEST_PROTOCOL)
            p_pipe.stdin.write(struct.pack("<I", len(b)) + b)
            p_pipe.stdin.flush()
            _ = p_pipe.stdout.read(8)
            dt = (time.perf_counter() - t0) * 1000.0
            if i >= 10:
                pipe_lat_ms.append(dt)
    finally:
        p_pipe.stdin.close()
        p_pipe.wait(timeout=5)

    key = "bench_pmtp_key_2026"
    prefix = f"bench_{os.getpid()}"
    bus = PmtpShmBus(prefix=prefix, max_slabs=4, max_dim=4096 * 8, auth_key=key.encode())
    desc = bus.publish_tensor(flat)
    conn = bus.get_connection_descriptor(desc)
    shm_lines = [
        "import sys",
        f"sys.path.insert(0, {repr(str(ROOT))})",
        "from pmtp.pmtp_shm_bus import PmtpShmBus",
        f"bus = PmtpShmBus(prefix={repr(prefix)}, max_slabs=4, max_dim={4096*8}, auth_key={repr(key)}.encode())",
        "conn = sys.stdin.readline().strip()",
        "_ = bus.read_tensor(conn, verify_stiefel=False, verify_mac=True)",
        'sys.stdout.write("READY\\n"); sys.stdout.flush()',
        "for line in sys.stdin:",
        "    d = line.strip()",
        "    if not d: break",
        "    arr = bus.read_tensor(d, verify_stiefel=False, verify_mac=True)",
        '    sys.stdout.write(f"{arr.shape[0]}\\n"); sys.stdout.flush()',
        "bus.release_all()",
    ]
    p_shm = subprocess.Popen([sys.executable, "-c", "\n".join(shm_lines)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    shm_lat_ms = []
    try:
        p_shm.stdin.write(conn + "\n")
        p_shm.stdin.flush()
        assert p_shm.stdout.readline().strip() == "READY"
        sid = int(desc.split("_")[2])
        for i in range(110):
            t0 = time.perf_counter()
            bus.publish_snapshot_atomic(sid, flat)
            new_gen = bus.read_header(sid).generation
            cur_conn = f"PMTP://{bus.slabs[sid]['name']}/{sid}/{new_gen}"
            p_shm.stdin.write(cur_conn + "\n")
            p_shm.stdin.flush()
            ack = p_shm.stdout.readline().strip()
            dt = (time.perf_counter() - t0) * 1000.0
            assert ack == str(4096 * 8)
            if i >= 10:
                shm_lat_ms.append(dt)
    finally:
        p_shm.stdin.close()
        p_shm.wait(timeout=5)
        bus.cleanup()

    def pct(xs, q):
        xs_s = sorted(xs)
        return round(xs_s[min(len(xs_s) - 1, int(q * (len(xs_s) - 1)))], 4)

    report = {
        "matrix_shape": [4096, 8],
        "raw_bytes": raw_bytes_len,
        "iterations": 100,
        "external_systems_installed": {
            "pyarrow_plasma": importlib.util.find_spec("pyarrow") is not None,
            "ray": importlib.util.find_spec("ray") is not None,
            "iceoryx": False,
        },
        "json_1d": {
            "payload_bytes": json_bytes,
            "tokens_est": json_tokens_est,
            "p50_ms": pct(json_lat_ms, 0.50),
            "p99_ms": pct(json_lat_ms, 0.99),
        },
        "pickle_pipe_multiprocess": {
            "payload_bytes": len(pickle.dumps(W, protocol=pickle.HIGHEST_PROTOCOL)),
            "tokens_est": 0,
            "p50_ms": pct(pipe_lat_ms, 0.50),
            "p99_ms": pct(pipe_lat_ms, 0.99),
        },
        "pmtp_shm_bus_multiprocess": {
            "wire_descriptor_bytes": len(conn.encode("utf-8")),
            "tokens_est": 0,
            "p50_ms": pct(shm_lat_ms, 0.50),
            "p99_ms": pct(shm_lat_ms, 0.99),
        },
    }
    out_path = Path(os.environ.get("BENCH_OUT", str(ROOT.parent / "reports" / "bench_ipc_aladin_linux.json")))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
