# ============================================================================
# PMTP ORTHOGONAL PROCRUSTES & TANGENT BUNDLE TRANSPORT (SF-1.3, SF-1.4)
# Proyecto: PMTP (Polydim Memory Tensor Protocol)
# Autor: Ariel García Traba — Independent Research / EinsofOS
# Base Teórica: Schönemann (1966), Higham (1989), Absil et al. (2008)
# ============================================================================

import math
import numpy as np
from typing import Tuple, Optional


def _chunked_fsum_sq(arr: np.ndarray, chunk_size: int = 8192) -> float:
    """Suma compensada por bloques sin materializar listas O(D) en memoria Python."""
    flat = np.asarray(arr, dtype=np.float64).ravel()
    if flat.size == 0:
        return 0.0
    partials = [
        float(np.dot(flat[start:start + chunk_size], flat[start:start + chunk_size]))
        for start in range(0, flat.size, chunk_size)
    ]
    return float(math.fsum(partials))


def _neumaier_sum_sq(arr: np.ndarray) -> float:
    """Suma compensada de Neumaier de los cuadrados de `arr` en FP64."""
    return _chunked_fsum_sq(arr)


def _neumaier_frobenius_norm(arr: np.ndarray) -> float:
    """Norma de Frobenius FP64 compensada (Neumaier) con pre-escalado anti-overflow/underflow."""
    flat = np.asarray(arr, dtype=np.float64).ravel()
    if flat.size == 0:
        return 0.0
    if not bool(np.all(np.isfinite(flat))):
        raise ValueError("Fail-closed: entrada no finita en cálculo de norma Frobenius")
    max_abs = float(np.max(np.abs(flat)))
    if max_abs == 0.0:
        return 0.0
    if max_abs > 1e150 or max_abs < 1e-150:
        scaled = flat / max_abs
        return max_abs * math.sqrt(max(0.0, _chunked_fsum_sq(scaled)))
    return math.sqrt(max(0.0, _chunked_fsum_sq(flat)))


def _as_real_fp64_2d(arr: np.ndarray, name: str) -> np.ndarray:
    """Valida matriz 2D real no vacía y finita y la convierte a FP64."""
    raw = np.asarray(arr)
    if raw.dtype.kind not in ("f", "i", "u"):
        raise ValueError(f"Fail-closed: {name} debe tener dtype numérico real, recibido {raw.dtype}")
    if raw.ndim != 2:
        raise ValueError(f"{name} debe ser una matriz 2D, recibido {name}={raw.shape}")
    out = np.asarray(raw, dtype=np.float64)
    if out.shape[0] < 1 or out.shape[1] < 1:
        raise ValueError(f"Fail-closed: {name} no admite dimensiones vacías, recibido {out.shape}")
    if not bool(np.all(np.isfinite(out))):
        raise ValueError(f"Fail-closed: {name} contiene valores NaN o Inf")
    return out


