# ============================================================================
# PMTP LATENT DYNAMICS, RADIAL EXCESS CONTROL & MVM SOUL PRUNING
# Proyecto: PMTP / MVM (Polydim Memory Tensor Protocol & Hormigas Digitales)
# Autor: Ariel García Traba — Independent Research / POLYDIM-EinsofOS
# ============================================================================
"""
Módulo de dinámicas latentes continuas en St(k, D) y extracción de núcleo ("alma
sola") para MVM, integrando invariantes SOTA verificados en silicio:
  1. Control de exceso radial y detección de colapso espectral de rango
     (Wander Don't Drift / Continuous Latent Reasoning Representation Collapse).
  2. Sonda lineal de parada temprana en equilibrio geodésico (LiTe / Look Ahead).
  3. Poda por Block Influence y extracción del alma ortonormalizada en St(r, D)
     mediante SVD truncada + retracción polar orden 4 (MVM vs. SSD streaming).
"""

from dataclasses import dataclass
import math
from typing import Optional, Tuple

import numpy as np

from .pmtp_procrustes import PmtpOrthogonalProcrustes
from .pmtp_residual_splice import stiefel_polar_retraction_order4

_MAX_ABS_SAFE = 1e150


def _validate_2d_fp64(arr: np.ndarray, name: str, require_tall: bool = True) -> np.ndarray:
    """Valida entrada finita FP64 y normaliza vectores 1D a matriz columna (D, 1)."""
    raw = np.asarray(arr)
    if raw.dtype == np.bool_ or raw.dtype.kind in ("O", "U", "S", "V", "c"):
        raise ValueError(f"{name} debe ser arreglo real numérico, recibido dtype={raw.dtype}")
    x = raw.astype(np.float64, copy=False)
    if x.ndim == 1:
        x = x[:, None]
    if x.ndim != 2 or x.size == 0 or not bool(np.all(np.isfinite(x))):
        raise ValueError(f"{name} debe ser matriz 1D/2D no vacía y finita")
    max_abs = float(np.max(np.abs(x)))
    if not math.isfinite(max_abs) or max_abs > _MAX_ABS_SAFE:
        raise ValueError(f"{name} excede cota segura de magnitud ({max_abs:.3e} > {_MAX_ABS_SAFE:.1e})")
    if require_tall and x.shape[0] < x.shape[1]:
        raise ValueError(f"{name} requiere D >= k para St(k, D), recibido {x.shape}")
    return x


@dataclass(frozen=True)
class LatentGeometryReport:
    """Diagnóstico geométrico y espectral de un estado latente X in R^{D x k}."""

    d: int
    k: int
    radial_excess_max: float
    radial_excess_rms: float
    effective_rank: float
    collapse_ratio: float
    condition_number: float
    stiefel_defect: float
    on_stiefel: bool
    collapsed: bool


@dataclass(frozen=True)
class EquilibriumStopVerdict:
    """Veredicto fail-closed de parada temprana en razonamiento latente."""

    step_index: int
    should_halt: bool
    healthy: bool
    reason: str
    grassmann_delta: float
    probe_score: Optional[float]
    probe_delta: Optional[float]
    settled_streak: int
    report: Optional[LatentGeometryReport]


@dataclass(frozen=True)
class LayerInfluenceVerdict:
    """Resultado de Block Influence 1 - E[cos(h_in, h_out)] para poda MVM."""

    mean_cosine: float
    block_influence: float
    prunable: bool
    num_tokens: int
    dim: int


@dataclass(frozen=True)
class MvmSoulReport:
    """Núcleo compacto ortonormalizado en St(r, D) extraído de un tensor denso."""

    original_shape: Tuple[int, int]
    kept_rank: int
    retained_energy: float
    compression_ratio: float
    stiefel_defect: float
    soul_basis: np.ndarray


