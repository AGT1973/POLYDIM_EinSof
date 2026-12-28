import json
import os
import signal
import subprocess
import sys
import time
import unittest
from multiprocessing import shared_memory
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pmtp.pmtp_shm_bus import HEADER_COMPACT_SIZE, PmtpShmBus
from pmtp.pmtp_stiefel import PmtpStiefelAdapter


class TestMultiprocessShmHardening(unittest.TestCase):
    @pytest.mark.slow
    def test_cross_process_no_aliasing_and_anti_aba_and_toctou_mac(self):
        key = "pmtp_mp_hardening_key_2026"
        prefix = f"mp_{os.getpid()}"
        writer_lines = [
            "import json, os, sys",
            "import numpy as np",
            f"sys.path.insert(0, {repr(str(ROOT))})",
            "from pmtp.pmtp_shm_bus import PmtpShmBus",
            "from pmtp.pmtp_stiefel import PmtpStiefelAdapter",
            "rng = np.random.default_rng(123)",
            "W, _, _, _ = PmtpStiefelAdapter.polar_safe_v2(rng.standard_normal((256, 4)))",
            "vec = W[:, 0].copy()",
            f"bus = PmtpShmBus(prefix={repr(prefix)}, max_slabs=4, max_dim=1024, auth_key={repr(key)}.encode())",
            "desc = bus.publish_tensor(vec)",
            "conn = bus.get_connection_descriptor(desc)",
            'print(json.dumps({"writer_pid": os.getpid(), "conn": conn, "desc": desc}), flush=True)',
            "sys.stdin.readline()",
            "bus.cleanup()",
        ]
        reader_lines = [
            "import json, os, sys",
            "import numpy as np",
            f"sys.path.insert(0, {repr(str(ROOT))})",
            "from pmtp.pmtp_shm_bus import PmtpShmBus",
            "info = json.loads(sys.stdin.readline())",
            f"bus = PmtpShmBus(prefix={repr(prefix)}, max_slabs=4, max_dim=1024, auth_key={repr(key)}.encode())",
            'arr = bus.read_tensor(info["conn"], verify_stiefel=True, verify_mac=True)',
            "norm_err = abs(float(np.linalg.norm(arr)) - 1.0)",
            'print(json.dumps({"reader_pid": os.getpid(), "writer_pid": info["writer_pid"], "shape": list(arr.shape), "norm_err": norm_err}), flush=True)',
            "bus.release_all()",
        ]
        w_proc = subprocess.Popen(
            [sys.executable, "-c", "\n".join(writer_lines)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        try:
            line = w_proc.stdout.readline().strip()
            if not line:
                self.fail(f"Writer failed: {w_proc.stderr.read()}")
            w_info = json.loads(line)

            r_proc = subprocess.run(
                [sys.executable, "-c", "\n".join(reader_lines)],
                input=json.dumps(w_info) + "\n",
                capture_output=True, text=True, timeout=20,
            )
            self.assertEqual(r_proc.returncode, 0, msg=r_proc.stderr)
            r_info = json.loads(r_proc.stdout.strip())
            self.assertNotEqual(r_info["reader_pid"], r_info["writer_pid"])
            self.assertLess(r_info["norm_err"], 1e-12)

            parent_bus = PmtpShmBus(prefix=prefix, max_slabs=4, max_dim=1024, auth_key=key.encode())
            try:
                rng = np.random.default_rng(123)
                W, _, _, _ = PmtpStiefelAdapter.polar_safe_v2(rng.standard_normal((256, 4)))
                expected = W[:, 0]
                got = parent_bus.read_tensor(w_info["conn"], verify_stiefel=True, verify_mac=True)
                self.assertEqual(float(np.max(np.abs(got - expected))), 0.0)

                parts = w_info["conn"].split("/")
                bad_gen_conn = "/".join(parts[:-1] + [str(int(parts[-1]) + 99)])
                with self.assertRaises(RuntimeError):
                    parent_bus.read_tensor(bad_gen_conn, verify_stiefel=True, verify_mac=True)

                shm_name = parts[2]
                sid_num = int(parts[3])
                hdr_cur = parent_bus.read_header(sid_num)
                slot_off = HEADER_COMPACT_SIZE + hdr_cur.active_slot * parent_bus.slabs[sid_num]["payload_bytes"]
                shm_corrupt = parent_bus._open_shm_readonly_attached(shm_name)
                try:
                    shm_corrupt.buf[slot_off] ^= 0xFF
                finally:
                    shm_corrupt.close()
                with self.assertRaises(PermissionError):
                    parent_bus.read_tensor(w_info["conn"], verify_stiefel=False, verify_mac=True)
            finally:
                parent_bus.release_all()
        finally:
            try:
                w_proc.stdin.write("done\n")
                w_proc.stdin.flush()
                w_proc.wait(timeout=5)
            except Exception:
                w_proc.kill()
                w_proc.wait()

    @unittest.skipUnless(os.name == "posix" and os.path.isdir("/dev/shm"), "POSIX /dev/shm SIGKILL orphan reap test")
    def test_sigkill_orphan_slab_reaped_on_posix(self):
        prefix = f"kill_{os.getpid()}"
        key = "pmtp_kill_reap_key"
        writer_lines = [
            "import json, sys, time",
            "import numpy as np",
            f"sys.path.insert(0, {repr(str(ROOT))})",
            "from pmtp.pmtp_shm_bus import PmtpShmBus",
            f"bus = PmtpShmBus(prefix={repr(prefix)}, max_slabs=2, max_dim=256, lease_timeout_ms=200, auth_key={repr(key)}.encode())",
            "v = np.zeros(64, dtype=np.float64); v[0] = 1.0",
            "desc = bus.publish_tensor(v)",
            "conn = bus.get_connection_descriptor(desc)",
            "from multiprocessing import resource_tracker",
            "sid_w = int(desc.split('_')[2])",
            "resource_tracker.unregister(getattr(bus.slabs[sid_w]['shm'], '_name', '/' + bus.slabs[sid_w]['name']), 'shared_memory')",
            'print(json.dumps({"conn": conn}), flush=True)',
            "time.sleep(30)",
        ]
        w_proc = subprocess.Popen(
            [sys.executable, "-c", "\n".join(writer_lines)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        try:
            line = w_proc.stdout.readline().strip()
            if not line:
                self.fail(f"Writer failed: {w_proc.stderr.read()}")
            conn = json.loads(line)["conn"]
            shm_name = conn.split("/")[2]
            shm_path = Path("/dev/shm") / shm_name
            self.assertTrue(shm_path.exists())
        finally:
            os.kill(w_proc.pid, signal.SIGKILL)
            w_proc.wait(timeout=5)

        time.sleep(0.35)
        self.assertTrue(shm_path.exists(), "Orphan slab should still exist before reaper runs")
        reaper = PmtpShmBus(prefix=prefix, max_slabs=2, max_dim=256, lease_timeout_ms=100, auth_key=key.encode())
        try:
            reaped = reaper.reap_orphan_posix_slabs(prefix=prefix, ttl_seconds=0.1)
            self.assertGreaterEqual(reaped, 1)
            self.assertFalse(shm_path.exists())
        finally:
            reaper.cleanup()


if __name__ == "__main__":
    unittest.main()
