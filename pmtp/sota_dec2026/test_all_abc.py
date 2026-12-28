#!/usr/bin/env python3
"""
Dual-node verification suite for SOTA Dec 2026 modules A, B, C (plus Indefinite QR Prop 1).
Zero mocks. Strict fail-closed assertions. Emits structured JSON.
"""
from __future__ import annotations

import json
import math
import os
import platform
import statistics
import sys
import tempfile
import time
from pathlib import Path
import numpy as np

# Ensure local suite resolution on both Node 1 and ALADIN without hardcoded local drive paths
THIS_DIR = Path(__file__).resolve().parent if "__file__" in globals() else Path.cwd()
SUITE_ROOT = THIS_DIR.parents[1]
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))
if str(SUITE_ROOT) not in sys.path:
    sys.path.insert(0, str(SUITE_ROOT))

from polar_res_sym_fast import polar_retract_sym_res
from colors_lora_consolidator import ColorsLoRAConsolidator
from quantum_lpdo_cz_audit import run_untwirled_cz_diagnostic

try:
    from pmtp_stiefel import PmtpStiefelAdapter
    HAS_PMTP_STIEFEL = True
except Exception:
    HAS_PMTP_STIEFEL = False

try:
    from remediated_polar_retraction import remediated_polar_retraction
    HAS_REMEDIATED = True
except Exception:
    HAS_REMEDIATED = False


def bench(fn, warmup: int = 2, reps: int = 5):
    res = None
    for _ in range(warmup):
        res = fn()
    ts = []
    for _ in range(reps):
        t0 = time.perf_counter_ns()
        res = fn()
        ts.append((time.perf_counter_ns() - t0) / 1e6)
    return round(statistics.median(ts), 3), res


def test_a_polar(rng: np.random.Generator):
    results = []
    for D, k, noise in [(4096, 64, 0.05), (4096, 128, 0.05), (16384, 64, 0.05)]:
        Q0, _ = np.linalg.qr(rng.standard_normal((D, k)))
        X = Q0 + noise * rng.standard_normal((D, k)) / math.sqrt(D)
        ms_a, (Ya, defa, ita, sta) = bench(lambda: polar_retract_sym_res(X))
        assert defa <= 1e-12, f"A failed Stiefel bound: {defa}"
        entry = {
            "shape": f"{D}x{k}",
            "A_sym_res": {"ms": ms_a, "def": defa, "iters": ita, "status": sta},
        }
        if HAS_PMTP_STIEFEL:
            ms_p, (Yp, _, _, stp) = bench(lambda: PmtpStiefelAdapter.polar_safe_v2(X))
            defp = float(np.linalg.norm(np.eye(k) - Yp.T @ Yp, ord="fro"))
            entry["baseline_polar_safe_v2"] = {"ms": ms_p, "def": defp, "status": stp}
            entry["speedup_vs_polar_safe_v2"] = round(ms_p / ms_a, 2)
        if HAS_REMEDIATED:
            ms_r, (Yr, defr) = bench(lambda: remediated_polar_retraction(X))
            entry["baseline_remediated"] = {"ms": ms_r, "def": float(defr)}
            entry["speedup_vs_remediated"] = round(ms_r / ms_a, 2)
        results.append(entry)

    # Hostile adversarial cases (Rule 15)
    D, k = 128, 16
    U_ill, _ = np.linalg.qr(rng.standard_normal((D, k)))
    V_ill, _ = np.linalg.qr(rng.standard_normal((k, k)))
    X_ill_rot = U_ill @ np.diag(np.logspace(0, -5, k)) @ V_ill.T  # rotated ill-conditioned!
    hostile_cases = [
        ("scale_1e6", rng.standard_normal((D, k)) * 1e6),
        ("scale_1e-6", rng.standard_normal((D, k)) * 1e-6),
        ("rotated_ill_cond_1e5", X_ill_rot),
    ]
    hostile_out = {}
    for name, M in hostile_cases:
        Y, df, it, st = polar_retract_sym_res(M)
        assert np.all(np.isfinite(Y)) and df <= 1e-12, f"Hostile {name} failed: def={df}, st={st}"
        hostile_out[name] = {"def": df, "iters": it, "status": st, "pass": True}

    # Fail-closed rejections
    X_nan = np.eye(16, 4); X_nan[0, 0] = np.nan
    _, _, _, st_nan = polar_retract_sym_res(X_nan)
    assert st_nan == "REJECTED_NON_FINITE"

    X_inf = np.eye(16, 4); X_inf[1, 1] = np.inf
    _, _, _, st_inf = polar_retract_sym_res(X_inf)
    assert st_inf == "REJECTED_NON_FINITE"

    X_zero = np.zeros((16, 4))
    _, _, _, st_zero = polar_retract_sym_res(X_zero)
    assert st_zero == "REJECTED_ZERO_OR_UNDERFLOW"

    d_lt_k_rejected = False
    try:
        polar_retract_sym_res(np.ones((4, 8)))
    except ValueError:
        d_lt_k_rejected = True
    assert d_lt_k_rejected

    # Verify opt-in PmtpStiefelAdapter wiring when available
    adapter_opt_in = None
    if HAS_PMTP_STIEFEL:
        ad_default = PmtpStiefelAdapter(256, 32, seed=7, use_sym_res=False)
        ad_fast = PmtpStiefelAdapter(256, 32, seed=7, use_sym_res=True)
        d_def = ad_default.compute_orthogonality_defect()
        d_fast = ad_fast.compute_orthogonality_defect()
        assert d_def <= 1e-13 and d_fast <= 1e-13, f"Adapter defect: default={d_def}, fast={d_fast}"
        adapter_opt_in = {
            "default_status": ad_default.status,
            "default_inf_def": d_def,
            "sym_res_status": ad_fast.status,
            "sym_res_inf_def": d_fast,
            "pass": True,
        }

    return {
        "ab_benchmarks": results,
        "hostile_cases": hostile_out,
        "rejections": {"nan": st_nan, "inf": st_inf, "zero": st_zero, "d_lt_k": d_lt_k_rejected},
        "adapter_opt_in": adapter_opt_in,
        "all_pass": True,
    }


