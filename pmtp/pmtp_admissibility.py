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
class InterModelCalibrationCertificate:
    """
    Certificado empírico-espectral SOTA para Gate 3 (Equivalencia Semántica Inter-Modelo).
    Separa explícitamente la ortonormalidad geométrica de W* (Gate 2, tautológica tras Procrustes)
    de la alineación real entre familias latentes evaluando:
      1. Espectro de la covarianza cruzada centrada C = X_train_c^T Y_train_c (condición, energía nuclear).
      2. Residuo relativo Out-of-Fold (held-out) eps_oof vs. piso nulo por permutación de filas eps_perm_min.
      3. Fuga de energía al núcleo ortogonal ker((W*)^T) cuando D_src > D_dst.
      4. Quiralidad det(W*) = +1 en SO(k) cuando se exige preservación de orientación.
    """
    certified: bool
    operator_w: np.ndarray
    train_mean_src: np.ndarray
    train_mean_dst: np.ndarray
    cross_cov_cond: float
    cross_cov_min_sv: float
    nuclear_alignment_ratio: float
    oof_relative_residual: float
    null_perm_min_residual: float
    oof_to_null_ratio: float
    heldout_kernel_leakage: float
    chirality_det: float
    stiefel_defect: float
    reason: str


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
    kernel_leakage: float = 0.0
    calibration_certified: Optional[bool] = None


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
        max_kernel_leakage: float = 0.15,
    ) -> None:
        self.stiefel_tol = stiefel_tol
        self.grassmann_tol = grassmann_tol
        self.basis_cosine_min = basis_cosine_min
        self.min_sv_gap = float(min_sv_gap)
        self.max_cond = float(max_cond)
        self.max_kernel_leakage = float(max_kernel_leakage)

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

    @classmethod
    def compute_subspace_kernel_leakage(
        cls,
        states: np.ndarray,
        projector_stiefel: np.ndarray,
        *,
        samples_as_rows: bool = False,
    ) -> float:
        """
        Mide la fracción de energía semántica aniquilada por el núcleo ortogonal ker(W^T)
        cuando W in St(k, D_src) proyecta desde D_src >= k hacia un subespacio de rango k:
          - `samples_as_rows=True`  (X in R^{N x D_src}): ||X - (X W) W^T||_F / ||X||_F
          - `samples_as_rows=False` (S in R^{D_src x m}): ||S - W (W^T S)||_F / ||S||_F
        """
        S = cls._coerce_numeric_f64(states)
        W = cls._coerce_numeric_f64(projector_stiefel)
        if S.ndim == 1:
            S = S[None, :] if samples_as_rows else S[:, None]
        if S.ndim != 2 or W.ndim != 2 or S.size == 0 or W.size == 0:
            raise ValueError("Fail-closed: states y projector_stiefel deben ser matrices 2D no vacías")
        if not (bool(np.all(np.isfinite(S))) and bool(np.all(np.isfinite(W)))):
            raise ValueError("Fail-closed: valores no finitos en compute_subspace_kernel_leakage")
        d_src, k = W.shape
        if d_src < k:
            raise ValueError(f"Fail-closed: projector_stiefel requiere D_src >= k, recibido {W.shape}")
        eye_k = np.eye(k, dtype=np.float64)
        w_def = _neumaier_frobenius_norm(np.dot(W.T, W) - eye_k)
        if w_def > 1e-8:
            raise ValueError(f"Fail-closed: projector_stiefel fuera de St({k}, {d_src}) (defect={w_def:.3e})")

        total_norm = _neumaier_frobenius_norm(S)
        if total_norm <= 1e-30:
            raise ValueError("Fail-closed: tensor de energía nula rechazado en medición de fuga al núcleo")

        if samples_as_rows:
            if S.shape[1] != d_src:
                raise ValueError(f"Dimensión de filas incompatible: X={S.shape}, W={W.shape}")
            recon = np.dot(np.dot(S, W), W.T)
        else:
            if S.shape[0] != d_src:
                raise ValueError(f"Dimensión de columnas incompatible: S={S.shape}, W={W.shape}")
            recon = np.dot(W, np.dot(W.T, S))
        orth_res = _neumaier_frobenius_norm(S - recon)
        return float(orth_res / total_norm)

    def calibrate_inter_model_procrustes(
        self,
        X_src_anchors: np.ndarray,
        Y_dst_anchors: np.ndarray,
        *,
        oof_fraction: float = 0.25,
        max_oof_residual: float = 0.45,
        max_oof_to_null_ratio: float = 0.55,
        min_nuclear_alignment: float = 0.35,
        max_kernel_leakage: Optional[float] = None,
        proper_rotation_only: bool = False,
        num_null_permutations: int = 8,
        seed: int = 20261228,
    ) -> InterModelCalibrationCertificate:
        """
        Calibrador SOTA Gate 3 para equivalencia semántica inter-modelo sobre anclas pareadas.
        Audita C = X_train_c^T Y_train_c (nunca W* en vacío), exige margen muestral N_train >= k + 4,
        evalúa residuo held-out Out-of-Fold contra distribución nula permutada (anti-ruido / Marchenko-Pastur),
        acota fuga al núcleo cuando D_src > k y controla quiralidad SO(k) sin degeneración espectral.
        """
        try:
            X_raw = self._coerce_numeric_f64(X_src_anchors)
            Y_raw = self._coerce_numeric_f64(Y_dst_anchors)
        except (TypeError, ValueError) as exc:
            return InterModelCalibrationCertificate(
                False, np.zeros((1, 1)), np.zeros(1), np.zeros(1),
                float("inf"), 0.0, 0.0, float("inf"), 0.0, float("inf"), float("inf"), 0.0, float("inf"),
                f"REJECTED_CALIB_NON_NUMERIC({exc})",
            )

        if X_raw.ndim != 2 or Y_raw.ndim != 2 or X_raw.shape[0] != Y_raw.shape[0]:
            return InterModelCalibrationCertificate(
                False, np.zeros((1, 1)), np.zeros(1), np.zeros(1),
                float("inf"), 0.0, 0.0, float("inf"), 0.0, float("inf"), float("inf"), 0.0, float("inf"),
                "REJECTED_CALIB_SHAPE_MISMATCH",
            )
        if not (bool(np.all(np.isfinite(X_raw))) and bool(np.all(np.isfinite(Y_raw)))):
            return InterModelCalibrationCertificate(
                False, np.zeros((1, 1)), np.zeros(1), np.zeros(1),
                float("inf"), 0.0, 0.0, float("inf"), 0.0, float("inf"), float("inf"), 0.0, float("inf"),
                "REJECTED_CALIB_NON_FINITE",
            )

        n_total, d_src = X_raw.shape
        _, k = Y_raw.shape
        if d_src < k or k < 1:
            return InterModelCalibrationCertificate(
                False, np.zeros((1, 1)), np.zeros(1), np.zeros(1),
                float("inf"), 0.0, 0.0, float("inf"), 0.0, float("inf"), float("inf"), 0.0, float("inf"),
                f"REJECTED_CALIB_INVALID_DIMS(D_src={d_src},k={k})",
            )

        n_val = max(4, int(math.ceil(n_total * float(oof_fraction))))
        n_train = n_total - n_val
        if n_train < (k + 4) or n_val < max(4, (k + 1) // 2):
            return InterModelCalibrationCertificate(
                False, np.zeros((d_src, k)), np.zeros(d_src), np.zeros(k),
                float("inf"), 0.0, 0.0, float("inf"), 0.0, float("inf"), float("inf"), 0.0, float("inf"),
                f"REJECTED_CALIB_UNDERDETERMINED_ANCHORS(N={n_total},N_train={n_train},N_val={n_val},k={k})",
            )

        # Split determinista intercalado (sin fuga de medias entre train y held-out OOF)
        rng = np.random.default_rng(int(seed))
        perm_idx = np.arange(n_total)
        val_mask = np.zeros(n_total, dtype=bool)
        stride = max(2, n_total // n_val)
        chosen_val = perm_idx[::stride][:n_val]
        if chosen_val.size < n_val:
            extra = np.setdiff1d(perm_idx, chosen_val, assume_unique=True)[: (n_val - chosen_val.size)]
            chosen_val = np.concatenate([chosen_val, extra])
        val_mask[chosen_val] = True
        train_mask = ~val_mask

        mu_src = np.mean(X_raw[train_mask], axis=0)
        mu_dst = np.mean(Y_raw[train_mask], axis=0)
        X_tr = X_raw[train_mask] - mu_src
        Y_tr = Y_raw[train_mask] - mu_dst
        X_va = X_raw[val_mask] - mu_src
        Y_va = Y_raw[val_mask] - mu_dst

        norm_x_tr = _neumaier_frobenius_norm(X_tr)
        norm_y_tr = _neumaier_frobenius_norm(Y_tr)
        norm_y_va = _neumaier_frobenius_norm(Y_va)
        if norm_x_tr <= 1e-20 or norm_y_tr <= 1e-20 or norm_y_va <= 1e-20:
            return InterModelCalibrationCertificate(
                False, np.zeros((d_src, k)), mu_src, mu_dst,
                float("inf"), 0.0, 0.0, float("inf"), 0.0, float("inf"), float("inf"), 0.0, float("inf"),
                "REJECTED_CALIB_DEGENERATE_ZERO_VARIANCE",
            )

        # Normalización Frobenius pre-SVD para invariancia de escala
        X_tr_n = X_tr / norm_x_tr
        Y_tr_n = Y_tr / norm_y_tr
        C = np.dot(X_tr_n.T, Y_tr_n)
        try:
            U_c, sv_c, Vt_c = np.linalg.svd(C, full_matrices=False)
        except np.linalg.LinAlgError as exc:
            return InterModelCalibrationCertificate(
                False, np.zeros((d_src, k)), mu_src, mu_dst,
                float("inf"), 0.0, 0.0, float("inf"), 0.0, float("inf"), float("inf"), 0.0, float("inf"),
                f"REJECTED_CALIB_SVD_FAILURE({exc})",
            )

        s_max = float(sv_c[0])
        s_min = float(sv_c[-1])
        cov_cond = (s_max / s_min) if s_min > 1e-14 else float("inf")
        nuclear_ratio = float(math.fsum(sv_c.tolist()))

        W_star = np.dot(U_c, Vt_c)
        chirality = float(np.linalg.det(W_star)) if d_src == k else 1.0

        if proper_rotation_only and d_src == k and chirality < 0.0:
            if k >= 2 and (float(sv_c[-2]) - s_min) <= 1e-6 * max(s_max, 1e-30):
                return InterModelCalibrationCertificate(
                    False, W_star, mu_src, mu_dst,
                    cov_cond, s_min, nuclear_ratio, float("inf"), 0.0, float("inf"), float("inf"), chirality, 0.0,
                    "REJECTED_CALIB_SOK_DEGENERATE_REFLECTION",
                )
            U_fix = U_c.copy()
            U_fix[:, -1] *= -1.0
            W_star = np.dot(U_fix, Vt_c)
            chirality = float(np.linalg.det(W_star))

        st_defect = _neumaier_frobenius_norm(np.dot(W_star.T, W_star) - np.eye(k, dtype=np.float64))

        # Escalado isótropo óptimo sobre train para comparar geometría relativa en validación OOF
        scale_iso = (norm_y_tr / norm_x_tr) * nuclear_ratio
        pred_va = np.dot(X_va, W_star) * scale_iso
        oof_res = _neumaier_frobenius_norm(pred_va - Y_va) / norm_y_va

        # Distribución nula empírica por permutación de filas en validación held-out
        perm_residuals = []
        n_va_rows = X_va.shape[0]
        for _ in range(max(4, int(num_null_permutations))):
            p_idx = rng.permutation(n_va_rows)
            if np.array_equal(p_idx, np.arange(n_va_rows)) and n_va_rows > 1:
                p_idx = np.roll(p_idx, 1)
            null_pred = np.dot(X_va[p_idx], W_star) * scale_iso
            perm_residuals.append(_neumaier_frobenius_norm(null_pred - Y_va) / norm_y_va)
        null_min = float(min(perm_residuals))
        oof_null_ratio = oof_res / max(null_min, 1e-15)

        ker_leak = (
            self.compute_subspace_kernel_leakage(X_va, W_star, samples_as_rows=True)
            if d_src > k
            else 0.0
        )
        eff_ker_cap = self.max_kernel_leakage if max_kernel_leakage is None else float(max_kernel_leakage)

        reasons = []
        if st_defect > self.stiefel_tol:
            reasons.append(f"STIEFEL_DEFECT({st_defect:.2e})")
        if s_min <= 1e-12 or cov_cond > self.max_cond:
            reasons.append(f"CROSS_COV_SPECTRUM(cond={cov_cond:.2e},min_sv={s_min:.2e})")
        if nuclear_ratio < float(min_nuclear_alignment):
            reasons.append(f"LOW_NUCLEAR_ALIGNMENT({nuclear_ratio:.3f}<{min_nuclear_alignment:.3f})")
        if oof_res > float(max_oof_residual):
            reasons.append(f"HIGH_OOF_RESIDUAL({oof_res:.3f}>{max_oof_residual:.3f})")
        if oof_null_ratio > float(max_oof_to_null_ratio):
            reasons.append(f"FAILS_PERMUTATION_NULL(ratio={oof_null_ratio:.3f}>{max_oof_to_null_ratio:.3f})")
        if d_src > k and ker_leak > eff_ker_cap:
            reasons.append(f"EXCESS_KERNEL_LEAKAGE({ker_leak:.3f}>{eff_ker_cap:.3f})")
        if proper_rotation_only and d_src == k and chirality <= 0.0:
            reasons.append(f"IMPROPER_CHIRALITY(det={chirality:.3f})")

        if reasons:
            return InterModelCalibrationCertificate(
                False, W_star, mu_src, mu_dst,
                cov_cond, s_min, nuclear_ratio, oof_res, null_min, oof_null_ratio, ker_leak, chirality, st_defect,
                "REJECTED_GATE3_INTER_MODEL_CALIBRATION:" + ";".join(reasons),
            )
        return InterModelCalibrationCertificate(
            True, W_star, mu_src, mu_dst,
            cov_cond, s_min, nuclear_ratio, oof_res, null_min, oof_null_ratio, ker_leak, chirality, st_defect,
            "CERTIFIED_INTER_MODEL_PROCRUSTES_OOF",
        )

    def evaluate(
        self,
        X: np.ndarray,
        reference: Optional[np.ndarray] = None,
        mode: str = "basis_fixed",
        mth_compilable: bool = True,
        anchor_operator: Optional[np.ndarray] = None,
        *,
        calibration_cert: Optional[InterModelCalibrationCertificate] = None,
        require_calibration_cert: bool = False,
        source_pre_projection: Optional[np.ndarray] = None,
        max_kernel_leakage: Optional[float] = None,
        require_proper_rotation: bool = False,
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

        if require_calibration_cert and calibration_cert is None:
            return AdmissibilityVerdict(
                admitted=False,
                gate1_compilable=True,
                gate2_stiefel_valid=True,
                gate3_semantic_aligned=False,
                stiefel_defect=stiefel_defect,
                grassmann_distance=grass_dist,
                basis_cosine=basis_cos,
                mode=mode,
                reason="REJECTED_GATE3_MISSING_CALIBRATION_CERTIFICATE",
                calibration_certified=False,
            )

        cert_flag: Optional[bool] = None
        if calibration_cert is not None:
            cert_flag = bool(calibration_cert.certified)
            if not cert_flag:
                return AdmissibilityVerdict(
                    admitted=False,
                    gate1_compilable=True,
                    gate2_stiefel_valid=True,
                    gate3_semantic_aligned=False,
                    stiefel_defect=stiefel_defect,
                    grassmann_distance=grass_dist,
                    basis_cosine=basis_cos,
                    mode=mode,
                    reason=calibration_cert.reason,
                    kernel_leakage=float(calibration_cert.heldout_kernel_leakage),
                    calibration_certified=False,
                )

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
                    calibration_certified=cert_flag,
                )
            if require_proper_rotation:
                A_op = self._coerce_numeric_f64(anchor_operator)
                if A_op.ndim == 2 and A_op.shape[0] == A_op.shape[1]:
                    det_val = float(np.linalg.det(A_op))
                    if not math.isfinite(det_val) or det_val <= 0.0:
                        return AdmissibilityVerdict(
                            admitted=False,
                            gate1_compilable=True,
                            gate2_stiefel_valid=True,
                            gate3_semantic_aligned=False,
                            stiefel_defect=stiefel_defect,
                            grassmann_distance=grass_dist,
                            basis_cosine=basis_cos,
                            mode=mode,
                            reason=f"REJECTED_GATE3_IMPROPER_ROTATION_CHIRALITY(det={det_val:.4f})",
                            calibration_certified=cert_flag,
                        )

        ker_leak = 0.0
        if source_pre_projection is not None:
            proj_op = (
                calibration_cert.operator_w
                if calibration_cert is not None
                else anchor_operator
            )
            if proj_op is None:
                return AdmissibilityVerdict(
                    admitted=False,
                    gate1_compilable=True,
                    gate2_stiefel_valid=True,
                    gate3_semantic_aligned=False,
                    stiefel_defect=stiefel_defect,
                    grassmann_distance=grass_dist,
                    basis_cosine=basis_cos,
                    mode=mode,
                    reason="REJECTED_GATE3_MISSING_PROJECTOR_FOR_KERNEL_LEAKAGE",
                    calibration_certified=cert_flag,
                )
            try:
                ker_leak = self.compute_subspace_kernel_leakage(
                    source_pre_projection, proj_op, samples_as_rows=False
                )
            except (TypeError, ValueError) as exc:
                return AdmissibilityVerdict(
                    admitted=False,
                    gate1_compilable=True,
                    gate2_stiefel_valid=True,
                    gate3_semantic_aligned=False,
                    stiefel_defect=stiefel_defect,
                    grassmann_distance=grass_dist,
                    basis_cosine=basis_cos,
                    mode=mode,
                    reason=f"REJECTED_GATE3_INVALID_PRE_PROJECTION({exc})",
                    calibration_certified=cert_flag,
                )
            eff_ker_cap = self.max_kernel_leakage if max_kernel_leakage is None else float(max_kernel_leakage)
            if ker_leak > eff_ker_cap:
                return AdmissibilityVerdict(
                    admitted=False,
                    gate1_compilable=True,
                    gate2_stiefel_valid=True,
                    gate3_semantic_aligned=False,
                    stiefel_defect=stiefel_defect,
                    grassmann_distance=grass_dist,
                    basis_cosine=basis_cos,
                    mode=mode,
                    reason=f"REJECTED_GATE3_KERNEL_ENERGY_LEAKAGE({ker_leak:.4f}>{eff_ker_cap:.4f})",
                    kernel_leakage=ker_leak,
                    calibration_certified=cert_flag,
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
            if aligned and require_proper_rotation and X_arr.shape[0] == X_arr.shape[1]:
                rel_q = np.dot(ref_arr.T, X_arr)
                if float(np.linalg.det(rel_q)) <= 0.0:
                    aligned = False
                    reason = "REJECTED_GATE3_IMPROPER_BASIS_REFLECTION"
                else:
                    reason = "ADMITTED_BASIS_FIXED"
            else:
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
            kernel_leakage=ker_leak,
            calibration_certified=cert_flag,
        )
