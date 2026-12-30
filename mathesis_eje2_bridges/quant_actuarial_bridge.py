#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Mathesis Eje 2 Bridge 3: Quantitative Finance & Actuarial Manifold Engine
=========================================================================
- Exact Neumaier compensated summation for catastrophic-cancellation-free
  premium/claim/Monte Carlo aggregations.
- Grassmann Gr(k, D) & Stiefel St(k, D) covariance factor stabilization (O(k)-invariant).
- Deterministic Monte Carlo VaR / TVaR with fixed seed.
- Compiles factor matrices directly to native PE64 via mathesis2bin + mthc NEUMAIER_REDUCE.
"""

from __future__ import annotations

import math
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

import numpy as np

SUITE_ROOT = Path(__file__).resolve().parents[1]
MATHESIS_SRC = SUITE_ROOT / "src"
for p in (str(SUITE_ROOT), str(MATHESIS_SRC), str(Path(__file__).resolve().parent)):
    if p not in sys.path:
        sys.path.insert(0, p)

try:
    from mthc import compile_mathesis
except ImportError:
    from Mathesis.mthc import compile_mathesis
from mathesis2bin import compile_matrix_to_pe64
from pmtp.pmtp_admissibility import PmtpAdmissibilityGate


def neumaier_sum(values: np.ndarray) -> float:
    arr = np.asarray(values, dtype=np.float64).ravel()
    if not np.all(np.isfinite(arr)):
        raise ValueError("Non-finite value rejected by Neumaier accumulator")
    s = 0.0
    c = 0.0
    for x in arr:
        xf = float(x)
        t = s + xf
        if abs(s) >= abs(xf):
            c += (s - t) + xf
        else:
            c += (xf - t) + s
        s = t
    return float(s + c)


@dataclass
class ActuarialRiskReceipt:
    n_scenarios: int
    mean_loss_neumaier: float
    var_99: float
    tvar_99: float
    factor_stiefel_defect: float
    grassmann_stability_dist: float
    m2b_binary_bytes: int
    mthc_neumaier_exit_code: int


def run_quant_actuarial_pipeline(
    returns_matrix: np.ndarray,
    weights: np.ndarray,
    n_scenarios: int = 50000,
    k_factors: int = 4,
    seed: int = 20261204,
    work_dir: Optional[Path] = None,
) -> ActuarialRiskReceipt:
    """
    Evaluates portfolio covariance factors on St(k, D) / Gr(k, D) + Monte Carlo VaR/TVaR
    with Neumaier summation and native PE64 compilation via mathesis2bin + mthc.
    """
    R = np.asarray(returns_matrix, dtype=np.float64)
    w = np.asarray(weights, dtype=np.float64).ravel()
    if R.ndim != 2 or R.shape[0] < 4 or R.shape[1] < k_factors:
        raise ValueError("Invalid returns_matrix shape")
    if w.size != R.shape[1] or not np.all(np.isfinite(R)) or not np.all(np.isfinite(w)):
        raise ValueError("Non-finite returns or weights rejected")

    # Even D for mathesis2bin SSE2 2x FP64 register packing
    d = R.shape[1]
    if d % 2 != 0:
        raise ValueError("Asset dimension D must be even for SSE2 mathesis2bin kernel")

    # Empirical covariance & Stiefel factor basis (split-half Grassmann stability check)
    cov_full = np.cov(R, rowvar=False, ddof=1)
    eigvals, eigvecs = np.linalg.eigh(cov_full)
    idx = np.argsort(eigvals)[::-1][:k_factors]
    Q_full = PmtpAdmissibilityGate.canonical_gauge_fix(eigvecs[:, idx])
    stiefel_defect = float(np.linalg.norm(Q_full.T @ Q_full - np.eye(k_factors), ord="fro"))

    half = R.shape[0] // 2
    cov_h1 = np.cov(R[:half], rowvar=False, ddof=1)
    ev1, evec1 = np.linalg.eigh(cov_h1)
    Q_h1 = evec1[:, np.argsort(ev1)[::-1][:k_factors]]
    gate_verdict = PmtpAdmissibilityGate(grassmann_tol=2.0).evaluate(Q_h1, reference=Q_full, mode="grassmann_quotient")
    grass_dist = float(gate_verdict.grassmann_distance)

    # Positive-semidefinite clipped Cholesky for deterministic Monte Carlo
    evals_psd = np.maximum(eigvals, 1e-10)
    cov_psd = (eigvecs * evals_psd) @ eigvecs.T
    L = np.linalg.cholesky(cov_psd)
    rng = np.random.default_rng(seed)
    mu = np.mean(R, axis=0)
    Z = rng.standard_normal((n_scenarios, d))
    sim_returns = mu[None, :] + Z @ L.T
    losses = -(sim_returns @ w)

    mean_loss = neumaier_sum(losses) / float(n_scenarios)
    var_99 = float(np.percentile(losses, 99.0))
    tail = losses[losses >= var_99]
    tvar_99 = neumaier_sum(tail) / float(max(1, tail.size))

    m2b_bytes = 0
    mth_rc = 0
    if work_dir is not None:
        work_dir.mkdir(parents=True, exist_ok=True)
        # Compile real factor basis Q_full onto PE64 via mathesis2bin
        m2b_exe = work_dir / "quant_factors.exe"
        info = compile_matrix_to_pe64(Q_full, str(m2b_exe), slab_out_name=b"quant_slab.bin")
        m2b_bytes = int(info["file_bytes"])
        if sys.platform == "win32":
            p_m2b = subprocess.run([str(m2b_exe)], cwd=str(work_dir), stdin=subprocess.DEVNULL, capture_output=True, timeout=15)
            if p_m2b.returncode != 0:
                raise RuntimeError(f"quant_factors.exe failed: {p_m2b.stderr}")
        else:
            # Cross-OS slab write when host cannot execute Windows PE64 natively
            (work_dir / "quant_slab.bin").write_bytes(np.ascontiguousarray(Q_full.T, dtype="<f8").tobytes())

        # Compile & execute native NEUMAIER_REDUCE binary
        is_win = sys.platform == "win32"
        is_linux = sys.platform.startswith("linux")
        target = "win64" if is_win else "linux64"
        mth_exe = work_dir / ("quant_neumaier.exe" if is_win else "quant_neumaier")
        mth_src = "\n".join([
            f"ROT_LIE_SO|DEST=0x1000|D={max(8, d)}|SAGES=GAUSS",
            f"NEUMAIER_REDUCE|DEST=0x2000|A=0x1000|D={max(8, d)}",
            f"HALT_EQUILIBRIUM|DEST=0x1000|D={max(8, d)}",
        ])
        compile_mathesis(mth_src, str(mth_exe), target=target, emit_proof=False)
        mth_rc = subprocess.run([str(mth_exe)], stdin=subprocess.DEVNULL, capture_output=True, timeout=15).returncode if (is_win or is_linux) else 0

    return ActuarialRiskReceipt(
        n_scenarios=n_scenarios,
        mean_loss_neumaier=mean_loss,
        var_99=var_99,
        tvar_99=tvar_99,
        factor_stiefel_defect=stiefel_defect,
        grassmann_stability_dist=grass_dist,
        m2b_binary_bytes=m2b_bytes,
        mthc_neumaier_exit_code=mth_rc,
    )
