#!/usr/bin/env python3
"""
test_deep_council_option_c.py — Silicon & Red-Team Verification of OPTION_C
===========================================================================
Tests every component selected by Deep Council SOTA 19 (`OPTION_C`, 78.9%)
and enforces all Dissent Registry mitigations:
  1. [126327] Cayley-Dickson (R, C, H, O, S, CD32, CD64) & Clifford Cl(p,q)
     signature-dispatched algebraic oracle + exact analytic Jacobians.
  2. [126333 + 126330] Vector Bundle Attention + O(k) orthogonal connection
     U_{ij} and measurable loop holonomy residual ||U_{ij}U_{jk}U_{ki} - I||_F.
  3. [126328] Parameterized Mathesis template differential fuzzer (VM vs AOT vs Lean).
  4. [126344] Lazy Hardware Binding deferring tier resolution until runtime locality.
  5. [126337] Conditional Counterdiabatic complexity audit (||A_lam||, d(lam)/dt,
     2Q gate overhead vs adiabatic error).
"""

from __future__ import annotations

import numpy as np
import pytest

from mathesis_concordance_auditor import run_parameterized_template_differential_fuzz
from pmtp import (
    CellularSheafRouter,
    HardwareTier,
    PmtpHardwareDispatcher,
)
from polydim.core.cayley_clifford_oracle import (
    CayleyDicksonAlgebra,
    CliffordAlgebra,
    verify_algebra_laws,
)
from polydim.core.sota_aladin_202612 import CounterdiabaticComplexityAuditor


