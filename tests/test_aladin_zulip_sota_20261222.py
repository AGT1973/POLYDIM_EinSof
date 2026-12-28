# -*- coding: utf-8 -*-
"""
Silicon verification suite for ALADIN & Lean 4 Zulip SOTA findings (2026-12-16..2026-12-22):
  1. StrideKVCacheController (arXiv:2612.35527v1 spirit + Stiefel subspace drift guard)
  2. StiefelHuperMetricBounds (Hüper one-parameter family Lipschitz & distance bounds)
  3. RetractionFreeStiefelLoRA (landing-field retraction-free Stiefel optimization)
  4. PmtpAdmissibilityGate exact k-column Frobenius bound regression (k=1 and k=8)
  5. polydim_mcp_unified.py stdio JSON-RPC live sanity check (10 tools)
"""

from __future__ import annotations
import pytest
pytestmark = pytest.mark.slow

import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

SUITE_ROOT = Path(__file__).resolve().parent.parent
if str(SUITE_ROOT) not in sys.path:
    sys.path.insert(0, str(SUITE_ROOT))

from pmtp.pmtp_admissibility import PmtpAdmissibilityGate
from pmtp.pmtp_sota_20261222 import (
    RetractionFreeStiefelLoRA,
    StiefelHuperMetricBounds,
    StrideKVCacheController,
)


def _rand_stiefel(rng: np.random.Generator, D: int, k: int) -> np.ndarray:
    Q, _ = np.linalg.qr(rng.standard_normal((D, k)), mode="reduced")
    return Q


def _rand_tangent(rng: np.random.Generator, X: np.ndarray) -> np.ndarray:
    Z = rng.standard_normal(X.shape)
    xtz = X.T @ Z
    return Z - X @ (0.5 * (xtz + xtz.T))


# ---------------------------------------------------------------------------
# 1. StrideKV tests
# ---------------------------------------------------------------------------
def test_stridekv_periodic_reuse_and_drift_refresh():
    rng = np.random.default_rng(42)
    ctrl = StrideKVCacheController(stride=4, drift_tol=0.15, working_set_bytes=4096)

    q0 = rng.standard_normal((32, 4))
    calls = {"n": 0}

    def retrieve(_q):
        calls["n"] += 1
        return np.array([calls["n"] * 10 + i for i in range(8)], dtype=np.int64)

    # Step 0: cold refresh
    idx0, d0 = ctrl.step(0, q0, retrieve)
    assert not d0.reused and d0.reason == "REFRESH_COLD_START"
    assert d0.working_set_bytes_transferred == 4096

    # Steps 1, 2, 3: tiny perturbation -> reuse
    for s in (1, 2, 3):
        qs = q0 + 1e-3 * rng.standard_normal(q0.shape)
        idxs, ds = ctrl.step(s, qs, retrieve)
        assert ds.reused and ds.working_set_bytes_transferred == 0
        assert np.array_equal(idxs, idx0)

    # Step 4: stride elapsed -> forced refresh even without drift
    idx4, d4 = ctrl.step(4, q0, retrieve)
    assert not d4.reused and d4.reason == "REFRESH_STRIDE_ELAPSED"
    assert not np.array_equal(idx4, idx0)

    # Step 5: large orthogonal drift -> immediate refresh before stride elapses
    q_orth = rng.standard_normal((32, 4))
    _, d5 = ctrl.step(5, q_orth, retrieve)
    assert not d5.reused and d5.reason.startswith("REFRESH_DRIFT(")

    tel = ctrl.telemetry()
    assert tel["total_steps"] == 6.0
    assert tel["reuse_hits"] == 3.0
    assert tel["refresh_count"] == 3.0
    assert abs(tel["bandwidth_saving_pct"] - 50.0) < 1e-12


def test_stridekv_fail_closed_adversarial():
    ctrl = StrideKVCacheController(stride=4, drift_tol=0.1)
    bad_q = np.ones((8, 2))
    bad_q[0, 0] = np.nan
    with pytest.raises(ValueError, match="NaN or Inf"):
        ctrl.step(0, bad_q, lambda _: np.array([1, 2]))
    with pytest.raises(ValueError, match="zero query_state"):
        ctrl.step(0, np.zeros((8, 2)), lambda _: np.array([1, 2]))
    with pytest.raises(ValueError):
        StrideKVCacheController(stride=0)
    with pytest.raises(ValueError):
        StrideKVCacheController(stride=True)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# 2. Stiefel Hüper one-parameter metric bounds tests