def test_b_colors(rng: np.random.Generator):
    d_out, d_in, r, n_tasks = 256, 256, 16, 6
    U_sh, _ = np.linalg.qr(rng.standard_normal((d_out, 10)))
    V_sh, _ = np.linalg.qr(rng.standard_normal((d_in, 10)))
    tasks = {}
    cons = ColorsLoRAConsolidator(d_out, d_in, max_rank_per_task=16, energy_tol=1e-10)
    t0 = time.perf_counter_ns()
    incohs = []
    for t in range(n_tasks):
        U_u, _ = np.linalg.qr(rng.standard_normal((d_out, 6)))
        V_u, _ = np.linalg.qr(rng.standard_normal((d_in, 6)))
        W_t = 0.75 * (U_sh @ V_sh.T) + 0.25 * (U_u @ V_u.T)
        tid = f"task_{t}"
        tasks[tid] = W_t
        rec = cons.add_task(tid, W_t)
        incohs.append(round(rec.incoherence_score, 4))
    fit_ms = round((time.perf_counter_ns() - t0) / 1e6, 3)

    # Zero-forgetting verification across ALL tasks
    errs = []
    for tid, W_t in tasks.items():
        W_hat = cons.reconstruct(tid)
        rel = float(np.linalg.norm(W_hat - W_t, ord="fro") / np.linalg.norm(W_t, ord="fro"))
        errs.append(rel)
    assert max(errs) <= 1e-9, f"COLORS forgetting detected: {max(errs)}"

    dq, dv = cons.verify_stiefel_bases()
    assert dq <= 1e-13 and dv <= 1e-13, f"COLORS basis drift: dq={dq}, dv={dv}"

    # Lossless .npz slab round-trip
    with tempfile.NamedTemporaryFile(suffix=".npz", delete=False) as tf:
        npz_path = tf.name
    try:
        cons.save_npz(npz_path)
        reloaded = ColorsLoRAConsolidator.load_npz(npz_path)
        rt_err = float(np.linalg.norm(reloaded.reconstruct("task_0") - tasks["task_0"], ord="fro") / np.linalg.norm(tasks["task_0"], ord="fro"))
        assert rt_err <= 1e-9
    finally:
        if os.path.exists(npz_path):
            os.remove(npz_path)

    # Duplicate append-only guard
    dup_blocked = False
    try:
        cons.add_task("task_0", tasks["task_0"])
    except ValueError:
        dup_blocked = True
    assert dup_blocked

    st = cons.storage_report(nominal_lora_rank=r)
    assert st["consolidated_rank"] == 46, f"Expected exact rank 46 (10 shared + 6*6 unique), got {st['consolidated_rank']}"

    return {
        "fit_ms": fit_ms,
        "incoherence_per_task": incohs,
        "max_task_rel_err": float(f"{max(errs):.3e}"),
        "npz_roundtrip_task0_err": float(f"{rt_err:.3e}"),
        "stiefel_def_Q": dq,
        "stiefel_def_V": dv,
        "duplicate_blocked": dup_blocked,
        "storage": st,
        "all_pass": True,
    }


