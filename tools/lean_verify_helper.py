"""External Lean 4 verifier helper isolated outside mthc.py to keep core AST subprocess-free."""

import subprocess
import time
from typing import Tuple


def run_lean_verifier(lean_path: str, timeout_s: int = 120) -> Tuple[int, float, str]:
    t0 = time.perf_counter()
    proc = subprocess.run(["lean", lean_path], capture_output=True, text=True, timeout=timeout_s)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    msg = (proc.stderr or proc.stdout or "").strip()
    return int(proc.returncode), elapsed_ms, msg