def measure_radial_excess_and_collapse(
    X: np.ndarray,
    stiefel_tol: float = 1e-12,
) -> LatentGeometryReport:
    """
    Mide exceso radial respecto a la esfera unidad S^{D-1} y colapso espectral
    de rango efectivo (Roy-Vetterli) sobre X in R^{D x k}.
    """
    if not math.isfinite(stiefel_tol) or stiefel_tol < 0.0:
        raise ValueError(f"stiefel_tol inválido: {stiefel_tol}")

    x = _validate_2d_fp64(X, "X", require_tall=True)
    d, k = x.shape

    col_norms = [
        math.sqrt(math.fsum(float(v) * float(v) for v in x[:, j]))
        for j in range(k)
    ]
    radial_errs = [abs(n - 1.0) for n in col_norms]
    radial_excess_max = max(radial_errs)
    radial_excess_rms = math.sqrt(math.fsum(e * e for e in radial_errs) / k)

    singular_vals = np.linalg.svd(x, compute_uv=False)
    sv_pos = [float(s) for s in singular_vals if float(s) > 1e-15]
    sv_sum = math.fsum(sv_pos)
    if sv_sum <= 1e-15 or not sv_pos:
        effective_rank = 0.0
    else:
        entropy_terms = []
        for s_val in sv_pos:
            p = s_val / sv_sum
            entropy_terms.append(-p * math.log(p))
        effective_rank = math.exp(math.fsum(entropy_terms))

    collapse_ratio = effective_rank / float(k)
    s0 = float(singular_vals[0])
    s_last = float(singular_vals[-1])
    condition_number = (s0 / s_last) if s_last > 1e-15 else float("inf")

    gram = np.dot(x.T, x)
    stiefel_defect = float(np.max(np.abs(gram - np.eye(k, dtype=np.float64))))
    on_stiefel = bool(math.isfinite(stiefel_defect) and stiefel_defect <= stiefel_tol)
    collapsed = bool((k > 1 and collapse_ratio < 0.75) or s0 <= 1e-12)

    return LatentGeometryReport(
        d=d,
        k=k,
        radial_excess_max=radial_excess_max,
        radial_excess_rms=radial_excess_rms,
        effective_rank=effective_rank,
        collapse_ratio=collapse_ratio,
        condition_number=condition_number,
        stiefel_defect=stiefel_defect,
        on_stiefel=on_stiefel,
        collapsed=collapsed,
    )