def _ortho(d: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    q, _ = np.linalg.qr(rng.standard_normal((d, d)), mode="reduced")
    return q.astype(np.float64)


# ---------------------------------------------------------------------------
# 1. [126327] Cayley-Dickson & Clifford Signature-Dispatched Oracle
# ---------------------------------------------------------------------------

def test_cayley_dickson_signature_dispatched_invariants():
    # R, C, H (levels 0..2): associative + exact Jacobians
    for lvl in (0, 1, 2):
        rep = verify_algebra_laws(CayleyDicksonAlgebra(lvl), trials=5)
        assert rep.associative is True
        assert rep.alternative is True
        assert rep.has_zero_divisors is False
        assert rep.max_law_residual <= 1e-13
        assert rep.jacobian_residual <= 1e-13

    # Octonions O (level 3, D=8): non-associative, but alternative + Moufang + normed division
    rep_o = verify_algebra_laws(CayleyDicksonAlgebra(3), trials=6)
    assert rep_o.dimension == 8
    assert rep_o.associative is False
    assert rep_o.alternative is True
    assert rep_o.has_zero_divisors is False
    assert rep_o.max_law_residual <= 1e-13
    assert rep_o.jacobian_residual <= 1e-13
    assert rep_o.non_associativity_witness > 1e-3

    # Sedenions S (level 4, D=16) & D=32, D=64: power-associative, flexible, explicit zero divisors
    for lvl in (4, 5, 6):
        rep_s = verify_algebra_laws(CayleyDicksonAlgebra(lvl), trials=4)
        assert rep_s.dimension == (1 << lvl)
        assert rep_s.associative is False
        assert rep_s.alternative is False
        assert rep_s.power_associative is True
        assert rep_s.flexible is True
        assert rep_s.has_zero_divisors is True
        assert rep_s.max_law_residual <= 1e-13
        assert rep_s.jacobian_residual <= 1e-13
        assert rep_s.zero_divisor_product_norm <= 1e-15


def test_clifford_algebra_signatures_and_adversarial_nans():
    for p, q in ((2, 0), (3, 0), (1, 3), (3, 1), (4, 2)):
        cl = CliffordAlgebra(p, q)
        rep = verify_algebra_laws(cl, trials=4)
        assert rep.associative is True
        assert rep.dimension == (1 << (p + q))
        assert rep.max_law_residual <= 1e-13
        assert rep.jacobian_residual <= 1e-13

    with pytest.raises(ValueError):
        CliffordAlgebra(4, 3)  # > 64 dim rejected
    with pytest.raises(ValueError):
        CayleyDicksonAlgebra(2).mul(np.array([1.0, np.nan, 0.0, 0.0]), np.ones(4))


# ---------------------------------------------------------------------------
# 2. [126333 + 126330] Orthogonal Connection O(k), Holonomy & Bundle Attention
# ---------------------------------------------------------------------------

def test_bundle_orthogonal_connection_holonomy_and_attention():
    # Flat triangle bundle: U_{20} @ U_{12} @ U_{01} == I
    # With F_v = I, U_{ij} = F_u^T; hence F_u(2,0) = (U01 @ U12).T = U12.T @ U01.T gives U_{20} = U01 @ U12
    U01 = _ortho(3, seed=11)
    U12 = _ortho(3, seed=12)
    U20 = (U01 @ U12).T

    router = CellularSheafRouter(num_nodes=3, node_dim=3)
    router.add_edge(0, 1, F_u=U01, F_v=np.eye(3))
    router.add_edge(1, 2, F_u=U12, F_v=np.eye(3))
    router.add_edge(2, 0, F_u=U20, F_v=np.eye(3))

    c01 = router.compute_orthogonal_connection(0, 1)
    assert c01.orthogonality_defect <= 1e-13
    assert c01.alignment_residual <= 1e-13

    flat_hol = router.compute_cycle_holonomy_residual([0, 1, 2])
    assert flat_hol.flat_bundle is True
    assert flat_hol.holonomy_residual <= 1e-13
    assert flat_hol.orthogonality_defect <= 1e-13

    # Twisted loop with explicit non-flat connection on edge (2, 0): measurable holonomy > 0
    twisted_hol = router.compute_cycle_holonomy_residual([0, 1, 2], connections={(2, 0): -U20})
    assert twisted_hol.flat_bundle is False
    assert twisted_hol.holonomy_residual > 1.0
    assert twisted_hol.orthogonality_defect <= 1e-13

    feats = np.random.default_rng(77).standard_normal((3, 3))
    out, max_def = router.bundle_attention_transport(feats, beta=1.5)
    assert out.shape == (3, 3)
    assert np.all(np.isfinite(out))
    assert max_def <= 1e-13

    # Reject non-orthogonal connection matrix
    with pytest.raises(ValueError):
        router.compute_orthogonal_connection(0, 1, U_uv=2.0 * np.eye(3))


# ---------------------------------------------------------------------------
# 3. [126328] Parameterized Mathesis Template Differential Fuzzer
# ---------------------------------------------------------------------------

def test_parameterized_mathesis_template_differential_fuzz():
    report = run_parameterized_template_differential_fuzz(num_trials=4, seed=20261216)
    assert report["status"] == "TEMPLATE_DIFFERENTIAL_FUZZ_PASSED"
    assert report["trials_passed"] == 4
    assert report["max_vm_stiefel_defect"] <= 1e-12
    assert report["adversarial_rejected"] == 2


# ---------------------------------------------------------------------------
# 4. [126344] Lazy Hardware Binding
# ---------------------------------------------------------------------------

def test_lazy_hardware_binding_defers_until_runtime_locality():
    dispatcher = PmtpHardwareDispatcher(
        sram_budget_bytes=64 * 1024,
        vram_budget_bytes=512 * 1024,
        host_ram_budget_bytes=4 * 1024 * 1024,
    )
    arr_small = np.ones((32, 32), dtype=np.float64)  # 8 KB
    arr_med = np.ones((256, 128), dtype=np.float64)  # 256 KB

    b_small = dispatcher.bind_lazy(arr_small, "hot_tile", requires_fast_l1=True)
    b_med = dispatcher.bind_lazy(arr_med, "kv_block", preferred_locality="cuda", cross_process=False)
    b_ipc = dispatcher.bind_lazy((64, 64), "ipc_slab", cross_process=True)

    # Deferred: not bound until resolve() is invoked
    assert b_small.is_bound is False
    assert b_med.is_bound is False
    assert dispatcher.stats["eager_copies_avoided"] == 3
    assert dispatcher.stats["resolved_count"] == 0

    d_small = b_small.resolve(dispatcher, runtime_locality="local")
    d_med_gpu = b_med.resolve(dispatcher, runtime_locality="cuda", available_vram_bytes=512 * 1024)
    d_ipc = b_ipc.resolve(dispatcher, runtime_locality="local")

    assert d_small.tier == HardwareTier.CLASS0_SRAM
    assert d_med_gpu.tier == HardwareTier.CLASS2_VRAM
    assert d_ipc.tier == HardwareTier.CLASS4_SHM_MMAP
    assert d_ipc.zero_copy_eligible is True
    assert dispatcher.stats["resolved_count"] == 3

    with pytest.raises(ValueError):
        dispatcher.bind_lazy(np.array([np.inf, 1.0]), "bad_tensor")


# ---------------------------------------------------------------------------
# 5. [126337] Conditional Counterdiabatic Complexity Audit
# ---------------------------------------------------------------------------

def test_counterdiabatic_complexity_audit_explicit_tradeoff():
    rep = CounterdiabaticComplexityAuditor.audit_schedule(
        n_qubits=4,
        total_time=1.0,
        trotter_steps=10,
    )
    assert rep.gauge_potential_norm > 0.0
    assert rep.max_schedule_rate > 0.0
    assert rep.counterdiabatic_2q_gates > rep.adiabatic_2q_gates
    assert rep.gate_overhead_ratio == pytest.approx(3.0)
    assert rep.counterdiabatic_error < rep.adiabatic_error
    assert rep.net_error_reduction > 0.01
    assert rep.net_advantage_justified is True
