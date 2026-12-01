# -*- coding: utf-8 -*-
"""
Silicon & Popperian Control X Tests for ALADIN 2026-12-01 SOTA Integration (Phase 2)
=====================================================================================
Covers:
  1. PmtpRectifiedLatentDynamics (RLD, arXiv:2611.37814v1 + StepJEPA, arXiv:2611.40377v1)
  2. PmtpMidLayerProcrustesSelector (LIFE-VLR, arXiv:2611.39353v1)
  3. PmtpUnlabeledPsdProcrustes (Aeonixi Bures-Wasserstein Exact Procrustes, Zenodo 24692900)
  4. Strict Popperian Control X (NaN/Inf, negative depth, non-PSD, unaligned noise)
"""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import numpy as np

from pmtp.pmtp_sota_operators import (
    PmtpMidLayerProcrustesSelector,
    PmtpRectifiedLatentDynamics,
    PmtpUnlabeledPsdProcrustes,
    polar_retract_order4_np,
)


def test_rld_prevents_overshoot_and_preserves_stiefel_isometry():
    rng = np.random.default_rng(20261201)
    D, k = 64, 8
    W = polar_retract_order4_np(rng.standard_normal((D, k)), steps=5)
    rld = PmtpRectifiedLatentDynamics(gamma0=0.2, depth_decay=0.5, ema_beta=0.75, max_step_norm=0.4)

    # Hostile large initial spike (100x) must be clipped and stay on St(k, D)
    spike_delta = rng.standard_normal((D, k)) * 100.0
    res0 = rld.step(W, spike_delta, loop_idx=0)
    assert res0["status"] == "RLD_STEP_CERTIFIED"
    assert res0["clipped"] is True
    assert res0["stiefel_defect"] <= 1e-14

    # Multi-loop monotonic decay in effective step size (gamma_t) prevents late-stage drift
    W_cur = res0["W_next"]
    gammas = [res0["gamma_t"]]
    for loop_i in range(1, 12):
        delta = rng.standard_normal((D, k)) * 0.2
        out = rld.step(W_cur, delta, loop_idx=loop_i)
        assert out["status"] == "RLD_STEP_CERTIFIED"
        assert out["stiefel_defect"] <= 1e-14
        gammas.append(out["gamma_t"])
        W_cur = out["W_next"]
    assert all(gammas[i] > gammas[i + 1] for i in range(len(gammas) - 1))

    # Control X: NaN/Inf/shape mismatch/negative loop_idx MUST be rejected fail-closed
    bad_nan = np.full((D, k), np.nan)
    assert rld.step(W, bad_nan, loop_idx=0)["status"] == "REJECTED_NON_FINITE"
    assert rld.step(W, np.zeros((D, k + 1)), loop_idx=0)["status"] == "REJECTED_SHAPE_MISMATCH"
    assert rld.step(W, np.zeros((D, k)), loop_idx=-1)["status"] == "REJECTED_NEGATIVE_DEPTH"


def test_life_vlr_midlayer_selector_avoids_collapsed_final_layer():
    rng = np.random.default_rng(1337)
    N, D, k = 48, 32, 16
    W_true = polar_retract_order4_np(rng.standard_normal((D, k)), steps=5)
    anchors = rng.standard_normal((N, k))

    # Simulate 6 decoder layers: layer 3 has clean alignment, final layer (idx 5) collapses to noise
    H_clean = anchors @ W_true.T
    layers = [
        rng.standard_normal((N, D)),
        H_clean + 0.5 * rng.standard_normal((N, D)),
        H_clean + 0.2 * rng.standard_normal((N, D)),
        H_clean + 0.01 * rng.standard_normal((N, D)),  # Optimal intermediate layer
        H_clean + 0.3 * rng.standard_normal((N, D)),
        rng.standard_normal((N, D)) * 5.0,  # Collapsed final layer
    ]

    res = PmtpMidLayerProcrustesSelector.select_best_layer(layers, anchors, exclude_final_layer=True)
    assert res["status"] == "MIDLAYER_PROCRUSTES_CERTIFIED"
    assert res["best_layer_idx"] == 3
    assert res["best_rel_error"] < 0.05
    assert res["stiefel_defect"] <= 1e-14

    # Control X: NaN anchors and mismatched shapes fail-closed
    bad_anchors = anchors.copy()
    bad_anchors[0, 0] = np.nan
    assert PmtpMidLayerProcrustesSelector.select_best_layer(layers, bad_anchors)["status"] == "REJECTED_NON_FINITE_ANCHORS"
    assert PmtpMidLayerProcrustesSelector.select_best_layer([], anchors)["status"] == "REJECTED_EMPTY_LAYERS"


