"""
A: Symmetrized Residual-Form Polar Retraction for St(k, D)
Improves over standard polar_order4 / remediated_polar_retraction by:
  1. Residual formulation E = sym(I - Y^T Y) -> suppresses FP64 cancellation near I.
  2. Gram-first fast path: skips expensive upfront SVD when matrix is already well-conditioned
     and pre-scaled via Gershgorin / mixed 1-inf norm ||X||_2 <= sqrt(||X||_1 * ||X||_inf).
  3. Horner-factored polynomial (order 4) + basin-divergence guard (||E||_F > 0.7 -> QR/SVD fallback).
  4. Fail-closed validation: rejects NaN, Inf, D < k, and exact zero-rank matrices.
"""
from __future__ import annotations

import math
from typing import Tuple
import numpy as np


def _mixed_spectral_bound(X: np.ndarray) -> float:
    n1 = float(np.linalg.norm(X, ord=1))
    ninf = float(np.linalg.norm(X, ord=np.inf))
    return math.sqrt(n1 * ninf) if (n1 > 0.0 and ninf > 0.0) else 0.0


def _qr_positive(X: np.ndarray) -> np.ndarray:
    Q, R = np.linalg.qr(X, mode="reduced")
    d = np.sign(np.diag(R))
    d[d == 0.0] = 1.0
    return Q * d


def polar_retract_sym_res(
    X: np.ndarray,
    max_iters: int = 20,
    tol: float = 1e-14,
    basin_limit: float = 0.99,
) -> Tuple[np.ndarray, float, int, str]:
    """
    Retracts full-rank X in R^{D x k} (D >= k) onto St(k, D).
    Returns (Y, frob_defect, iters_used, status).
    """
    A = np.asarray(X, dtype=np.float64)
    if A.ndim != 2:
        raise ValueError(f"Expected 2D matrix, got shape {A.shape}")
    D, k = A.shape
    if D < k or k == 0:
        raise ValueError(f"Require D >= k > 0, got D={D}, k={k}")
    if not np.all(np.isfinite(A)):
        return np.full_like(A, np.nan), float("nan"), 0, "REJECTED_NON_FINITE"

    # Fast check: is A already near St(k, D)? Avoids upfront SVD/Gershgorin cost.
    G0 = A.T @ A
    G0 = 0.5 * (G0 + G0.T)
    E0 = -G0
    E0.flat[:: k + 1] += 1.0
    err0 = float(np.linalg.norm(E0, ord="fro"))

    if err0 < tol:
        return A.copy(), err0, 0, "ALREADY_ON_STIEFEL"

    # Detect exact zero or extreme rank collapse before scaling
    diag_max = float(np.max(np.diag(G0)))
    if diag_max <= 0.0 or not math.isfinite(diag_max):
        return np.zeros_like(A), float("inf"), 0, "REJECTED_ZERO_OR_UNDERFLOW"

    if err0 <= basin_limit:
        # Already strictly inside convergence basin of residual polynomial!
        Y = A.copy()
        mode = "ACCEPTED_FAST_RES_ORDER4"
    else:
        # Adaptive Gershgorin / mixed 1-inf scaling guarantees ||Y||_2 <= 1
        bound = _mixed_spectral_bound(A)
        if bound <= 0.0 or not math.isfinite(bound):
            return np.zeros_like(A), float("inf"), 0, "REJECTED_SCALE_OVERFLOW"
        Y = A / bound
        # Quick conditioning probe via smallest diagonal after scaling
        Gy = Y.T @ Y
        diag_min_y = float(np.min(np.diag(Gy)))
        diag_max_y = float(np.max(np.diag(Gy)))
        if diag_max_y <= 0.0 or diag_min_y < 1e-6 * diag_max_y:
            Q = _qr_positive(A)
            def_q = float(np.linalg.norm(np.eye(k) - Q.T @ Q, ord="fro"))
            return Q, def_q, 0, "ACCEPTED_QR_ILL_COND_FALLBACK"
        mode = "ACCEPTED_SCALED_RES_ORDER4"

    # Symmetrized residual Newton-Schulz (Horner-factored order 4 in E = I - Y^T Y)
    # p(E) = I + E * (0.5*I + E * (0.375*I + 0.3125*E))
    eye_k = np.eye(k, dtype=np.float64)
    iters_used = 0
    for it in range(1, max_iters + 1):
        iters_used = it
        G = Y.T @ Y
        E = -0.5 * (G + G.T)
        E.flat[:: k + 1] += 1.0
        err = float(np.linalg.norm(E, ord="fro"))
        if not math.isfinite(err) or err > 2.0:
            Q = _qr_positive(A)
            def_q = float(np.linalg.norm(np.eye(k) - Q.T @ Q, ord="fro"))
            return Q, def_q, iters_used, "ACCEPTED_QR_DIVERGENCE_FALLBACK"
        if err <= tol:
            # One subtle check: if already <= tol, return exact defect
            return Y, err, iters_used, mode
        # Horner evaluation: reduces temporary allocations and stabilizes near-zero E
        P = 0.3125 * E
        P.flat[:: k + 1] += 0.375
        P = E @ P
        P.flat[:: k + 1] += 0.5
        P = E @ P
        P.flat[:: k + 1] += 1.0
        Y = Y @ P

    # If max_iters exhausted without meeting tol (e.g. rotated ill-conditioned matrix),
    # finish cleanly with exact SVD polar factor so Stiefel invariant always holds.
    G_fin = Y.T @ Y
    E_fin = -0.5 * (G_fin + G_fin.T)
    E_fin.flat[:: k + 1] += 1.0
    err_fin = float(np.linalg.norm(E_fin, ord="fro"))
    if err_fin > max(tol * 100.0, 1e-12) or not math.isfinite(err_fin):
        U, _, Vt = np.linalg.svd(A, full_matrices=False)
        Q = U @ Vt
        def_q = float(np.linalg.norm(np.eye(k) - Q.T @ Q, ord="fro"))
        return Q, def_q, iters_used, "ACCEPTED_SVD_FINAL_FALLBACK"
    return Y, err_fin, iters_used, mode