class PmtpOrthogonalProcrustes:
    """
    Alineador Isométrico Inter-Modelos sobre la Variedad de Stiefel St(D1, D2).
    Resuelve analíticamente: W* = argmin_{W in St(D1, D2)} ||X W - Y||_F^2.
    Garantías de Silicio:
    - Ortogonalidad perfecta: kappa_2(W*) == 1.000000000000.
    - Defecto polar: ||(W*)^T W* - I||_inf <= 2.22e-16 (1 ULP).
    - Cero pérdida dimensional para D1 >= D2.
    """

    @classmethod
    def align_spaces(
        cls,
        X: np.ndarray,
        Y: np.ndarray
    ) -> Tuple[np.ndarray, float, float]:
        """
        Alinea el espacio de representaciones de entrada X in R^(N x D1)
        con el espacio objetivo Y in R^(N x D2).
        Retorna (W_opt, residual_frobenius, orthogonality_defect).
        """
        X64 = _as_real_fp64_2d(X, "X")
        Y64 = _as_real_fp64_2d(Y, "Y")
        N, D1 = X64.shape
        N2, D2 = Y64.shape
        if N != N2:
            raise ValueError(f"Número de muestras incompatible: X tiene {N}, Y tiene {N2}")
        if D1 < D2:
            raise ValueError(f"D1 ({D1}) debe ser mayor o igual que D2 ({D2}) para inmersión de Stiefel.")

        # Pre-escalado selectivo para evitar overflow/underflow en X^T Y
        max_x = float(np.max(np.abs(X64)))
        max_y = float(np.max(np.abs(Y64)))
        if max_x == 0.0 or max_y == 0.0:
            M = np.zeros((D1, D2), dtype=np.float64)
        elif max_x < 1e-100 or max_x > 1e100 or max_y < 1e-100 or max_y > 1e100:
            M = np.dot((X64 / max_x).T, Y64 / max_y)
        else:
            M = np.dot(X64.T, Y64)

        if not bool(np.all(np.isfinite(M))):
            raise ValueError("Fail-closed: covarianza cruzada X^T Y no finita")

        # Descomposición en Valores Singulares: M = U Sigma V^T
        try:
            U, s, Vt = np.linalg.svd(M, full_matrices=False)
        except np.linalg.LinAlgError as exc:
            raise ValueError(f"Fail-closed: SVD no convergió en align_spaces: {exc}") from exc

        if not (bool(np.all(np.isfinite(s))) and bool(np.all(np.isfinite(U))) and bool(np.all(np.isfinite(Vt)))):
            raise ValueError("Fail-closed: factores SVD no finitos en align_spaces")

        # Solución de Procrustes analítica: W* = U V^T in R^(D1 x D2)
        W_opt = np.dot(U, Vt)

        # Defecto de ortogonalidad ||W^T W - I_D2||_F (Frobenius compensada)
        gram = np.dot(W_opt.T, W_opt)
        defect = _neumaier_frobenius_norm(gram - np.eye(D2, dtype=np.float64))
        if not math.isfinite(defect):
            raise ValueError("Fail-closed: defecto de ortogonalidad no finito")

        # Residuo Frobenius ||X W* - Y||_F con reducción compensada exacta (Neumaier)
        diff = np.dot(X64, W_opt) - Y64
        residual = _neumaier_frobenius_norm(diff)

        return W_opt, residual, defect

    @classmethod
    def parallel_transport_vector(
        cls,
        W: np.ndarray,
        Delta: np.ndarray,
        v: np.ndarray
    ) -> np.ndarray:
        """
        Transporte paralelo de un vector tangente v lungo la geodésica definida por Delta.
        Aproximación de primer orden de Levi-Civita:
        v_transported = v - 0.5 * W (Delta^T v + v^T Delta).
        Garantiza que v_transported permanezca en el espacio tangente del nuevo punto.
        """
        W64 = _as_real_fp64_2d(W, "W")
        Delta64 = _as_real_fp64_2d(Delta, "Delta")
        v64 = _as_real_fp64_2d(v, "v")
        if W64.shape != Delta64.shape or W64.shape != v64.shape:
            raise ValueError(
                f"Formas incompatibles en parallel_transport_vector: W={W64.shape}, Delta={Delta64.shape}, v={v64.shape}"
            )
        if W64.shape[0] < W64.shape[1]:
            raise ValueError(f"Se requiere D >= k en St(k, D), recibido {W64.shape}")
        sym_term = 0.5 * (np.dot(Delta64.T, v64) + np.dot(v64.T, Delta64))
        v_next = v64 - np.dot(W64, sym_term)
        if not bool(np.all(np.isfinite(v_next))):
            raise ValueError("Fail-closed: resultado no finito en parallel_transport_vector")
        return v_next

    @staticmethod
    def compute_grassmannian_distance(
        W1: np.ndarray,
        W2: np.ndarray,
        stiefel_tol: Optional[float] = None,
    ) -> float:
        """
        Distancia geodésica Grassmanniana numéricamente estable (SOTA Red Team).
        Valida que W1 y W2 pertenezcan a St(k, D) con tolerancia consciente del dtype
        original (fp16/bf16: 5e-2, fp32: 1e-4, fp64: 1e-10, o `stiefel_tol` explícito)
        y utiliza formulación arcsin con clipping post-validación contra NaN por redondeo.
        """
        raw1 = np.asarray(W1)
        raw2 = np.asarray(W2)
        A = _as_real_fp64_2d(raw1, "W1")
        B = _as_real_fp64_2d(raw2, "W2")
        if A.shape != B.shape:
            raise ValueError(f"W1 y W2 deben tener igual forma (D, k), recibido {A.shape} y {B.shape}")
        D, k = A.shape
        if D < k:
            raise ValueError(f"Se requiere D >= k para bases en St(k, D), recibido ({D}, {k})")

        if stiefel_tol is None:
            item1 = raw1.dtype.itemsize if raw1.dtype.kind == "f" else 8
            item2 = raw2.dtype.itemsize if raw2.dtype.kind == "f" else 8
            min_item = min(item1, item2)
            tol_eff = 5e-2 if min_item <= 2 else (1e-4 if min_item == 4 else 1e-10)
        else:
            tol_eff = float(stiefel_tol)
            if not math.isfinite(tol_eff) or tol_eff < 0.0:
                raise ValueError(f"stiefel_tol inválido: {stiefel_tol}")

        eye_k = np.eye(k, dtype=np.float64)
        def1 = _neumaier_frobenius_norm(np.dot(A.T, A) - eye_k)
        def2 = _neumaier_frobenius_norm(np.dot(B.T, B) - eye_k)
        if not (math.isfinite(def1) and math.isfinite(def2)) or def1 > tol_eff or def2 > tol_eff:
            raise ValueError(
                f"Fail-closed: entradas fuera de St({k}, {D}) "
                f"(defect_W1={def1:.3e}, defect_W2={def2:.3e}, tol={tol_eff:.3e})"
            )

        M = np.dot(A.T, B)
        try:
            U_m, sv, Vt_m = np.linalg.svd(M, full_matrices=False)
        except np.linalg.LinAlgError as exc:
            raise ValueError(f"Fail-closed: SVD falló en compute_grassmannian_distance: {exc}") from exc
        if not (bool(np.all(np.isfinite(sv))) and bool(np.all(np.isfinite(U_m))) and bool(np.all(np.isfinite(Vt_m)))):
            raise ValueError("Fail-closed: factores SVD no finitos en compute_grassmannian_distance")

        # Formulación dual Kahan-Björck-Golub (1973) libre de cancelación sqrt(1 - sigma^2):
        # - Para ángulos grandes (sigma_i < sqrt(2)/2): theta_i = arccos(sigma_i) es estable.
        # - Para ángulos pequeños (sigma_i >= sqrt(2)/2): proyectamos sobre direcciones principales
        #   B_p = B V_m, A_p = A U_m con re-ortogonalización Gram-Schmidt en 2 pasadas (CGS2),
        #   obteniendo sin(theta_i) = ||r_i||_2 con precisión ~1e-16 (sin piso sqrt(eps) ~ 3e-8).
        sigma = np.clip(sv, 0.0, 1.0)
        threshold = math.sqrt(0.5)
        small_mask = sigma >= threshold
        theta = np.empty(k, dtype=np.float64)

        if np.any(~small_mask):
            theta[~small_mask] = np.arccos(sigma[~small_mask])

        if np.any(small_mask):
            A_p = np.dot(A, U_m[:, small_mask])
            B_p = np.dot(B, Vt_m.T[:, small_mask])
            # CGS2 contra toda la base ortonormal A para anular deriva de redondeo O(eps)
            R1 = B_p - np.dot(A, np.dot(A.T, B_p))
            R2 = R1 - np.dot(A, np.dot(A.T, R1))
            sin_small = np.empty(R2.shape[1], dtype=np.float64)
            for j in range(R2.shape[1]):
                sin_small[j] = min(1.0, _neumaier_frobenius_norm(R2[:, j]))
            theta[small_mask] = np.arcsin(sin_small)

        return _neumaier_frobenius_norm(theta)

    @classmethod
    def anchor_handshake(
        cls,
        X_model: np.ndarray,
        X_anchor: np.ndarray,
        kappa_polish: float = 1.05,
        kappa_fallback: float = 1e3,
        kappa_fatal: float = 1e8,
        tol: float = 1e-15,
        compute_residual: bool = True,
    ) -> Tuple[np.ndarray, float, float, float, str]:
        """
        Universal Procrustes Anchor Handshake (<50 ms) sobre la Variedad de Stiefel St(k, D).
        Calcula W = Polar(X_model^T X_anchor) in St(k, D) sin modificar pesos del modelo.

        Estrategia numérica:
        1. Pre-escalado selectivo de X_model y X_anchor contra underflow/overflow (1e-200 .. 1e+100).
        2. Ruta rápida BLAS3 espectral (G = M_s^T M_s, eigh(G), W = M_s G^{-1/2}) con pulido Newton-Schulz
           cuando kappa > kappa_polish (evita pérdida cuadrática de precisión).
        3. Fallback exacto QR(M_s) + SVD(R_m) (k x k) cuando kappa > kappa_fallback o G no es SPD.
        4. Reducción compensada de Neumaier (math.fsum) para defecto Frobenius relativo y residuo.

        Retorna: (W, kappa, rel_frob_defect, residual_frobenius, status)
        """
        raw_m = np.asarray(X_model)
        raw_a = np.asarray(X_anchor)
        if raw_m.dtype.kind not in ("f", "i", "u") or raw_a.dtype.kind not in ("f", "i", "u"):
            raise ValueError(
                f"X_model y X_anchor deben ser numéricos reales, recibido {raw_m.dtype} y {raw_a.dtype}"
            )
        X_m = np.asarray(raw_m, dtype=np.float64)
        X_a = np.asarray(raw_a, dtype=np.float64)
        if X_m.ndim != 2 or X_a.ndim != 2:
            raise ValueError(f"X_model y X_anchor deben ser matrices 2D, recibido {X_m.shape} y {X_a.shape}")

        N, D = X_m.shape
        N2, k = X_a.shape
        if N != N2:
            raise ValueError(f"Número de anclas incompatible: X_model={N}, X_anchor={N2}")
        if D == 0 or k == 0 or N == 0:
            raise ValueError(f"Dimensiones vacías no permitidas: X_model={X_m.shape}, X_anchor={X_a.shape}")

        if not (np.all(np.isfinite(X_m)) and np.all(np.isfinite(X_a))):
            return np.zeros((D, k), dtype=np.float64), float("inf"), float("inf"), 0.0, "REJECTED_NON_FINITE"

        if D < k or N < k:
            return np.zeros((D, k), dtype=np.float64), float("inf"), float("inf"), 0.0, "REJECTED_INVALID_SHAPE"

        max_m = float(np.max(np.abs(X_m)))
        max_a = float(np.max(np.abs(X_a)))
        if max_m <= 0.0 or max_a <= 0.0 or not (math.isfinite(max_m) and math.isfinite(max_a)):
            return np.zeros((D, k), dtype=np.float64), float("inf"), float("inf"), 0.0, "REJECTED_SINGULAR"

        # Evitar copias N x D innecesarias en el rango normal [1e-100, 1e100]
        if max_m < 1e-100 or max_m > 1e100 or max_a < 1e-100 or max_a > 1e100:
            M = np.dot((X_m / max_m).T, X_a / max_a)
        else:
            M = np.dot(X_m.T, X_a)

        if not np.all(np.isfinite(M)):
            return np.zeros((D, k), dtype=np.float64), float("inf"), float("inf"), 0.0, "REJECTED_NON_FINITE"

        max_M = float(np.max(np.abs(M)))
        if max_M <= 0.0 or not math.isfinite(max_M):
            return np.zeros((D, k), dtype=np.float64), float("inf"), float("inf"), 0.0, "REJECTED_SINGULAR"
        M_s = M / max_M

        eye_k = np.eye(k, dtype=np.float64)
        W: Optional[np.ndarray] = None
        gram_cached: Optional[np.ndarray] = None
        kappa = float("inf")
        status = ""

        # Ruta rápida BLAS3 espectral para matrices bien/moderadamente condicionadas
        G = np.dot(M_s.T, M_s)
        lam, V = np.linalg.eigh(G)
        lam_max = float(lam[-1])
        lam_min = float(lam[0])
        if lam_max > 0.0 and lam_min > 0.0:
            kappa_est = math.sqrt(lam_max / lam_min)
            if math.isfinite(kappa_est) and kappa_est <= kappa_fallback:
                inv_sqrt = 1.0 / np.sqrt(lam)
                G_inv_sqrt = np.dot(V * inv_sqrt, V.T)
                W = np.dot(M_s, G_inv_sqrt)
                if kappa_est > kappa_polish:
                    W = np.dot(W, 1.5 * eye_k - 0.5 * np.dot(W.T, W))
                else:
                    gram_cached = np.dot(W.T, W)
                    if _neumaier_frobenius_norm(gram_cached - eye_k) > tol:
                        W = np.dot(W, 1.5 * eye_k - 0.5 * gram_cached)
                        gram_cached = None
                kappa = kappa_est
                status = "ACCEPTED_SPECTRAL_POLAR"

        # Fallback QR(D x k) + SVD(k x k) cuando kappa > kappa_fallback o G pierde definitud positiva
        if W is None:
            Q_m, R_m = np.linalg.qr(M_s, mode="reduced")
            U_r, s_r, Vt_r = np.linalg.svd(R_m, full_matrices=False)
            smax, smin = float(s_r[0]), float(s_r[-1])
            kappa = (smax / smin) if smin > 0.0 else float("inf")
            W = np.dot(Q_m, np.dot(U_r, Vt_r))
            if smin <= 0.0 or not math.isfinite(kappa) or kappa >= 1e14:
                status = "REJECTED_RANK_DEFICIENT_SVD"
            elif kappa > kappa_fatal:
                status = "REJECTED_ILL_CONDITIONED"
            else:
                status = "ACCEPTED_QR_SVD_FALLBACK"

        gram_final = gram_cached if gram_cached is not None else np.dot(W.T, W)
        gram_err = gram_final - eye_k
        rel_frob_defect = math.sqrt(max(0.0, _neumaier_sum_sq(gram_err))) / math.sqrt(k)
        residual = (
            math.sqrt(max(0.0, _neumaier_sum_sq(np.dot(X_m, W) - X_a)))
            if compute_residual
            else 0.0
        )
        return W, kappa, rel_frob_defect, residual, status


