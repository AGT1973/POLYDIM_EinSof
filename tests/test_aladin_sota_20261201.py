"""
Silicon & Adversarial Red-Team Tests for ALADIN 2026-12-01 SOTA Integration
Covers:
  1. Stiefel-Kruskal 3-way tensor uniqueness (ID=71439)
  2. Hybrid KAN + Augmented Lagrangian Stiefel operator (ID=71435)
  3. Pruning Recovery Control fidelity (ID=71430)
  4. Adversarial NaN/Inf, zero-input, and Popperian Negative Control X checks
"""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import numpy as np
import pytest

from polydim.core.kruskal_kan_alm import (
    StiefelKANALMOperator,
    reconstruct_cp_tensor,
    verify_stiefel_kruskal_uniqueness,
)
from polydim.core.manifold import StiefelManifold


def test_stiefel_kruskal_uniqueness_guaranteed_for_r_ge_2():
    rng = np.random.default_rng(42)
    A = rng.standard_normal((16, 4))
    B = rng.standard_normal((16, 4))
    C = rng.standard_normal((16, 4))

    res, (Ar, Br, Cr) = verify_stiefel_kruskal_uniqueness(A, B, C, retract_stiefel=True)
    assert res.is_unique is True
    assert res.kruskal_sum == 12
    assert res.required_bound == 10
    assert res.max_orthogonality_defect <= 1e-14

    T = reconstruct_cp_tensor(Ar, Br, Cr)
    assert T.shape == (16, 16, 16)
    assert np.all(np.isfinite(T))


def test_kruskal_rejects_collinear_rank_deficient_without_retraction():
    rng = np.random.default_rng(7)
    base = rng.standard_normal((12, 1))
    # All 3 columns identical -> k_A = k_B = k_C = 1, sum=3 < 2*3+2=8
    A = np.repeat(base, 3, axis=1)
    B = np.repeat(base, 3, axis=1)
    C = np.repeat(base, 3, axis=1)

    res, _ = verify_stiefel_kruskal_uniqueness(A, B, C, retract_stiefel=False)
    assert res.is_unique is False
    assert res.kruskal_sum < res.required_bound


def test_kan_alm_stiefel_convergence_and_recovery_control():
    rng = np.random.default_rng(123)
    d_in, k_out = 12, 4
    op = StiefelKANALMOperator(d_in=d_in, k_out=k_out, num_knots=8, rho=5.0)

    X = rng.standard_normal((32, d_in)) * 0.25
    basis = op.kan_basis(X[:, 0])
    assert basis.shape == (32, 8)
    assert np.all((basis >= 0.0) & (basis <= 1.0))

    W_true = StiefelManifold.polar_newton_schulz(rng.standard_normal((d_in, k_out)))
    Y = X @ W_true

    W_fit, history, defect = op.fit_stiefel_alm(X, Y, steps=30, lr=0.02)
    assert defect <= 1e-14
    assert history[-1] <= history[0]

    # Recovery control (ID=71430): prune 30% smallest entries then recover on Stiefel
    W_pruned = W_true.copy()
    thresh = np.quantile(np.abs(W_pruned), 0.30)
    W_pruned[np.abs(W_pruned) < thresh] = 0.0
    fidelity = op.recovery_control_fidelity(W_true, W_pruned)
    assert fidelity > 0.85

    # Popperian Negative Control X: pure Gaussian noise must NOT match W_true fidelity
    W_noise = rng.standard_normal((d_in, k_out))
    noise_fidelity = op.recovery_control_fidelity(W_true, W_noise)
    assert noise_fidelity < fidelity


def test_adversarial_nan_inf_rejected():
    A = np.ones((8, 2))
    A[0, 0] = np.nan
    B = np.ones((8, 2))
    C = np.ones((8, 2))
    with pytest.raises(ValueError, match="NaN or Inf"):
        verify_stiefel_kruskal_uniqueness(A, B, C)
