import math
import numpy as np
import pytest

from pmtp import (
    LinearEquilibriumProbe,
    MvmSoulPruner,
    measure_radial_excess_and_collapse,
    stiefel_polar_retraction_order4,
)


def _random_stiefel(seed: int, d: int, k: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return stiefel_polar_retraction_order4(rng.standard_normal((d, k)))


def test_radial_excess_and_collapse_detection_vs_stiefel_recovery():
    d, k = 128, 8
    rng = np.random.default_rng(42)

    # 1. Rank-1 collapsed and radially drifted latent matrix
    base_dir = rng.standard_normal((d, 1))
    base_dir = base_dir / np.linalg.norm(base_dir)
    drifted_collapsed = np.hstack([base_dir * (1.0 + 0.15 * j) for j in range(k)])
    bad_rep = measure_radial_excess_and_collapse(drifted_collapsed)
    assert bad_rep.radial_excess_max > 0.5
    assert bad_rep.collapse_ratio < 0.25
    assert bad_rep.collapsed is True
    assert bad_rep.on_stiefel is False

    # 2. Recovery via Stiefel polar retraction on non-collapsed drifted matrix
    noisy_mat = _random_stiefel(7, d, k) * 1.35 + 0.02 * rng.standard_normal((d, k))
    retracted = stiefel_polar_retraction_order4(noisy_mat)
    good_rep = measure_radial_excess_and_collapse(retracted)
    assert good_rep.radial_excess_max <= 1e-14
    assert good_rep.collapse_ratio >= 0.999999
    assert good_rep.stiefel_defect <= 1e-14
    assert good_rep.collapsed is False
    assert good_rep.on_stiefel is True


def test_linear_equilibrium_probe_convergence_and_aborts():
    d, k = 64, 4
    rng = np.random.default_rng(101)
    u0 = _random_stiefel(11, d, k)
    u1 = _random_stiefel(12, d, k)
    w_probe = rng.standard_normal((d, k)) * 0.1

    probe = LinearEquilibriumProbe(
        grassmann_tol=1e-4,
        probe_tol=1e-4,
        radial_tol=1e-9,
        patience=2,
        probe_weights=w_probe,
    )

    # Active rotation should continue
    v0 = probe.step(u0)
    assert v0.healthy and not v0.should_halt and v0.reason == "CONTINUE_LATENT_STEP"
    v1 = probe.step(u1)
    assert v1.healthy and not v1.should_halt and v1.grassmann_delta > 0.1

    # Settling trajectory should trigger early halt at patience=2
    v2 = probe.step(u1)
    assert v2.healthy and not v2.should_halt and v2.settled_streak == 1
    v3 = probe.step(u1)
    assert v3.healthy and v3.should_halt and v3.reason == "HALT_EQUILIBRIUM_CONVERGED"
    assert v3.settled_streak == 2
    assert math.isfinite(v3.probe_score) and v3.probe_delta <= 1e-12

    # Fail-closed aborts
    probe.reset()
    v_rad = probe.step(u0 * 1.05)
    assert not v_rad.healthy and v_rad.should_halt and v_rad.reason == "ABORT_RADIAL_EXCESS"

    probe.reset()
    col_mat = np.repeat(u0[:, :1], k, axis=1)
    v_col = probe.step(col_mat)
    assert not v_col.healthy and v_col.should_halt and v_col.reason == "ABORT_REPRESENTATION_COLLAPSE"

    probe.reset()
    bad_nan = u0.copy()
    bad_nan[0, 0] = np.nan
    v_nan = probe.step(bad_nan)
    assert not v_nan.healthy and v_nan.should_halt and v_nan.reason == "ABORT_NON_FINITE_OR_INVALID"


def test_mvm_soul_pruner_block_influence_and_soul_extraction():
    rng = np.random.default_rng(2026)
    h_in = rng.standard_normal((16, 128))
    # Near-identity redundant layer
    h_out_redundant = h_in + 1e-3 * rng.standard_normal((16, 128))
    bi_red = MvmSoulPruner.compute_block_influence(h_in, h_out_redundant, prune_threshold=0.05)
    assert bi_red.block_influence < 0.05
    assert bi_red.prunable is True

    # Active orthogonal transformation layer
    q, _ = np.linalg.qr(rng.standard_normal((128, 128)))
    h_out_active = h_in @ q
    bi_act = MvmSoulPruner.compute_block_influence(h_in, h_out_active, prune_threshold=0.05)
    assert bi_act.block_influence > 0.5
    assert bi_act.prunable is False

    # Low-rank signal (rank 4) + tiny noise in (256, 64) -> compact St(4, 256) soul
    u_true = _random_stiefel(33, 256, 4)
    v_true = rng.standard_normal((4, 64))
    w_dense = u_true @ v_true + 1e-4 * rng.standard_normal((256, 64))
    soul = MvmSoulPruner.extract_mvm_soul_stiefel(w_dense, energy_threshold=0.999)
    assert soul.kept_rank == 4
    assert soul.retained_energy >= 0.999
    assert soul.compression_ratio > 2.0
    assert soul.stiefel_defect <= 1e-14
    assert soul.soul_basis.shape == (256, 4)


def test_adversarial_redteam_bounds_and_high_dim_4096():
    rng = np.random.default_rng(999)
    with pytest.raises(ValueError):
        measure_radial_excess_and_collapse(np.array([[np.inf, 0.0], [0.0, 1.0]]))
    with pytest.raises(ValueError):
        measure_radial_excess_and_collapse(np.ones((4, 4)) * 1e200)
    with pytest.raises(ValueError):
        MvmSoulPruner.extract_mvm_soul_stiefel(np.zeros((32, 8)))
    with pytest.raises(ValueError):
        MvmSoulPruner.compute_block_influence(np.ones((4, 8)), np.ones((4, 9)))

    # High-dimensional scaling D=4096, k=16
    w_hd = rng.standard_normal((4096, 16))
    x_hd = stiefel_polar_retraction_order4(w_hd)
    rep_hd = measure_radial_excess_and_collapse(x_hd)
    assert rep_hd.stiefel_defect <= 1e-13
    assert rep_hd.radial_excess_max <= 1e-13
    assert rep_hd.collapse_ratio >= 0.999999