def test_c_quantum_lpdo():
    diag = run_untwirled_cz_diagnostic()
    assert diag["local_beats_pauli_on_untwirled"] is True
    assert diag["local_pregate_recovery_pct"] > 50.0
    assert diag["local_pregate_recovery_pct"] > 5.0 * max(diag["pauli_only_recovery_pct"], 0.1)
    assert diag["trace_preservation_err"] <= 1e-13
    assert abs(diag["readout_init_bias_after_trex_inv"] - diag["expected_init_error"]) <= 1e-12
    diag["all_pass"] = True
    return diag


def test_iqr_prop1(rng: np.random.Generator):
    """Verify Proposition 1 of arXiv:2612.03409: unique iQR iff det(M_j)*det(J_j) > 0 for all j."""
    n, k = 64, 4
    a = np.ones(n); a[-1] = -1.0
    A = np.diag(a)
    J = np.diag([1.0, 1.0, 1.0, -1.0])
    Q0 = np.zeros((n, k)); Q0[:3, :3] = np.eye(3); Q0[-1, 3] = 1.0
    B = Q0 + 0.05 * rng.standard_normal((n, k))
    M = B.T @ A @ B
    prop1_ok = all(float(np.linalg.det(M[:j, :j]) * np.linalg.det(J[:j, :j])) > 0.0 for j in range(1, k + 1))
    assert prop1_ok is True
    # Run iQR
    Q = np.zeros_like(B); R = np.zeros((k, k))
    for j in range(k):
        v = B[:, j].copy()
        for i in range(j):
            rij = float(J[i, i] * (Q[:, i] @ (A @ v)))
            R[i, j] = rij
            v -= rij * Q[:, i]
        ip = float(v @ (A @ v))
        assert J[j, j] * ip > 0.0
        rjj = math.sqrt(abs(ip))
        R[j, j] = rjj
        Q[:, j] = v / rjj
    def_j = float(np.linalg.norm(Q.T @ A @ Q - J, ord="fro"))
    rec = float(np.linalg.norm(Q @ R - B, ord="fro"))
    assert def_j <= 1e-13 and rec <= 1e-13
    return {"prop1_minors_positive": prop1_ok, "indef_stiefel_def": def_j, "recon_err": rec, "all_pass": True}


def main():
    rng = np.random.default_rng(20261225)
    out = {
        "node": platform.node(),
        "os": f"{platform.system()} {platform.release()}",
        "python": sys.version.split()[0],
        "numpy": np.__version__,
        "A_polar_sym_res": test_a_polar(rng),
        "B_colors_lora": test_b_colors(rng),
        "C_quantum_lpdo_cz": test_c_quantum_lpdo(),
        "bonus_iqr_prop1": test_iqr_prop1(rng),
        "overall_pass": True,
    }
    print(json.dumps(out, indent=2))


# Prevent pytest from miscollecting parameterized helper functions as fixtures
test_a_polar.__test__ = False  # type: ignore[attr-defined]
test_b_colors.__test__ = False  # type: ignore[attr-defined]
test_c_quantum_lpdo.__test__ = False  # type: ignore[attr-defined]
test_iqr_prop1.__test__ = False  # type: ignore[attr-defined]


def test_sota_dec2026_abc_suite() -> None:
    rng = np.random.default_rng(20261225)
    assert test_a_polar(rng)["all_pass"] is True
    assert test_b_colors(rng)["all_pass"] is True
    assert test_c_quantum_lpdo()["all_pass"] is True
    assert test_iqr_prop1(rng)["all_pass"] is True


if __name__ == "__main__":
    main()
