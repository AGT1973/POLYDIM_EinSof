# ============================================================================
# PMTP 3-LEVEL ADMISSIBILITY GATE & GRASSMANNIAN GAUGE-FIXING (Gr(k,D))
# Proyecto: PMTP (Polydim Memory Tensor Protocol)
# Autor: Ariel García Traba — Independent Research / EinsofOS
# ============================================================================
"""
Formaliza la Compuerta de Admisibilidad en 3 Niveles para comunicación
inter-agente sobre St(k, D) y su cociente de Grassmann Gr(k, D) = St(k, D)/O(k):

  Gate 1 (Compilabilidad): Descriptor/payload finito, dimensiones válidas y
          compatible con Mathesis (.mth) / PMTP.
  Gate 2 (Validez Geométrica): Pertenencia a St(k, D), ||X^T X - I_k||_F <= tol.
  Gate 3 (Preservación Semántica / Gauge-Fixing):
          - Modo 'grassmann_quotient': Invariancia bajo acción derecha O(k)
            verificando distancia geodésica en Gr(k, D) (P = U U^T).
          - Modo 'basis_fixed': Requiere alineamiento de base / ancla Procrustes
            (rechaza rotaciones en St(1,2) o permutaciones U -> UQ no alineadas).
"""

from dataclasses import dataclass
import math
from typing import Dict, Optional, Tuple
import numpy as np

from .pmtp_procrustes import PmtpOrthogonalProcrustes, _neumaier_frobenius_norm


@dataclass(frozen=True)
class AdmissibilityVerdict:
    admitted: bool
    gate1_compilable: bool
    gate2_stiefel_valid: bool
    gate3_semantic_aligned: bool
    stiefel_defect: float
    grassmann_distance: float
    basis_cosine: float
    mode: str
    reason: str


