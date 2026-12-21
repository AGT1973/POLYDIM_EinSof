"""External Lean 4 verifier helper isolated outside mthc.py to keep core AST subprocess-free."""

import pathlib
import subprocess
import time
from typing import Tuple


def run_lean_verifier(lean_path: str, timeout_s: int = 120) -> Tuple[int, float, str]:
    raw_path = str(lean_path or "").strip()
    if not raw_path or raw_path.startswith("-"):
        raise ValueError(f"Ruta Lean inválida (posible inyección de flag): {lean_path!r}")
    p = pathlib.Path(raw_path).resolve()
    if p.suffix.lower() != ".lean" or not p.is_file():
        raise ValueError(f"Se requiere archivo regular .lean existente: {lean_path!r}")
    t0 = time.perf_counter()
    proc = subprocess.run(["lean", str(p)], capture_output=True, text=True, timeout=timeout_s)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    msg = (proc.stderr or proc.stdout or "").strip()
    return int(proc.returncode), elapsed_ms, msg
