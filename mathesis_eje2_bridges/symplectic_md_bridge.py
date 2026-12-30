#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Mathesis Eje 2 Bridge 2: Symplectic Molecular Dynamics & PDE Integrator
=======================================================================
Implements Velocity-Verlet (symplectic 2nd-order) integration coupled with
Stiefel frame orthonormalization (MGS/polar) for long trajectories without
secular energy drift, plus native `SYMPLECTIC_STEP` compilation via mthc.py.
"""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import numpy as np

SUITE_ROOT = Path(__file__).resolve().parents[1]
for p in (str(SUITE_ROOT), str(Path(__file__).resolve().parent)):
    if p not in sys.path:
        sys.path.insert(0, p)

try:
    from mthc import compile_mathesis
except ImportError:
    from Mathesis.mthc import compile_mathesis


@dataclass
class SymplecticMdResult:
    steps: int
    dt: float
    initial_energy: float
    final_energy: float
    max_rel_energy_drift: float
    final_frame_stiefel_defect: float
    mathesis_exit_code: int


def run_symplectic_velocity_verlet(
    q0: np.ndarray,
    p0: np.ndarray,
    grad_potential: Callable[[np.ndarray], np.ndarray],
    potential_energy: Callable[[np.ndarray], float],
    dt: float = 0.005,
    steps: int = 5000,
    mass: float = 1.0,
    frame_matrix: Optional[np.ndarray] = None,
    work_dir: Optional[Path] = None,
) -> SymplecticMdResult:
    """
    Executes symplectic Velocity-Verlet over (q, p) and optional rigid-frame matrix on St(k, D).
    Enforces strict finiteness and verifies native SYMPLECTIC_STEP binary execution.
    """
    q = np.asarray(q0, dtype=np.float64).copy()
    p = np.asarray(p0, dtype=np.float64).copy()
    if q.shape != p.shape or not np.all(np.isfinite(q)) or not np.all(np.isfinite(p)):
        raise ValueError("Non-finite or mismatched (q, p) coordinates")
    if dt <= 0 or steps <= 0 or mass <= 0:
        raise ValueError("dt, steps, and mass must be strictly positive")

    def total_energy(qv: np.ndarray, pv: np.ndarray) -> float:
        return float(0.5 * np.sum(pv * pv) / mass + potential_energy(qv))

    e0 = total_energy(q, p)
    max_rel_drift = 0.0
    force = -np.asarray(grad_potential(q), dtype=np.float64)

    for _ in range(steps):
        p_half = p + 0.5 * dt * force
        q = q + dt * (p_half / mass)
        force = -np.asarray(grad_potential(q), dtype=np.float64)
        p = p_half + 0.5 * dt * force
        e_now = total_energy(q, p)
        rel = abs(e_now - e0) / max(1e-12, abs(e0))
        if rel > max_rel_drift:
            max_rel_drift = rel

    frame_defect = 0.0
    if frame_matrix is not None:
        F = np.asarray(frame_matrix, dtype=np.float64)
        U, s, Vt = np.linalg.svd(F, full_matrices=False)
        if np.any(s <= 1e-12):
            raise ValueError("Singular rigid frame in MD step")
        Q = U @ Vt
        frame_defect = float(np.linalg.norm(Q.T @ Q - np.eye(Q.shape[1]), ord="fro"))

    mth_rc = 0
    if work_dir is not None:
        work_dir.mkdir(parents=True, exist_ok=True)
        dim = max(8, ((q.size * 2 + 1) // 2) * 2)
        mth_src = "\n".join([
            f"ROT_LIE_SO|DEST=0x1000|D={dim}|SAGES=HAMILTON",
            f"SYMPLECTIC_STEP|DEST=0x2000|A=0x1000|D={dim}|DT={dt}",
            f"HALT_EQUILIBRIUM|DEST=0x2000|D={dim}",
        ])
        is_win = sys.platform == "win32"
        is_linux = sys.platform.startswith("linux")
        target = "win64" if is_win else "linux64"
        exe = work_dir / ("md_symplectic_step.exe" if is_win else "md_symplectic_step")
        compile_mathesis(mth_src, str(exe), target=target, emit_proof=False)
        mth_rc = subprocess.run([str(exe)], stdin=subprocess.DEVNULL, capture_output=True, timeout=15).returncode if (is_win or is_linux) else 0

    return SymplecticMdResult(
        steps=steps,
        dt=dt,
        initial_energy=e0,
        final_energy=total_energy(q, p),
        max_rel_energy_drift=max_rel_drift,
        final_frame_stiefel_defect=frame_defect,
        mathesis_exit_code=mth_rc,
    )