class PmtpAdmissibilityGate:
    """
    Compuerta de Admisibilidad en 3 Niveles para relevos MVM / PMTP.

    Why:
        Separa la validez sintáctica/finita (Gate 1) y la ortonormalidad en St(k, D) (Gate 2)
        del alineamiento semántico bajo ambigüedad de gauge O(k) (Gate 3: `basis_fixed` vs
        `grassmann_quotient`), impidiendo que rotaciones arbitrarias o anclas mal condicionadas
        pasen silenciosamente como equivalentes semánticos.
    Bound:
        `stiefel_tol = 1e-12`, `grassmann_tol = 1e-6`, `basis_cosine_min = 0.99`, `max_cond = 1e6`;
        rechaza `NaN`/`Inf`/rango deficiente en modo fail-closed.
    Silicon Witness:
        `tests/test_admissibility_gate.py` (Win64 & ALADIN Linux).
    """

    def __init__(
        self,
        stiefel_tol: float = 1e-12,
        grassmann_tol: float = 1e-6,
        basis_cosine_min: float = 0.99,
        min_sv_gap: float = 1e-4,
        max_cond: float = 1e6,
    ) -> None:
        self.stiefel_tol = stiefel_tol
        self.grassmann_tol = grassmann_tol
        self.basis_cosine_min = basis_cosine_min
        self.min_sv_gap = float(min_sv_gap)
        self.max_cond = float(max_cond)

    @staticmethod
    def _coerce_numeric_f64(value: np.ndarray, *, copy: bool = False) -> np.ndarray:
        """Reject bool, object, complex, string, and structured dtypes BEFORE float64 coercion."""
        raw = np.asarray(value)
        if raw.dtype.kind == "b" or raw.dtype.hasobject or raw.dtype.names is not None or raw.dtype.kind not in ("f", "i", "u"):
            raise TypeError(f"Fail-closed: non-numeric/bool/object dtype rejected ({raw.dtype!r})")
        arr = np.asarray(raw, dtype=np.float64)
        return arr.copy() if copy else arr

    def validate_anchor_spectrum(
        self,
        anchor_matrix: np.ndarray,
        require_distinct_sv: bool = False,
    ) -> Tuple[bool, Dict[str, float], str]:
        """
        Fail-closed spectral conditioning check for Procrustes anchors/operators.
        Full-rank conditioning (`min_sv > 1e-12` and `cond <= max_cond`) guarantees
        polar-factor uniqueness (even for repeated singular values such as `A = I`).
        Set `require_distinct_sv=True` only when strict singular-value separation is needed.
        """
        try:
            A = self._coerce_numeric_f64(anchor_matrix)
        except (TypeError, ValueError):
            return False, {"cond": float("inf"), "min_sv": 0.0, "min_sv_gap": 0.0}, "REJECTED_GATE3_DEGENERATE_SPECTRUM(NON_NUMERIC)"
        if A.ndim != 2 or A.size == 0 or not bool(np.all(np.isfinite(A))):
            return False, {"cond": float("inf"), "min_sv": 0.0, "min_sv_gap": 0.0}, "REJECTED_GATE3_DEGENERATE_SPECTRUM(NON_FINITE)"
        s = np.linalg.svd(A, compute_uv=False)
        min_sv = float(s[-1])
        max_sv = float(s[0])
        if min_sv <= 1e-12 or not math.isfinite(min_sv):
            return False, {"cond": float("inf"), "min_sv": min_sv, "min_sv_gap": 0.0}, "REJECTED_GATE3_DEGENERATE_SPECTRUM(RANK_DEFICIENT)"
        cond = max_sv / min_sv
        min_gap = float(np.min(np.abs(np.diff(s)))) if s.size >= 2 else float("inf")
        metrics = {"cond": cond, "min_sv": min_sv, "min_sv_gap": min_gap}
        if cond > self.max_cond:
            return False, metrics, f"REJECTED_GATE3_DEGENERATE_SPECTRUM(cond={cond:.2e}>{self.max_cond:.2e})"
        if require_distinct_sv and s.size >= 2 and min_gap < self.min_sv_gap:
            return False, metrics, f"REJECTED_GATE3_DEGENERATE_SPECTRUM(sv_gap={min_gap:.2e}<{self.min_sv_gap:.2e})"
        return True, metrics, "ANCHOR_SPECTRUM_OK"

    @staticmethod
    def canonical_gauge_fix(U: np.ndarray) -> np.ndarray:
        """
        Fijación canónica determinista de gauge sobre St(D, k).

        Why:
            Fija signo positivo en la primera componente dominante (`argmax |U[:, j]|`) de cada
            columna, eliminando la ambigüedad antipodal (+u vs -u) en representaciones unitarias.
        Bound:
            Rechaza tensores vacíos, >2D o no finitos (`ValueError`); preserva `U^T U` intacto
            ya que `D = diag(+/-1)` conmuta con la métrica euclídea (`D^T D = I`).
        Silicon Witness:
            `tests/test_admissibility_gate.py`.
        """
        try:
            U_arr = PmtpAdmissibilityGate._coerce_numeric_f64(U, copy=True)
        except TypeError as exc:
            raise ValueError(str(exc)) from exc
        if U_arr.ndim == 1:
            U_arr = U_arr[:, None]
        if U_arr.ndim != 2 or U_arr.size == 0 or not bool(np.all(np.isfinite(U_arr))):
            raise ValueError("canonical_gauge_fix requires finite 1D/2D non-empty array")
        for j in range(U_arr.shape[1]):
            idx = int(np.argmax(np.abs(U_arr[:, j])))
            if U_arr[idx, j] < 0.0:
                U_arr[:, j] *= -1.0
        return U_arr

    def evaluate(
        self,
        X: np.ndarray,
        reference: Optional[np.ndarray] = None,
        mode: str = "basis_fixed",
        mth_compilable: bool = True,
        anchor_operator: Optional[np.ndarray] = None,
    ) -> AdmissibilityVerdict:
        """
        Evalúa las 3 compuertas de admisibilidad sobre X in R^{D x k}.
        mode:
          - 'basis_fixed': exige alineamiento coordenado respecto a `reference`.
          - 'grassmann_quotient': exige equivalencia de subespacio en Gr(k, D) = St(k, D)/O(k).
        """
        if mode not in ("basis_fixed", "grassmann_quotient"):
            raise ValueError(f"Modo desconocido: {mode}")

        # Gate 1: Compilabilidad / integridad numérica (rechazo estricto de bool/no-numérico antes del cast)
        try:
            X_arr = self._coerce_numeric_f64(X)
        except (TypeError, ValueError):
            return AdmissibilityVerdict(
                admitted=False,
                gate1_compilable=False,
                gate2_stiefel_valid=False,
                gate3_semantic_aligned=False,
                stiefel_defect=float("inf"),
                grassmann_distance=float("inf"),
                basis_cosine=0.0,
                mode=mode,
                reason="REJECTED_GATE1_NON_NUMERIC_DTYPE",
            )
        if X_arr.ndim == 1:
            X_arr = X_arr[:, None]
        if (
            not mth_compilable
            or X_arr.ndim != 2
            or X_arr.size == 0
            or not np.all(np.isfinite(X_arr))
            or X_arr.shape[0] < X_arr.shape[1]
        ):
            return AdmissibilityVerdict(
                admitted=False,
                gate1_compilable=False,
                gate2_stiefel_valid=False,
                gate3_semantic_aligned=False,
                stiefel_defect=float("inf"),
                grassmann_distance=float("inf"),
                basis_cosine=0.0,
                mode=mode,
                reason="REJECTED_GATE1_COMPILABILITY_OR_SHAPE",
            )

        # Gate 2: Validez geométrica en St(k, D) (fail-closed ante overflow/NaN en Gram)
        k = X_arr.shape[1]
        max_abs = float(np.max(np.abs(X_arr)))
        if not math.isfinite(max_abs) or max_abs > 1e150:
            return AdmissibilityVerdict(
                admitted=False,
                gate1_compilable=True,
                gate2_stiefel_valid=False,
                gate3_semantic_aligned=False,
                stiefel_defect=float("inf"),
                grassmann_distance=float("inf"),
                basis_cosine=0.0,
                mode=mode,
                reason="REJECTED_GATE2_OVERFLOW_OR_NAN",
            )
        if k <= 16:
            gram = np.empty((k, k), dtype=np.float64)
            gram_ok = True
            for gi in range(k):
                col_i = X_arr[:, gi]
                for gj in range(gi, k):
                    prod = col_i * X_arr[:, gj]
                    if not bool(np.all(np.isfinite(prod))):
                        gram_ok = False
                        break
                    val = math.fsum(prod.tolist())
                    gram[gi, gj] = val
                    gram[gj, gi] = val
                if not gram_ok:
                    break
            if not gram_ok:
                gram = np.full((k, k), np.nan, dtype=np.float64)
        else:
            gram = np.dot(X_arr.T, X_arr)
        if not bool(np.all(np.isfinite(gram))):
            return AdmissibilityVerdict(
                admitted=False,
                gate1_compilable=True,
                gate2_stiefel_valid=False,
                gate3_semantic_aligned=False,
                stiefel_defect=float("inf"),
                grassmann_distance=float("inf"),
                basis_cosine=0.0,
                mode=mode,
                reason="REJECTED_GATE2_OVERFLOW_OR_NAN",
            )
        stiefel_defect = _neumaier_frobenius_norm(gram - np.eye(k, dtype=np.float64))
        if not math.isfinite(stiefel_defect) or not (stiefel_defect <= self.stiefel_tol):
            return AdmissibilityVerdict(
                admitted=False,
                gate1_compilable=True,
                gate2_stiefel_valid=False,
                gate3_semantic_aligned=False,
                stiefel_defect=stiefel_defect if math.isfinite(stiefel_defect) else float("inf"),
                grassmann_distance=float("inf"),
                basis_cosine=0.0,
                mode=mode,
                reason=f"REJECTED_GATE2_STIEFEL_DEFECT({stiefel_defect:.3e})",
            )

        # Gate 3: Preservación semántica / resolución de gauge O(k)
        if reference is None:
            return AdmissibilityVerdict(
                admitted=False,
                gate1_compilable=True,
                gate2_stiefel_valid=True,
                gate3_semantic_aligned=False,
                stiefel_defect=stiefel_defect,
                grassmann_distance=float("inf"),
                basis_cosine=0.0,
                mode=mode,
                reason="REJECTED_GATE3_MISSING_RECEIVER_ANCHOR",
            )

        try:
            ref_arr = self._coerce_numeric_f64(reference)
        except (TypeError, ValueError):
            return AdmissibilityVerdict(
                admitted=False,
                gate1_compilable=True,
                gate2_stiefel_valid=True,
                gate3_semantic_aligned=False,
                stiefel_defect=stiefel_defect,
                grassmann_distance=float("inf"),
                basis_cosine=0.0,
                mode=mode,
                reason="REJECTED_GATE3_NON_NUMERIC_REFERENCE",
            )
        if ref_arr.ndim == 1:
            ref_arr = ref_arr[:, None]
        if ref_arr.shape != X_arr.shape:
            return AdmissibilityVerdict(
                admitted=False,
                gate1_compilable=True,
                gate2_stiefel_valid=True,
                gate3_semantic_aligned=False,
                stiefel_defect=stiefel_defect,
                grassmann_distance=float("inf"),
                basis_cosine=0.0,
                mode=mode,
                reason="REJECTED_GATE3_DIMENSION_MISMATCH",
            )

        if not bool(np.all(np.isfinite(ref_arr))):
            return AdmissibilityVerdict(
                admitted=False,
                gate1_compilable=True,
                gate2_stiefel_valid=True,
                gate3_semantic_aligned=False,
                stiefel_defect=stiefel_defect,
                grassmann_distance=float("inf"),
                basis_cosine=0.0,
                mode=mode,
                reason="REJECTED_GATE3_NON_FINITE_REFERENCE",
            )
        try:
            grass_dist = PmtpOrthogonalProcrustes.compute_grassmannian_distance(
                X_arr, ref_arr, stiefel_tol=max(float(self.stiefel_tol), 1e-10)
            )
        except ValueError:
            return AdmissibilityVerdict(
                admitted=False,
                gate1_compilable=True,
                gate2_stiefel_valid=True,
                gate3_semantic_aligned=False,
                stiefel_defect=stiefel_defect,
                grassmann_distance=float("inf"),
                basis_cosine=0.0,
                mode=mode,
                reason="REJECTED_GATE3_INVALID_REFERENCE_ANCHOR",
            )
        if k <= 0:
            return AdmissibilityVerdict(
                admitted=False,
                gate1_compilable=True,
                gate2_stiefel_valid=True,
                gate3_semantic_aligned=False,
                stiefel_defect=stiefel_defect,
                grassmann_distance=grass_dist,
                basis_cosine=0.0,
                mode=mode,
                reason="REJECTED_GATE3_EMPTY_COLUMNS",
            )

        D = X_arr.shape[0]
        col_cosines = np.zeros(k, dtype=np.float64)
        diff_frob_sq = 0.0
        chunk_size = 65536
        for start in range(0, D, chunk_size):
            x_blk = X_arr[start:start + chunk_size, :]
            r_blk = ref_arr[start:start + chunk_size, :]
            col_cosines += np.einsum("ij,ij->j", x_blk, r_blk)
            d_blk = x_blk - r_blk
            diff_frob_sq += float(np.einsum("ij,ij->", d_blk, d_blk))

        if not bool(np.all(np.isfinite(col_cosines))) or not math.isfinite(diff_frob_sq):
            return AdmissibilityVerdict(
                admitted=False,
                gate1_compilable=True,
                gate2_stiefel_valid=True,
                gate3_semantic_aligned=False,
                stiefel_defect=stiefel_defect,
                grassmann_distance=grass_dist,
                basis_cosine=0.0,
                mode=mode,
                reason="REJECTED_GATE3_NON_FINITE_COSINES",
            )

        basis_cos_mean = float(np.sum(col_cosines) / k)
        min_col_cos = float(np.min(col_cosines))
        basis_cos = min(basis_cos_mean, min_col_cos)
        diff_frob = math.sqrt(max(0.0, diff_frob_sq))
        # Preserve strict global Frobenius cap <= 1.0 so k=201 Householder reflections
        # (||H - I||_F = 2.0, col_cos = 1 - 2/k = 0.9900) remain fail-closed in basis_fixed mode.
        max_frob_err = min(1.0, math.sqrt(2.0 * max(0.0, 1.0 - float(self.basis_cosine_min))))

        if anchor_operator is not None:
            spec_ok, _, spec_reason = self.validate_anchor_spectrum(anchor_operator, require_distinct_sv=False)
            if not spec_ok:
                return AdmissibilityVerdict(
                    admitted=False,
                    gate1_compilable=True,
                    gate2_stiefel_valid=True,
                    gate3_semantic_aligned=False,
                    stiefel_defect=stiefel_defect,
                    grassmann_distance=grass_dist,
                    basis_cosine=basis_cos,
                    mode=mode,
                    reason=spec_reason,
                )

        if mode == "grassmann_quotient":
            aligned = grass_dist <= self.grassmann_tol
            reason = "ADMITTED_GRASSMANN_QUOTIENT" if aligned else f"REJECTED_GATE3_SUBSPACE_DRIFT({grass_dist:.3e})"
        else:
            aligned = (
                (grass_dist <= self.grassmann_tol)
                and (basis_cos_mean >= self.basis_cosine_min)
                and (min_col_cos >= self.basis_cosine_min)
                and (diff_frob <= max_frob_err)
            )
            reason = (
                "ADMITTED_BASIS_FIXED"
                if aligned
                else (
                    f"REJECTED_GATE3_GAUGE_OR_ROTATION("
                    f"mean_cos={basis_cos_mean:.4f},min_col_cos={min_col_cos:.4f},"
                    f"frob={diff_frob:.4f}/{max_frob_err:.4f})"
                )
            )

        return AdmissibilityVerdict(
            admitted=aligned,
            gate1_compilable=True,
            gate2_stiefel_valid=True,
            gate3_semantic_aligned=aligned,
            stiefel_defect=stiefel_defect,
            grassmann_distance=grass_dist,
            basis_cosine=basis_cos,
            mode=mode,
            reason=reason,
        )