# ---------------------------------------------------------------------------
def test_huper_lipschitz_equivalence_sharp():
    rng = np.random.default_rng(7)
    X = _rand_stiefel(rng, 24, 6)
    pairs = [(0.5, 1.0), (1.0, 0.5), (0.25, 2.0), (0.5, 0.5)]
    for alpha, beta in pairs:
        c_low, c_high = StiefelHuperMetricBounds.lipschitz_equivalence_constants(alpha, beta)
        for _ in range(50):
            V = _rand_tangent(rng, X)
            na = StiefelHuperMetricBounds.norm(X, V, alpha=alpha)
            nb = StiefelHuperMetricBounds.norm(X, V, alpha=beta)
            assert c_low * na - 1e-12 <= nb <= c_high * na + 1e-12

    # Sharpness check: purely horizontal tangent achieves factor 1.0;
    # purely vertical (skew) tangent achieves sqrt(beta / alpha).
    A = rng.standard_normal((6, 6))
    A = A - A.T
    V_vert = X @ A
    na = StiefelHuperMetricBounds.norm(X, V_vert, alpha=0.5)
    nb = StiefelHuperMetricBounds.norm(X, V_vert, alpha=1.0)
    assert abs((nb / na) - math.sqrt(2.0)) < 1e-12


def test_huper_geodesic_bounds_and_step_guard():
    rng = np.random.default_rng(13)
    X = _rand_stiefel(rng, 20, 4)
    Y = _rand_stiefel(rng, 20, 4)
    bounds = StiefelHuperMetricBounds.geodesic_distance_bounds(X, Y, alpha=0.5)
    assert bounds["stiefel_lower_bound"] >= bounds["grassmann_geodesic_lower"] - 1e-12
    assert bounds["stiefel_lower_bound"] > 0.0
    assert bounds["stiefel_defect_X"] < 1e-13
    assert bounds["stiefel_defect_Y"] < 1e-13

    V_small = _rand_tangent(rng, X)
    V_small = V_small * (0.5 / StiefelHuperMetricBounds.norm(X, V_small, alpha=0.5))
    ok, vnorm, lim = StiefelHuperMetricBounds.check_exp_step_guard(X, V_small, alpha=0.5)
    assert ok and vnorm < lim

    V_huge = V_small * 20.0
    ok2, _, _ = StiefelHuperMetricBounds.check_exp_step_guard(X, V_huge, alpha=0.5)
    assert not ok2


# ---------------------------------------------------------------------------
# 3. Retraction-Free Stiefel LoRA (landing-field) tests
# ---------------------------------------------------------------------------
def test_retraction_free_stiefel_lora_converges_without_retraction():
    rng = np.random.default_rng(99)
    D, r = 32, 4
    # Minimize f(B) = -tr(M^T B) over St(D, r), whose closed-form optimum is polar(M)
    M = rng.standard_normal((D, r))
    Um, _, Vmt = np.linalg.svd(M, full_matrices=False)
    B_star = Um @ Vmt
    f_star = float(-np.sum(M * B_star))

    B = _rand_stiefel(rng, D, r)
    f_init = float(-np.sum(M * B))
    opt = RetractionFreeStiefelLoRA(lambda_min=2.0, drift_ceiling=0.10, momentum=0.25, emergency_retract=True)

    for _ in range(300):
        G = -M
        B, info = opt.step(B, G, lr=0.015)

    f_final = float(-np.sum(M * B))
    assert f_final < f_init
    assert abs(f_final - f_star) < 1e-4
    # Lands organically back at machine-epsilon Stiefel with zero emergency retractions
    assert info["defect_after"] < 1e-12
    assert opt.emergency_retractions == 0