def test_aeonixi_unlabeled_psd_procrustes_invariant_to_permutation_and_rotation():
    rng = np.random.default_rng(9999)
    n = 8
    # Construct strict PSD Gram matrix (like K_lindblad_trex_psd)
    X = rng.standard_normal((n, 16))
    K_A = X @ X.T + 0.05 * np.eye(n)

    # Apply unknown node permutation + orthogonal rotation
    perm = rng.permutation(n)
    P_perm = np.eye(n)[perm]
    Q_rot = polar_retract_order4_np(rng.standard_normal((n, n)), steps=5)
    U_unk = P_perm @ Q_rot
    K_B = U_unk @ K_A @ U_unk.T

    res = PmtpUnlabeledPsdProcrustes.align_psd_grams(K_A, K_B)
    assert res["status"] == "AEONIXI_PROCRUSTES_CERTIFIED"
    assert res["stiefel_defect"] <= 1e-14
    assert res["frobenius_alignment_error"] <= 1e-11
    assert res["bures_wasserstein_dist"] <= 1e-6

    # Control X1: Negative-eigenvalue non-PSD matrix MUST be rejected
    K_bad = np.diag([1.0, 2.0, -0.5, 1.0, 1.0, 1.0, 1.0, 1.0])
    assert PmtpUnlabeledPsdProcrustes.align_psd_grams(K_A, K_bad)["status"] == "REJECTED_NON_PSD"

    # Control X2: Distinct-spectrum random PSD matrix MUST yield non-trivial Bures-Wasserstein distance > 0.5
    Y = rng.standard_normal((n, 16)) * 3.5
    K_diff = Y @ Y.T + 0.1 * np.eye(n)
    res_diff = PmtpUnlabeledPsdProcrustes.align_psd_grams(K_A, K_diff)
    assert res_diff["bures_wasserstein_dist"] > 0.5

    # Edge case (Deep-Council Round 1 mitigation): Rank-deficient PSD (rank 3 out of 8)
    X_low = rng.standard_normal((n, 3))
    K_low_A = X_low @ X_low.T
    K_low_B = U_unk @ K_low_A @ U_unk.T
    res_low = PmtpUnlabeledPsdProcrustes.align_psd_grams(K_low_A, K_low_B)
    assert res_low["status"] == "AEONIXI_PROCRUSTES_CERTIFIED"
    assert res_low["stiefel_defect"] <= 1e-14
    assert res_low["frobenius_alignment_error"] <= 1e-11


def test_aeonixi_condition_number_sweep_and_scale():
    """Deep-Council Round 2 guardrail: sweep kappa in [1e2..1e12] and N=64."""
    rng = np.random.default_rng(20261202)
    N = 64
    U = polar_retract_order4_np(rng.standard_normal((N, N)), steps=5)
    Q_rot = polar_retract_order4_np(rng.standard_normal((N, N)), steps=5)
    for kappa in (1e2, 1e6, 1e10, 1e12):
        eigs = np.geomspace(1.0, 1.0 / kappa, N)
        K_A = (U * eigs) @ U.T
        K_B = Q_rot @ K_A @ Q_rot.T
        res = PmtpUnlabeledPsdProcrustes.align_psd_grams(K_A, K_B)
        assert res["status"] == "AEONIXI_PROCRUSTES_CERTIFIED"
        assert res["stiefel_defect"] <= 1e-14
        assert res["frobenius_alignment_error"] <= 1e-10