class LinearEquilibriumProbe:
    """
    Sonda lineal de parada temprana con guarda geométrica Grassmann/Stiefel.
    Aborta en modo fail-closed ante exceso radial, colapso de rango o valores
    no finitos, y detiene el cómputo cuando la trayectoria se estabiliza.
    """

    def __init__(
        self,
        grassmann_tol: float = 1e-4,
        probe_tol: float = 1e-4,
        radial_tol: float = 1e-9,
        min_collapse_ratio: float = 0.75,
        patience: int = 2,
        probe_weights: Optional[np.ndarray] = None,
    ) -> None:
        if patience < 1:
            raise ValueError(f"patience debe ser >= 1, recibido {patience}")
        if grassmann_tol < 0.0 or probe_tol < 0.0 or radial_tol < 0.0:
            raise ValueError("Las tolerancias deben ser no negativas")
        if not (0.0 < min_collapse_ratio <= 1.0):
            raise ValueError(f"min_collapse_ratio debe estar en (0, 1], recibido {min_collapse_ratio}")

        self.grassmann_tol = float(grassmann_tol)
        self.probe_tol = float(probe_tol)
        self.radial_tol = float(radial_tol)
        self.min_collapse_ratio = float(min_collapse_ratio)
        self.patience = int(patience)
        self._probe_weights: Optional[np.ndarray] = (
            _validate_2d_fp64(probe_weights, "probe_weights", require_tall=True)
            if probe_weights is not None
            else None
        )

        self._step_index = 0
        self._settled_streak = 0
        self._prev_state: Optional[np.ndarray] = None
        self._prev_score: Optional[float] = None

    def reset(self) -> None:
        """Reinicia el estado interno acumulado de la trayectoria."""
        self._step_index = 0
        self._settled_streak = 0
        self._prev_state = None
        self._prev_score = None

    def _abort(self, step_idx: int, reason: str, report: Optional[LatentGeometryReport] = None) -> EquilibriumStopVerdict:
        return EquilibriumStopVerdict(
            step_index=step_idx,
            should_halt=True,
            healthy=False,
            reason=reason,
            grassmann_delta=float("inf"),
            probe_score=None,
            probe_delta=None,
            settled_streak=0,
            report=report,
        )

    def step(self, X: np.ndarray) -> EquilibriumStopVerdict:
        """Evalúa el paso latente actual y decide continuar, converger o abortar."""
        step_idx = self._step_index
        self._step_index += 1

        try:
            x = _validate_2d_fp64(X, "X", require_tall=True)
        except ValueError:
            self._settled_streak = 0
            return self._abort(step_idx, "ABORT_NON_FINITE_OR_INVALID")

        if self._prev_state is not None and x.shape != self._prev_state.shape:
            self._settled_streak = 0
            return self._abort(step_idx, "ABORT_SHAPE_MISMATCH")

        if self._probe_weights is not None and x.shape != self._probe_weights.shape:
            self._settled_streak = 0
            return self._abort(step_idx, "ABORT_PROBE_WEIGHT_SHAPE_MISMATCH")

        report = measure_radial_excess_and_collapse(x, stiefel_tol=max(self.radial_tol, 1e-8))
        if report.radial_excess_max > self.radial_tol:
            self._settled_streak = 0
            return self._abort(step_idx, "ABORT_RADIAL_EXCESS", report)

        if report.collapse_ratio < self.min_collapse_ratio or report.collapsed:
            self._settled_streak = 0
            return self._abort(step_idx, "ABORT_REPRESENTATION_COLLAPSE", report)

        if not report.on_stiefel:
            self._settled_streak = 0
            return self._abort(step_idx, "ABORT_OFF_STIEFEL", report)

        if self._prev_state is None:
            grassmann_delta = float("inf")
        else:
            try:
                grassmann_delta = PmtpOrthogonalProcrustes.compute_grassmannian_distance(
                    x, self._prev_state, stiefel_tol=max(self.radial_tol, 1e-8)
                )
            except ValueError:
                self._settled_streak = 0
                return self._abort(step_idx, "ABORT_OFF_STIEFEL", report)

        probe_score: Optional[float] = None
        probe_delta: Optional[float] = None
        if self._probe_weights is not None:
            k = x.shape[1]
            probe_score = math.fsum(float(v) for v in (x * self._probe_weights).ravel()) / float(max(1, k))
            probe_delta = abs(probe_score - self._prev_score) if self._prev_score is not None else float("inf")

        settled_now = grassmann_delta <= self.grassmann_tol and (
            self._probe_weights is None or (probe_delta is not None and probe_delta <= self.probe_tol)
        )
        self._settled_streak = (self._settled_streak + 1) if settled_now else 0
        self._prev_state = x.copy()
        self._prev_score = probe_score

        if self._settled_streak >= self.patience:
            return EquilibriumStopVerdict(
                step_index=step_idx,
                should_halt=True,
                healthy=True,
                reason="HALT_EQUILIBRIUM_CONVERGED",
                grassmann_delta=grassmann_delta,
                probe_score=probe_score,
                probe_delta=probe_delta,
                settled_streak=self._settled_streak,
                report=report,
            )

        return EquilibriumStopVerdict(
            step_index=step_idx,
            should_halt=False,
            healthy=True,
            reason="CONTINUE_LATENT_STEP",
            grassmann_delta=grassmann_delta,
            probe_score=probe_score,
            probe_delta=probe_delta,
            settled_streak=self._settled_streak,
            report=report,
        )


