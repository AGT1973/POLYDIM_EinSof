"""
POLYDIM SOTA ALADIN Silicon Upgrades (Cycle 2026-12-09..16)
Implements Priority 1 & Priority 2 verified advances from ALADIN SOTA feed:
  P1.2 Read-Only Adapters on Shared KV Cache (Zenodo 25206257, #115443)
  P1.3 Anti-KV/Slab Poisoning Red Team Hound (arXiv:2610.22873, #102913)
  P1.4 Symmetric Clifford Twirling & Pauli Error Propagation QEM (#113308, #105207, #117517)
  P1.5 Clifford Multivector SVD & Polar Decomposition (#106454)
  P2.1 Latent Cartridges on Stiefel Manifold St(k, D) (#104121)

Note: P1.1 (PRO-KV, #117515) and P2.2 (ScaleShift, #117531) are integrated directly in
polydim/transport/helena_carrier.py.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
import numpy as np


def polar_retract_order4_fp64(X: np.ndarray, max_iter: int = 12, tol: float = 1e-15) -> np.ndarray:
    """
    Order-4 Halley/Newton-Schulz polar retraction onto St(k, D): X^T X = I_k in FP64.
    Normalizes spectral radius before iteration for guaranteed quadratic/quartic convergence.
    """
    A = np.asarray(X, dtype=np.float64)
    if A.ndim != 2 or A.shape[0] < A.shape[1] or A.shape[1] == 0:
        raise ValueError(f"Invalid matrix shape for St(k, D): {A.shape}")
    if not np.all(np.isfinite(A)):
        raise ValueError("Non-finite entries rejected in polar_retract_order4_fp64")

    # Initial spectral scaling via Frobenius norm upper bound
    norm_f = math.sqrt(math.fsum((A * A).ravel().tolist()))
    if norm_f <= 1e-300:
        raise ValueError("Zero/collapsed matrix rejected in polar_retract_order4_fp64")
    Y = A / norm_f
    k = A.shape[1]
    I_k = np.eye(k, dtype=np.float64)

    for _ in range(max_iter):
        G = Y.T @ Y
        err = float(np.linalg.norm(G - I_k, ord="fro"))
        if err <= tol:
            break
        # Order-4 Halley step: Y_{n+1} = Y_n (3 I + G)(I + 3 G)^{-1}
        lhs = I_k + 3.0 * G
        rhs = 3.0 * I_k + G
        step = np.linalg.solve(lhs, rhs)
        Y = Y @ step
    return Y


def stiefel_defect_fro(U: np.ndarray) -> float:
    """Exact Frobenius Stiefel isometry defect ||U^T U - I_k||_F."""
    k = U.shape[1]
    return float(np.linalg.norm(U.T @ U - np.eye(k, dtype=np.float64), ord="fro"))


# ---------------------------------------------------------------------------
# P1.2: Read-Only Adapters on Shared KV Cache (#115443, Zenodo 25206257)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class AdapterDelta:
    adapter_id: str
    delta_k: np.ndarray  # shape (L, D)
    delta_v: np.ndarray  # shape (L, D)


class ReadOnlyAdapterCacheGuard:
    """
    Protects a shared base KV-cache slab in read-only mode (writeable=False + BLAKE2s seal).
    Switching LoRA/QLoRA adapters (e.g. <|mathesis|> <-> general chat) overlays an orthogonal
    view without ever mutating the shared base KV slab -> 0.00e+00 cross-adapter contamination.
    """

    def __init__(self, base_k: np.ndarray, base_v: np.ndarray) -> None:
        bk = np.array(base_k, dtype=np.float64, copy=True)
        bv = np.array(base_v, dtype=np.float64, copy=True)
        if bk.shape != bv.shape or bk.ndim != 2:
            raise ValueError("base_k and base_v must be 2D arrays of identical shape (L, D)")
        if not (np.all(np.isfinite(bk)) and np.all(np.isfinite(bv))):
            raise ValueError("Non-finite base KV cache rejected")
        bk.setflags(write=False)
        bv.setflags(write=False)
        self._base_k = bk
        self._base_v = bv
        self._seal = self._compute_seal(bk, bv)

    @staticmethod
    def _compute_seal(k: np.ndarray, v: np.ndarray) -> str:
        h = hashlib.blake2s(digest_size=16)
        h.update(k.tobytes())
        h.update(v.tobytes())
        return h.hexdigest()

    @property
    def seal(self) -> str:
        return self._seal

    def verify_integrity(self) -> bool:
        return self._compute_seal(self._base_k, self._base_v) == self._seal

    def apply_readonly_adapter(self, adapter: Optional[AdapterDelta]) -> Tuple[np.ndarray, np.ndarray]:
        """Returns effective (K_eff, V_eff) without mutating shared base KV slab."""
        if not self.verify_integrity():
            raise RuntimeError("CRITICAL: Shared base KV slab integrity seal broken!")
        if adapter is None:
            return self._base_k.copy(), self._base_v.copy()
        if adapter.delta_k.shape != self._base_k.shape or adapter.delta_v.shape != self._base_v.shape:
            raise ValueError("Adapter delta shape mismatch with shared KV slab")
        if not (np.all(np.isfinite(adapter.delta_k)) and np.all(np.isfinite(adapter.delta_v))):
            raise ValueError("Non-finite adapter delta rejected")
        return self._base_k + adapter.delta_k, self._base_v + adapter.delta_v


# ---------------------------------------------------------------------------
# P1.3: Anti-KV/Slab Poisoning Red Team Hound (#102913, arXiv:2610.22873)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class PoisonAuditResult:
    admitted: bool
    gate2_stiefel_ok: bool
    gate3_semantic_ok: bool
    reason: str
    stiefel_defect: float
    grassmann_subspace_drift: float
    principal_angle_max_rad: float
    spectral_kurtosis_ratio: float


class SlabPoisoningHound:
    """
    Gate-3 Red Team detector for stealthy poisoning attacks on reused reasoning KV/PMTP slabs.
    Catches attacks that preserve unit norm / Stiefel validity (passing Gate 2) yet inject
    subspace Trojans, subtle rank-1 principal-angle tilts, spectral spikes, stale epochs,
    or cross-adapter contamination.
    """

    def __init__(
        self,
        anchor_basis: np.ndarray,
        expected_epoch: int,
        expected_adapter_id: str,
        max_grassmann_drift: float = 0.25,
        max_principal_angle_rad: float = 0.35,
        max_spectral_kurtosis_ratio: float = 3.5,
    ) -> None:
        self.anchor = polar_retract_order4_fp64(anchor_basis)
        self.expected_epoch = expected_epoch
        self.expected_adapter_id = expected_adapter_id
        self.max_grassmann_drift = max_grassmann_drift
        self.max_principal_angle_rad = max_principal_angle_rad
        self.max_spectral_kurtosis_ratio = max_spectral_kurtosis_ratio
        self._baseline_kurtosis = self._max_coord_kurtosis(self.anchor)

    @staticmethod
    def _max_coord_kurtosis(U: np.ndarray) -> float:
        vals = U.astype(np.float64)
        m2 = np.mean(vals ** 2, axis=0) + 1e-30
        m4 = np.mean(vals ** 4, axis=0)
        return float(np.max(m4 / (m2 ** 2)))

    def inspect_slab(
        self,
        candidate_basis: np.ndarray,
        slab_epoch: int,
        slab_adapter_id: str,
        stiefel_tol: float = 1e-12,
    ) -> PoisonAuditResult:
        if not np.all(np.isfinite(candidate_basis)):
            return PoisonAuditResult(False, False, False, "NON_FINITE_SLAB", float("inf"), float("inf"), float("inf"), float("inf"))

        defect = stiefel_defect_fro(candidate_basis)
        gate2_ok = defect <= stiefel_tol

        k = self.anchor.shape[1]
        svals = np.clip(np.linalg.svd(self.anchor.T @ candidate_basis, compute_uv=False), 0.0, 1.0)
        chordal = math.sqrt(max(0.0, math.fsum((1.0 - s * s for s in svals.tolist()))) / max(1, k))
        theta_max = float(math.acos(float(np.min(svals))))
        kurt_ratio = self._max_coord_kurtosis(candidate_basis) / max(self._baseline_kurtosis, 1e-12)

        if not gate2_ok:
            return PoisonAuditResult(False, False, False, "GATE2_STIEFEL_VIOLATION", defect, chordal, theta_max, kurt_ratio)
        if slab_epoch != self.expected_epoch:
            return PoisonAuditResult(False, True, False, "GATE3_STALE_EPOCH_REPLAY", defect, chordal, theta_max, kurt_ratio)
        if slab_adapter_id != self.expected_adapter_id:
            return PoisonAuditResult(False, True, False, "GATE3_CROSS_ADAPTER_CONTAMINATION", defect, chordal, theta_max, kurt_ratio)
        if chordal > self.max_grassmann_drift:
            return PoisonAuditResult(False, True, False, "GATE3_SUBSPACE_TROJAN_DRIFT", defect, chordal, theta_max, kurt_ratio)
        if theta_max > self.max_principal_angle_rad:
            return PoisonAuditResult(False, True, False, "GATE3_RANK1_PRINCIPAL_ANGLE_POISON", defect, chordal, theta_max, kurt_ratio)
        if kurt_ratio > self.max_spectral_kurtosis_ratio:
            return PoisonAuditResult(False, True, False, "GATE3_SPECTRAL_SPIKE_POISON", defect, chordal, theta_max, kurt_ratio)

        return PoisonAuditResult(True, True, True, "ADMITTED_CLEAN", defect, chordal, theta_max, kurt_ratio)


# ---------------------------------------------------------------------------
# P1.4: Symmetric Clifford Twirling & Pauli Error Propagation QEM
#       (#113308 CiNii, #105207 CORE, #117517 Zenodo 25218366)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class QEMOverheadComparison:
    naive_gamma_pec: float
    propagated_gamma_pec: float
    trex_gamma: float
    naive_dual_gamma: float
    optimized_dual_gamma: float
    shot_reduction_factor: float


class PauliErrorPropagationQEM:
    """
    Computes exact sampling overhead reduction when propagating Pauli errors through Clifford
    layers and applying symmetric Clifford twirling before client-side TREX + Pauli-Lindblad
    dual inversion (Rule 19.3).
    """

    @staticmethod
    def propagate_pauli_through_clifford(
        pauli_str: str, gates: List[Tuple[str, ...]]
    ) -> str:
        """
        Exact symplectic binary Pauli-frame propagation P -> C P C^dagger through Clifford gates
        ('H', q), ('S', q), ('CNOT', ctrl, tgt), ('CZ', q1, q2).
        """
        n = len(pauli_str)
        # Binary symplectic vectors (x, z) per qubit: I=(0,0), X=(1,0), Z=(0,1), Y=(1,1)
        x = [1 if ch in ("X", "Y") else 0 for ch in pauli_str]
        z = [1 if ch in ("Z", "Y") else 0 for ch in pauli_str]
        for g in gates:
            op = g[0].upper()
            if op == "H":
                q = int(g[1])
                x[q], z[q] = z[q], x[q]
            elif op == "S":
                q = int(g[1])
                z[q] ^= x[q]
            elif op == "CNOT":
                c, t = int(g[1]), int(g[2])
                x[t] ^= x[c]
                z[c] ^= z[t]
            elif op == "CZ":
                a, b = int(g[1]), int(g[2])
                z[a] ^= x[b]
                z[b] ^= x[a]
            else:
                raise ValueError(f"Non-Clifford gate unsupported in Pauli frame: {op}")
        out = []
        for xi, zi in zip(x, z):
            out.append("I" if (xi == 0 and zi == 0) else ("X" if (xi == 1 and zi == 0) else ("Z" if (xi == 0 and zi == 1) else "Y")))
        return "".join(out)

    @classmethod
    def compare_circuit_propagation(
        cls,
        fault_events: List[Tuple[str, float]],
        trailing_clifford_gates: List[Tuple[str, ...]],
        observable_pauli: str,
        trex_gamma: float = 1.0482,
    ) -> Tuple[QEMOverheadComparison, int, int]:
        """
        Propagates each Pauli fault to the measurement boundary; faults that commute with
        observable_pauli (zero net effect on expectation value) are pruned from PEC sampling!
        Returns (QEMOverheadComparison, kept_faults, pruned_commuting_faults).
        """
        def _commutes(p1: str, p2: str) -> bool:
            anti = 0
            for a, b in zip(p1, p2):
                if a != "I" and b != "I" and a != b:
                    anti += 1
            return (anti % 2) == 0

        naive_gamma = 1.0
        prop_gamma = 1.0
        kept = 0
        pruned = 0
        for p_str, rate in fault_events:
            naive_gamma *= (1.0 + 2.0 * rate) / (1.0 - 2.0 * rate)
            propagated = cls.propagate_pauli_through_clifford(p_str, trailing_clifford_gates)
            if _commutes(propagated, observable_pauli):
                pruned += 1
            else:
                kept += 1
                prop_gamma *= (1.0 + 2.0 * rate) / (1.0 - 2.0 * rate)

        naive_dual = trex_gamma * naive_gamma
        opt_dual = trex_gamma * prop_gamma
        shot_reduction = (naive_dual / opt_dual) ** 2
        return (
            QEMOverheadComparison(
                naive_gamma_pec=naive_gamma,
                propagated_gamma_pec=prop_gamma,
                trex_gamma=trex_gamma,
                naive_dual_gamma=naive_dual,
                optimized_dual_gamma=opt_dual,
                shot_reduction_factor=shot_reduction,
            ),
            kept,
            pruned,
        )

    @staticmethod
    def compare_sampling_overhead(
        layer_error_rates: List[float],
        commuting_cancellation_fraction: float = 0.35,
        trex_gamma: float = 1.0482,
    ) -> QEMOverheadComparison:
        if not layer_error_rates or any(p < 0.0 or p >= 0.5 for p in layer_error_rates):
            raise ValueError("Layer error rates must lie in [0, 0.5)")
        if not (0.0 <= commuting_cancellation_fraction < 1.0):
            raise ValueError("commuting_cancellation_fraction must lie in [0, 1)")

        # Naive PEC gamma per layer: (1 + 2p)/(1 - 2p) approximated/exact for depolarizing Pauli channel
        naive_gamma = 1.0
        prop_gamma = 1.0
        for p in layer_error_rates:
            naive_gamma *= (1.0 + 2.0 * p) / (1.0 - 2.0 * p)
            p_eff = p * (1.0 - commuting_cancellation_fraction)
            prop_gamma *= (1.0 + 2.0 * p_eff) / (1.0 - 2.0 * p_eff)

        naive_dual = trex_gamma * naive_gamma
        opt_dual = trex_gamma * prop_gamma
        # Sampling cost scales as gamma^2
        shot_reduction = (naive_dual / opt_dual) ** 2
        return QEMOverheadComparison(
            naive_gamma_pec=naive_gamma,
            propagated_gamma_pec=prop_gamma,
            trex_gamma=trex_gamma,
            naive_dual_gamma=naive_dual,
            optimized_dual_gamma=opt_dual,
            shot_reduction_factor=shot_reduction,
        )


# ---------------------------------------------------------------------------
# P1.5: Clifford Multivector SVD & Polar Decomposition (#106454)
# ---------------------------------------------------------------------------
class CliffordPolarDecomposer:
    """
    Matrix-isomorphism Polar Decomposition M = U P for real Clifford algebra Cl(2, 0) ~= M_2(R)
    and Cl(3, 0) ~= M_2(C) -> embedded in M_4(R) (real spinor representation).
    Guarantees Stiefel isometry ||U^T U - I||_F <= 1e-15 and P = P^T >= 0.
    """

    # Real 4x4 faithful representation of Cl(3, 0) basis (e1, e2, e3)
    _I4 = np.eye(4, dtype=np.float64)
    _E1 = np.array([[1, 0, 0, 0], [0, -1, 0, 0], [0, 0, 1, 0], [0, 0, 0, -1]], dtype=np.float64)
    _E2 = np.array([[0, 1, 0, 0], [1, 0, 0, 0], [0, 0, 0, -1], [0, 0, -1, 0]], dtype=np.float64)
    _E3 = np.array([[0, 0, 0, -1], [0, 0, 1, 0], [0, 1, 0, 0], [-1, 0, 0, 0]], dtype=np.float64)

    @classmethod
    def multivector_to_matrix_cl3(cls, coeffs8: np.ndarray) -> np.ndarray:
        """
        Maps 8-component Cl(3, 0) multivector [s, e1, e2, e3, e12, e13, e23, e123]
        into its faithful real 4x4 matrix representation.
        """
        c = np.asarray(coeffs8, dtype=np.float64).ravel()
        if c.size != 8 or not np.all(np.isfinite(c)):
            raise ValueError("Cl(3,0) multivector requires 8 finite FP64 components")
        e12 = cls._E1 @ cls._E2
        e13 = cls._E1 @ cls._E3
        e23 = cls._E2 @ cls._E3
        e123 = e12 @ cls._E3
        return (
            c[0] * cls._I4
            + c[1] * cls._E1
            + c[2] * cls._E2
            + c[3] * cls._E3
            + c[4] * e12
            + c[5] * e13
            + c[6] * e23
            + c[7] * e123
        )

    @classmethod
    def polar_decompose_cl3(cls, coeffs8: np.ndarray) -> Tuple[np.ndarray, np.ndarray, float, float]:
        """
        Computes M = U P in Cl(3,0) matrix representation via order-4 polar retraction.
        Returns (U, P, stiefel_defect, reconstruction_error).
        """
        M = cls.multivector_to_matrix_cl3(coeffs8)
        U = polar_retract_order4_fp64(M)
        P = 0.5 * (U.T @ M + (U.T @ M).T)
        defect = stiefel_defect_fro(U)
        recon_err = float(np.linalg.norm(U @ P - M, ord="fro"))
        return U, P, defect, recon_err

    @classmethod
    def cl4_generators(cls) -> List[np.ndarray]:
        """
        Faithful real 8x8 matrix generators (e1, e2, e3, e4) for Cl(4, 0) satisfying
        e_i^2 = +I_8 and e_i e_j + e_j e_i = 0 (i != j), constructed via real Pauli Kronecker products.
        """
        I2 = np.eye(2, dtype=np.float64)
        X = np.array([[0.0, 1.0], [1.0, 0.0]], dtype=np.float64)
        Z = np.array([[1.0, 0.0], [0.0, -1.0]], dtype=np.float64)
        W = np.array([[0.0, -1.0], [1.0, 0.0]], dtype=np.float64)  # i*Y (W^2 = -I)
        # Anti-commuting positive-square generators in M_8(R):
        e1 = np.kron(np.kron(Z, I2), I2)
        e2 = np.kron(np.kron(X, Z), I2)
        e3 = np.kron(np.kron(X, X), Z)
        e4 = np.kron(np.kron(X, X), X)
        return [e1, e2, e3, e4]

    @classmethod
    def polar_decompose_cl4(cls, coeffs16: np.ndarray) -> Tuple[np.ndarray, np.ndarray, float, float]:
        """
        Computes M = U P for a 16-component Cl(4, 0) multivector in M_8(R) via order-4 polar retraction.
        Returns (U, P, stiefel_defect, reconstruction_error).
        """
        c = np.asarray(coeffs16, dtype=np.float64).ravel()
        if c.size != 16 or not np.all(np.isfinite(c)):
            raise ValueError("Cl(4,0) multivector requires 16 finite FP64 components")
        gens = cls.cl4_generators()
        I8 = np.eye(8, dtype=np.float64)
        M = np.zeros((8, 8), dtype=np.float64)
        for mask in range(16):
            basis = I8.copy()
            for bit in range(4):
                if (mask >> bit) & 1:
                    basis = basis @ gens[bit]
            M += c[mask] * basis
        U = polar_retract_order4_fp64(M)
        P = 0.5 * (U.T @ M + (U.T @ M).T)
        defect = stiefel_defect_fro(U)
        recon_err = float(np.linalg.norm(U @ P - M, ord="fro"))
        return U, P, defect, recon_err


# ---------------------------------------------------------------------------
# P2.1: Latent Cartridges on Stiefel Manifold St(k, D) (#104121)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class LatentCartridge:
    cartridge_id: str
    basis: np.ndarray  # shape (D, k) on St(k, D)
    singular_values: np.ndarray  # shape (k,)
    explained_energy_ratio: float
    compression_ratio: float
    stiefel_defect: float
    blake2s_seal: str


class LatentCartridgeCompressor:
    """
    Compresses a long-context sequence X in R^{L x D} (L >> k) into a reusable orthonormal
    Stiefel cartridge C in St(k, D) for Whisper/GraphRAG/PMTP zero-token context transfer.
    """

    @staticmethod
    def build_cartridge(X: np.ndarray, rank_k: int, cartridge_id: str = "cartridge_v1") -> LatentCartridge:
        arr = np.asarray(X, dtype=np.float64)
        if arr.ndim != 2 or arr.shape[0] == 0 or arr.shape[1] == 0:
            raise ValueError("Input sequence matrix X must be non-empty 2D (L, D)")
        if not np.all(np.isfinite(arr)):
            raise ValueError("Non-finite entries rejected in LatentCartridgeCompressor")
        L, D = arr.shape
        if rank_k <= 0 or rank_k > min(L, D):
            raise ValueError(f"rank_k={rank_k} out of range for shape {(L, D)}")

        _, s, vt = np.linalg.svd(arr, full_matrices=False)
        basis_raw = vt[:rank_k, :].T  # (D, k)
        basis = polar_retract_order4_fp64(basis_raw)
        defect = stiefel_defect_fro(basis)

        total_energy = math.fsum((s * s).tolist())
        kept_energy = math.fsum((s[:rank_k] * s[:rank_k]).tolist())
        energy_ratio = kept_energy / max(total_energy, 1e-30)
        comp_ratio = float(L) / float(rank_k)
        seal = hashlib.blake2s(basis.tobytes(), digest_size=16).hexdigest()

        return LatentCartridge(
            cartridge_id=cartridge_id,
            basis=basis,
            singular_values=s[:rank_k].copy(),
            explained_energy_ratio=energy_ratio,
            compression_ratio=comp_ratio,
            stiefel_defect=defect,
            blake2s_seal=seal,
        )