def test_retraction_free_fail_closed_and_emergency_retract():
    rng = np.random.default_rng(5)
    B = _rand_stiefel(rng, 16, 3)
    opt = RetractionFreeStiefelLoRA(lambda_min=1.0, drift_ceiling=0.01, emergency_retract=True)
    huge_G = rng.standard_normal(B.shape) * 50.0
    B_next, info = opt.step(B, huge_G, lr=0.1)
    assert info["retracted"] == 1.0
    assert info["defect_after"] < 1e-13
    assert opt.emergency_retractions == 1

    bad_G = np.zeros_like(B)
    bad_G[0, 0] = np.inf
    with pytest.raises(ValueError, match="NaN or Inf"):
        opt.step(B, bad_G, lr=0.01)


# ---------------------------------------------------------------------------
# 4. PmtpAdmissibilityGate exact k-column Frobenius bound regression
# ---------------------------------------------------------------------------
def test_admissibility_basis_fixed_k1_and_k8():
    rng = np.random.default_rng(2026)
    gate = PmtpAdmissibilityGate(stiefel_tol=1e-12, grassmann_tol=1.0, basis_cosine_min=0.98)
    for k in (1, 8):
        R = _rand_stiefel(rng, 64, k)
        # Small rotation theta=0.05 rad stays strictly inside global Frobenius cap sqrt(2*(1-0.98))=0.20
        theta = 0.05
        noise = _rand_stiefel(rng, 64, k)
        noise = noise - R @ (R.T @ noise)
        noise, _ = np.linalg.qr(noise, mode="reduced")
        X = math.cos(theta) * R + math.sin(theta) * noise
        U, _, Vt = np.linalg.svd(X, full_matrices=False)
        X = U @ Vt
        verdict = gate.evaluate(X, reference=R, mode="basis_fixed")
        assert verdict.admitted, f"k={k} falsely rejected: {verdict.reason}"


def test_helena_unit_retract_rejects_2d_rank_gt_1():
    from polydim.transport.helena_carrier import neumaier_unit_retract
    rng = np.random.default_rng(3)
    mat = rng.standard_normal((16, 4))
    with pytest.raises(ValueError, match="Stiefel polar retraction"):
        neumaier_unit_retract(mat)
    # 1D and single-column vectors continue working identically
    v = neumaier_unit_retract(rng.standard_normal((16, 1)))
    assert abs(float(np.linalg.norm(v)) - 1.0) < 1e-14


def test_mthc_emit_lean_rejects_non_int_injection(tmp_path):
    from mthc import emit_lean_proof_and_verify
    bad_info = {
        "op_records": [{"dest_slot": "0 }; theorem fake : True := by sorry --", "bytes": 64}],
        "num_slabs": 1,
    }
    with pytest.raises(ValueError, match="LeanProofSanitizationError"):
        emit_lean_proof_and_verify(bad_info, "NOP", str(tmp_path / "x.bin"), verify_lean=False)


# ---------------------------------------------------------------------------
# 5. polydim_mcp_unified.py stdio JSON-RPC live check
# ---------------------------------------------------------------------------
def test_unified_mcp_stdio_tools_list_and_grammar():
    reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "pytest", "version": "1.0"}}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "mathesis_grammar_and_examples", "arguments": {}}},
    ]
    inp = "\n".join(json.dumps(r) for r in reqs) + "\n"
    proc = subprocess.run(
        [sys.executable, str(SUITE_ROOT / "mcp_servers" / "polydim_mcp_unified.py")],
        input=inp,
        text=True,
        capture_output=True,
        timeout=15,
    )
    assert proc.returncode == 0, proc.stderr
    responses = [json.loads(line) for line in proc.stdout.strip().splitlines() if line.strip()]
    by_id = {r["id"]: r for r in responses if "id" in r}
    tools = [t["name"] for t in by_id[2]["result"]["tools"]]
    assert len(tools) >= 10
    assert "mathesis_grammar_and_examples" in tools
    assert "mathesis_auto_transduce_and_eval" in tools
    g_text = by_id[3]["result"]["content"][0]["text"]
    g_obj = json.loads(g_text)
    assert "HALT_EQUILIBRIUM" in g_obj["canonical_opcodes"]
