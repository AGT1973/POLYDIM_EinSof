"""Isolated silicon test for arXiv:2612.03409v1 (Indefinite Stiefel QR retraction).

Does not touch production DLLs (libpmtp_core.dll / libpmtp_pob.dll).
Verifies Q^T A Q = J, B = Q R, DGKS stability, and fail-closed Red-Team guards.
"""

from __future__ import annotations

import numpy as np
import pytest


def indefinite_qr_retract(
    B: np.ndarray, A: np.ndarray, J: np.ndarray, null_tol: float = 1e-12
) -> tuple[np.ndarray, np.ndarray]:
    """Factor B = Q R with Q^T A Q = J via DGKS-stabilized A-orthogonalization."""
    B = np.asarray(B, dtype=np.float64)
    A = np.asarray(A, dtype=np.float64)
    J = np.asarray(J, dtype=np.float64)

    if B.ndim != 2 or A.ndim != 2 or J.ndim != 2:
        raise ValueError("INVALID_RANK")
    n, k = B.shape
    if A.shape != (n, n) or J.shape != (k, k):
        raise ValueError("SHAPE_MISMATCH")
    if not (np.all(np.isfinite(B)) and np.all(np.isfinite(A)) and np.all(np.isfinite(J))):
        raise ValueError("NON_FINITE_INPUT")

    j_diag = np.diag(J)
    if not np.all(np.isin(j_diag, (-1.0, 1.0))):
        raise ValueError("INVALID_SIGNATURE_J")

    Q = np.zeros((n, k), dtype=np.float64)
    R = np.zeros((k, k), dtype=np.float64)

    for j in range(k):
        v = B[:, j].copy()
        # Two-pass DGKS A-orthogonalization
        for _ in range(2):
            for i in range(j):
                qi = Q[:, i]
                rij = j_diag[i] * float(np.dot(qi, A @ v))
                R[i, j] += rij
                v -= rij * qi
        quad = float(np.dot(v, A @ v))
        if not np.isfinite(quad) or abs(quad) < null_tol:
            raise ValueError(f"DEGENERATE_NULL_VECTOR_COL_{j}: quad={quad:.3e}")
        if np.sign(quad) != np.sign(j_diag[j]):
            raise ValueError(f"SIGNATURE_MISMATCH_COL_{j}: quad={quad:.3e}, j={j_diag[j]}")
        rjj = float(np.sqrt(abs(quad)))
        R[j, j] = rjj
        Q[:, j] = v / rjj

    return Q, R


def _make_well_conditioned_case(n: int = 128, k: int = 16, p: int = 10, seed: int = 20261223):
    rng = np.random.default_rng(seed)
    A = np.diag(np.concatenate([np.ones(n - p), -np.ones(p)]))
    J = np.diag(np.concatenate([np.ones(k - 4), -np.ones(4)]))
    B = rng.standard_normal((n, k))
    B[: n - p, k - 4 :] *= 0.05
    B[n - p :, : k - 4] *= 0.05
    B[n - p :, k - 4 :] *= 3.0
    return B, A, J


def test_indefinite_qr_isometry_and_reconstruction():
    B, A, J = _make_well_conditioned_case()
    Q, R = indefinite_qr_retract(B, A, J)
    defect = float(np.linalg.norm(Q.T @ A @ Q - J, ord="fro"))
    recon = float(np.linalg.norm(B - Q @ R, ord="fro") / np.linalg.norm(B, ord="fro"))
    assert defect <= 1e-13, f"Indefinite Stiefel defect too large: {defect:.3e}"
    assert recon <= 1e-14, f"Reconstruction error too large: {recon:.3e}"
    assert np.all(np.diag(R) > 0.0)


@pytest.mark.parametrize("bad_val", [np.nan, np.inf, -np.inf])
def test_indefinite_qr_blocks_non_finite(bad_val: float):
    B, A, J = _make_well_conditioned_case()
    B_bad = B.copy()
    B_bad[0, 0] = bad_val
    with pytest.raises(ValueError, match="NON_FINITE_INPUT"):
        indefinite_qr_retract(B_bad, A, J)


def test_indefinite_qr_blocks_null_vector():
    B, A, J = _make_well_conditioned_case(n=16, k=4, p=4)
    # Null vector wrt A: e_0 + e_{12} has quad = 1 - 1 = 0
    v = np.zeros(16)
    v[0] = 1.0
    v[12] = 1.0
    B_null = np.column_stack([v] * 4)
    with pytest.raises(ValueError, match="DEGENERATE_NULL_VECTOR_COL_0"):
        indefinite_qr_retract(B_null, A, J)


def test_indefinite_qr_blocks_signature_flip():
    B, A, J = _make_well_conditioned_case()
    with pytest.raises(ValueError, match="SIGNATURE_MISMATCH_COL_0"):
        indefinite_qr_retract(B, A, -J)