class MvmSoulPruner:
    """
    Herramientas de poda estructural para MVM: elimina capas redundantes por
    Block Influence y extrae el núcleo ("alma sola") ortonormalizado en St(r, D).
    """

    @staticmethod
    def compute_block_influence(
        H_in: np.ndarray,
        H_out: np.ndarray,
        prune_threshold: float = 0.05,
    ) -> LayerInfluenceVerdict:
        """
        Calcula BI = 1 - E[cos(h_in, h_out)] sobre activaciones 1D (D,) o 2D (N, D).
        """
        if not math.isfinite(prune_threshold) or prune_threshold < 0.0:
            raise ValueError(f"prune_threshold inválido: {prune_threshold}")

        def _prep_rows(arr: np.ndarray, name: str) -> np.ndarray:
            raw = np.asarray(arr)
            if raw.dtype == np.bool_ or raw.dtype.kind in ("O", "U", "S", "V", "c"):
                raise ValueError(f"{name} debe ser numérico real, recibido dtype={raw.dtype}")
            a = raw.astype(np.float64, copy=False)
            if a.ndim == 1:
                a = a[None, :]
            if a.ndim != 2 or a.size == 0 or not bool(np.all(np.isfinite(a))):
                raise ValueError(f"{name} debe ser tensor 1D/2D finito y no vacío")
            max_abs = float(np.max(np.abs(a)))
            if max_abs > _MAX_ABS_SAFE:
                raise ValueError(f"{name} excede cota segura ({max_abs:.3e})")
            return a

        a_in = _prep_rows(H_in, "H_in")
        a_out = _prep_rows(H_out, "H_out")
        if a_in.shape != a_out.shape:
            raise ValueError(f"Formas incompatibles: H_in={a_in.shape} vs H_out={a_out.shape}")

        n_rows, dim = a_in.shape
        cosines = []
        for i in range(n_rows):
            row_in = a_in[i]
            row_out = a_out[i]
            n_in = math.sqrt(math.fsum(float(v) * float(v) for v in row_in))
            n_out = math.sqrt(math.fsum(float(v) * float(v) for v in row_out))
            if n_in <= 1e-15 or n_out <= 1e-15:
                raise ValueError(f"Vector nulo detectado en fila {i} al calcular Block Influence")
            dot = math.fsum(float(u) * float(v) for u, v in zip(row_in, row_out))
            cos_val = max(-1.0, min(1.0, dot / (n_in * n_out)))
            cosines.append(cos_val)

        mean_cos = math.fsum(cosines) / float(n_rows)
        block_influence = 1.0 - mean_cos
        return LayerInfluenceVerdict(
            mean_cosine=mean_cos,
            block_influence=block_influence,
            prunable=bool(block_influence < prune_threshold),
            num_tokens=n_rows,
            dim=dim,
        )

    @staticmethod
    def extract_mvm_soul_stiefel(
        W: np.ndarray,
        energy_threshold: float = 0.99,
        max_rank: Optional[int] = None,
    ) -> MvmSoulReport:
        """
        Extrae el subespacio irreductible de rango r de W in R^{D x m} reteniendo
        al menos `energy_threshold` de energía espectral y proyectándolo sobre St(r, D).
        """
        if not math.isfinite(energy_threshold) or not (0.0 < energy_threshold <= 1.0):
            raise ValueError(f"energy_threshold debe estar en (0, 1], recibido {energy_threshold}")
        if max_rank is not None and max_rank < 1:
            raise ValueError(f"max_rank debe ser >= 1, recibido {max_rank}")

        w = _validate_2d_fp64(W, "W", require_tall=False)
        u, s, _ = np.linalg.svd(w, full_matrices=False)
        energies = [float(sv) * float(sv) for sv in s]
        total_energy = math.fsum(energies)
        if total_energy <= 1e-30 or not math.isfinite(total_energy):
            raise ValueError("Matriz sin energía espectral significativa (matriz nula)")

        cum = 0.0
        kept_rank = len(energies)
        retained_energy = 1.0
        for idx, e_val in enumerate(energies, start=1):
            cum = math.fsum([cum, e_val])
            frac = cum / total_energy
            if frac >= energy_threshold:
                kept_rank = idx
                retained_energy = min(1.0, frac)
                break

        if max_rank is not None and kept_rank > max_rank:
            kept_rank = min(max_rank, u.shape[1])
            retained_energy = min(1.0, math.fsum(energies[:kept_rank]) / total_energy)

        soul_basis = stiefel_polar_retraction_order4(u[:, :kept_rank])
        stiefel_defect = float(
            np.max(np.abs(np.dot(soul_basis.T, soul_basis) - np.eye(kept_rank, dtype=np.float64)))
        )
        compression_ratio = float(w.size) / float(soul_basis.size)

        return MvmSoulReport(
            original_shape=(w.shape[0], w.shape[1]),
            kept_rank=kept_rank,
            retained_energy=retained_energy,
            compression_ratio=compression_ratio,
            stiefel_defect=stiefel_defect,
            soul_basis=soul_basis,
        )
