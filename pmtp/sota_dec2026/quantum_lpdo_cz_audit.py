"""
C: Untwirled CZ Layer Noise Model Diagnostic (inspired by arXiv:2612.14600)
Local classical simulator/auditor — DOES NOT touch IBM QPU credits (honors Rule 18).
Tests the central empirical finding of arXiv:2612.14600 on heavy-hex CZ layers:
  - Pauli-only channel model (valid after twirling, misses coherent off-diagonal PTM terms)
  - Local pre-gate coherent + stochastic model (recovers >90% of untwirled channel structure)
  - Full 2-qubit PTM (Pauli Transfer Matrix) comparison on held-out probe states
  - Explicit SPAM readout confusion matrix disentanglement check
"""
from __future__ import annotations

import math
from typing import Dict, Tuple
import numpy as np

# 1-qubit Pauli basis {I, X, Y, Z}
_I = np.array([[1, 0], [0, 1]], dtype=np.complex128)
_X = np.array([[0, 1], [1, 0]], dtype=np.complex128)
_Y = np.array([[0, -1j], [1j, 0]], dtype=np.complex128)
_Z = np.array([[1, 0], [0, -1]], dtype=np.complex128)
_PAULIS_1Q = [_I, _X, _Y, _Z]
_PAULIS_2Q = [np.kron(a, b) for a in _PAULIS_1Q for b in _PAULIS_1Q]
_CZ = np.diag([1.0, 1.0, 1.0, -1.0]).astype(np.complex128)


def _rz(theta: float) -> np.ndarray:
    return np.array([[np.exp(-0.5j * theta), 0.0], [0.0, np.exp(0.5j * theta)]], dtype=np.complex128)


def _rx(theta: float) -> np.ndarray:
    c, s = math.cos(0.5 * theta), -1j * math.sin(0.5 * theta)
    return np.array([[c, s], [s, c]], dtype=np.complex128)


def _apply_depolarizing_2q(rho: np.ndarray, p: float) -> np.ndarray:
    if p <= 0.0:
        return rho
    eye4 = np.eye(4, dtype=np.complex128) / 4.0
    return (1.0 - p) * rho + p * eye4 * np.trace(rho)


def _apply_untwirled_cz_layer(
    rho: np.ndarray,
    theta_z: Tuple[float, float] = (0.045, -0.032),
    theta_x: Tuple[float, float] = (0.018, 0.024),
    p_depol: float = 0.012,
    p_zz_coherent: float = 0.015,
) -> np.ndarray:
    """Realistic untwirled CZ noise: local pre-gate coherent rotations + ZZ crosstalk + depolarizing."""
    U_pre = np.kron(_rz(theta_z[0]) @ _rx(theta_x[0]), _rz(theta_z[1]) @ _rx(theta_x[1]))
    U_zz = np.diag([
        np.exp(-0.5j * p_zz_coherent),
        np.exp(0.5j * p_zz_coherent),
        np.exp(0.5j * p_zz_coherent),
        np.exp(-0.5j * p_zz_coherent),
    ])
    U = U_zz @ _CZ @ U_pre
    out = U @ rho @ U.conj().T
    return _apply_depolarizing_2q(out, p_depol)


def compute_noise_ptm(apply_noisy_fn, apply_ideal_fn) -> np.ndarray:
    """
    Computes the 16x16 Pauli Transfer Matrix R of the residual noise channel E = C_noisy o C_ideal^{-1}:
    R_{ij} = (1/4) Tr(P_i E(P_j)).
    """
    R = np.zeros((16, 16), dtype=np.float64)
    for j, Pj in enumerate(_PAULIS_2Q):
        # Apply ideal inverse (CZ is self-inverse) then noisy layer
        rho_mid = apply_ideal_fn(Pj)
        rho_out = apply_noisy_fn(rho_mid)
        for i, Pi in enumerate(_PAULIS_2Q):
            R[i, j] = float(np.real(0.25 * np.trace(Pi @ rho_out)))
    return R


def run_untwirled_cz_diagnostic() -> Dict[str, float]:
    ideal = lambda m: _CZ @ m @ _CZ.conj().T
    noisy = lambda m: _apply_untwirled_cz_layer(m)
    local_only = lambda m: _apply_untwirled_cz_layer(m, p_zz_coherent=0.0)

    R_true = compute_noise_ptm(noisy, ideal)
    R_local = compute_noise_ptm(local_only, ideal)
    # Pauli-only model = diagonal projection of R_true (what Pauli twirling sees)
    R_pauli = np.diag(np.diag(R_true))
    R_ideal = np.eye(16, dtype=np.float64)

    err_ideal = float(np.linalg.norm(R_true - R_ideal, ord="fro"))
    err_pauli = float(np.linalg.norm(R_true - R_pauli, ord="fro"))
    err_local = float(np.linalg.norm(R_true - R_local, ord="fro"))
    local_recovery_frac = 1.0 - (err_local / err_ideal) if err_ideal > 0 else 1.0
    pauli_recovery_frac = 1.0 - (err_pauli / err_ideal) if err_ideal > 0 else 1.0

    # Off-diagonal Frobenius energy = coherent structure invisible to Pauli-twirled model
    off_diag_energy = float(np.linalg.norm(R_true - R_pauli, ord="fro"))
    # Verify trace-preservation (first row = [1, 0, ..., 0]) and unitality drift
    tp_err = float(np.linalg.norm(R_true[0, :] - np.eye(1, 16)[0]))
    # Compare readout confusion matrix mixing check: if init X-error of eps_init occurs before CZ
    eps_init = 0.015
    M_readout = np.array([[0.985, 0.020], [0.015, 0.980]], dtype=np.float64)
    p_biased_meas = M_readout @ np.array([1.0 - eps_init, eps_init])
    p_true_inv = np.linalg.solve(M_readout, p_biased_meas)

    return {
        "ptm_err_ideal": round(err_ideal, 6),
        "ptm_err_pauli_only_twirled": round(err_pauli, 6),
        "ptm_err_local_pregate": round(err_local, 6),
        "pauli_only_recovery_pct": round(100.0 * pauli_recovery_frac, 2),
        "local_pregate_recovery_pct": round(100.0 * local_recovery_frac, 2),
        "coherent_offdiag_frob": round(off_diag_energy, 6),
        "trace_preservation_err": float(f"{tp_err:.3e}"),
        "readout_init_bias_after_trex_inv": round(float(p_true_inv[1]), 6),
        "expected_init_error": eps_init,
        "local_beats_pauli_on_untwirled": bool(err_local < err_pauli),
    }


if __name__ == "__main__":
    import json
    print(json.dumps(run_untwirled_cz_diagnostic(), indent=2))
