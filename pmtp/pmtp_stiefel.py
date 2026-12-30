# ============================================================================
# PMTP STIEFEL UNIVERSAL ADAPTER & SEQUENCE-TO-CORE ABI (V1.0 SOTA)
# Proyecto: PMTP (Polydim Memory Tensor Protocol)
# Autor: Ariel García Traba (Independent Research / EinsofOS)
# Base Teórica: Teoremas T-MP16, T-MP18 (MP-49), T-MP21 (MP-59, MP-60)
# ============================================================================

import math
import warnings
from typing import Tuple, Optional, Any, Union
import numpy as np

try:
    import torch
    _HAS_TORCH = True
except ImportError:
    torch = None
    _HAS_TORCH = False

try:
    from .pmtp_procrustes import _neumaier_frobenius_norm, _chunked_fsum_sq
except ImportError:
    from pmtp_procrustes import _neumaier_frobenius_norm, _chunked_fsum_sq

class PmtpStiefelAdapter:
    """
    Adaptador Isométrico Universal sobre la Variedad de Stiefel St(D, r) con:
    1. Contrato PolarSafe V2 (T-MP18): QDWH (Nakatsukasa-Bai-Gygi), Newton-Schulz Ord. 5 y SVD fallback.
    2. Proyección Esférica Dirección-Amplitud (u, rho) (T-MP16).
    3. ABI Neuronal Sequence-to-Core (T-MP21): Extracción e inyección en token canónico L-1.
    4. Contrato de Inmutabilidad Anti-Aliasing (MP-59).
    """
    def __init__(
        self,
        dim_source: int,
        dim_latent: int,
        seed: int = 42,
        kappa_max: float = 1e4,
        kappa_fatal: float = 1e8,
        use_sym_res: bool = False,
    ):
        self.d_source = dim_source
        self.d_latent = min(dim_source, dim_latent)
        self.seed = seed
        self.kappa_max = kappa_max
        self.kappa_fatal = kappa_fatal
        self.use_sym_res = bool(use_sym_res)

        # Inicialización y certificación de W en St(d_source, d_latent)
        rng = np.random.default_rng(seed)
        raw = rng.standard_normal((self.d_source, self.d_latent), dtype=np.float64)
        if self.use_sym_res:
            self.W, self.frob_defect, _, self.status = self.polar_sym_res(raw)
            self.kappa = float('nan')
            self.r_rel = float('nan')
        else:
            self.W, self.kappa, self.r_rel, self.status = self.polar_safe_v2(
                raw, kappa_max=kappa_max, kappa_fatal=kappa_fatal
            )
            self.frob_defect = float(np.linalg.norm(np.eye(self.d_latent) - self.W.T @ self.W, ord='fro'))
        self.W_torch = torch.from_numpy(self.W).to(torch.float32) if _HAS_TORCH else None

    @classmethod
    def polar_sym_res(
        cls,
        X: np.ndarray,
        max_iters: int = 20,
        tol: float = 1e-14,
        basin_limit: float = 0.99,
    ) -> Tuple[np.ndarray, float, int, str]:
        """
        Opt-in SOTA Dec 2026 fast path: symmetrized residual-form polar retraction
        (E = sym(I - Y^T Y), Horner order-4 + QR/SVD divergence fallback).
        """
        try:
            from .sota_dec2026.polar_res_sym_fast import polar_retract_sym_res
        except ImportError:
            from sota_dec2026.polar_res_sym_fast import polar_retract_sym_res
        return polar_retract_sym_res(X, max_iters=max_iters, tol=tol, basin_limit=basin_limit)

    @classmethod
    def polar_safe_v2(
        cls,
        X: np.ndarray,
        max_iters: int = 20,
        tol: float = 1e-13,
        kappa_max: float = 1e3,
        kappa_fatal: float = 1e8
    ) -> Tuple[np.ndarray, float, float, str]:
        """
        Contrato PolarSafe V2 (T-MP18, MP-49): Retracción polar estable en St(D, r).

        Why:
            Escala globalmente por `max_abs` contra underflow/overflow IEEE-754, aplica Newton-Schulz
            orden 5 para matrices bien condicionadas (`kappa <= min(kappa_max, 10)`) y QDWH
            (Nakatsukasa-Bai-Gygi 2010) hasta `kappa_fatal`, con respaldo SVD polar explícito.
            Estabilidad *backward* probada bajo los supuestos de QDWH para `kappa(X)` acotado;
            no implica invariancia de error *forward* para `kappa(X) >= 1e12` ni preservación geodésica.
        Bound:
            Rechaza `NaN`/`Inf`/`D < r`/rango deficiente (`REJECTED_*`); admite con defecto
            `||Q^T Q - I_r||_max <= max(tol, 1e-13)` (tipicamente `<= 1e-15` en FP64 acotado).
        Silicon Witness:
            `hello_polydim.py`, `tests/test_kvmark_and_numeric_remediation.py`, `benchmarks/benchmark_ipc_neutral.py`.
        """
        X_arr = np.asarray(X, dtype=np.float64)
        if X_arr.ndim != 2 or X_arr.shape[0] == 0 or X_arr.shape[1] == 0:
            raise ValueError(f"Expected non-empty 2D matrix, got shape {X_arr.shape}")

        D, r = X_arr.shape

        # 0. Guardia estricta anti-NaN / anti-Inf antes de cualquier descomposición
        if not np.all(np.isfinite(X_arr)):
            return np.zeros((D, r), dtype=np.float64), float("inf"), 0.0, "REJECTED_NON_FINITE"

        if D < r:
            return np.zeros((D, r), dtype=np.float64), float("inf"), 0.0, "REJECTED_RANK_DEFICIENT"

        eye_r = np.eye(r, dtype=np.float64)

        # 0b. Pre-escalado seguro por max_abs contra underflow/overflow IEEE-754 (e.g. 1e-200)
        max_abs = float(np.max(np.abs(X_arr)))
        if max_abs <= 0.0 or not math.isfinite(max_abs):
            return np.zeros((D, r), dtype=np.float64), float("inf"), 0.0, "REJECTED_SINGULAR"
        X_scaled = (X_arr / max_abs).astype(np.float64)

        # 1. Cota espectral superior sin SVD: ||X_scaled||_2 <= min(||X_scaled||_F, sqrt(||X_scaled||_1 * ||X_scaled||_inf))
        fro_norm = float(np.linalg.norm(X_scaled, ord="fro"))
        if fro_norm <= 0.0 or not math.isfinite(fro_norm):
            return np.zeros((D, r), dtype=np.float64), float("inf"), 0.0, "REJECTED_SINGULAR"

        one_norm = float(np.linalg.norm(X_scaled, ord=1))
        inf_norm = float(np.linalg.norm(X_scaled, ord=np.inf))
        spec_upper = math.sqrt(one_norm * inf_norm) if (one_norm > 0.0 and inf_norm > 0.0 and math.isfinite(one_norm * inf_norm)) else fro_norm
        alpha_upper = min(fro_norm, spec_upper) * 1.000000000001
        if alpha_upper < float(np.finfo(np.float64).tiny) or not math.isfinite(alpha_upper):
            return np.zeros((D, r), dtype=np.float64), float("inf"), 0.0, "REJECTED_SINGULAR"

        Y = (X_scaled / alpha_upper).astype(np.float64)

        # 2. Estimación exacta de valores singulares vía factor triangular QR R_tri (O(r^3), sin SVD D x r)
        # IMPORTANTE: QDWH se ejecuta SIEMPRE como solver principal antes de caer a SVD completo.
        L0_est = 1.0 / max(10.0 * float(r), 1e3)
        kappa_est = 1.0 / L0_est
        try:
            _, R_tri = np.linalg.qr(Y, mode="reduced")
            s_r = np.linalg.svd(R_tri, compute_uv=False)
            sigma_max_y = float(s_r[0]) if s_r.size else 0.0
            sigma_min_y = float(s_r[-1]) if s_r.size else 0.0
            if sigma_max_y > 0.0 and sigma_min_y > 0.0 and math.isfinite(sigma_min_y):
                kappa_est = sigma_max_y / sigma_min_y
                # Margen conservador mínimo (0.95x) solo para el parámetro L0 de QDWH (L0 <= sigma_min(Y)),
                # reportando `kappa_est` real sin sobreestimación artificial 3.5x-5.0x.
                L0_est = max(1e-15, min(0.999, 0.95 * sigma_min_y))
            else:
                kappa_est = float("inf")
                L0_est = 1e-15
        except np.linalg.LinAlgError:
            L0_est = 1e-12
            kappa_est = 1e12

        # 3. SOLVER POLAR PRINCIPAL: QDWH (QR-based Dynamically Weighted Halley, Nakatsukasa-Bai-Gygi 2010)
        # Convergencia cúbica siempre ejecutada antes de caer a SVD. `kappa_max` fija umbral de alerta para auditoría.
        Q = Y.copy()
        L = max(L0_est, 1e-15)
        qdwh_tol = min(float(tol), 5.0 * float(np.finfo(np.float64).eps))
        qdwh_iters = max(min(max_iters, 10), 6)

        try:
            for _ in range(qdwh_iters):
                L2 = L * L
                dd = (4.0 * (1.0 - L2) / (L2 * L2)) ** (1.0 / 3.0)
                sqd = math.sqrt(1.0 + dd)
                a = sqd + 0.5 * math.sqrt(8.0 - 4.0 * dd + (8.0 * (2.0 - L2)) / (L2 * L2 * sqd))
                b = ((a - 1.0) ** 2) / 4.0
                c = a + b - 1.0
                L = min(1.0 - 1e-15, L * (a + b * L2) / (1.0 + c * L2))

                if c > 100.0:
                    B = np.vstack([math.sqrt(c) * Q, eye_r])
                    Q1, _ = np.linalg.qr(B, mode="reduced")
                    Q_next = (b / c) * Q + ((a - b / c) / math.sqrt(c)) * np.dot(Q1[:D, :], Q1[D:, :].T)
                else:
                    Z = eye_r + c * np.dot(Q.T, Q)
                    R = np.linalg.cholesky(Z).T
                    Y_solve = np.linalg.solve(R.T, Q.T)
                    W_solve = np.linalg.solve(R, Y_solve).T
                    Q_next = (b / c) * Q + (a - b / c) * W_solve

                diff = float(np.linalg.norm(Q_next - Q, ord="fro"))
                Q = Q_next
                defect = _neumaier_frobenius_norm(np.dot(Q.T, Q) - eye_r)
                if not np.isfinite(defect):
                    break
                if (diff <= qdwh_tol or L > 1.0 - 1e-14) and defect <= max(tol, 1e-13):
                    if kappa_est <= float(kappa_fatal):
                        if kappa_est > float(kappa_max):
                            warnings.warn(
                                f"QDWH converged with elevated kappa_est={kappa_est:.3e} > kappa_max={kappa_max:.3e}",
                                RuntimeWarning,
                                stacklevel=2,
                            )
                        return Q, kappa_est, L0_est, "ACCEPTED_QDWH_POLAR"
                    break

            if np.all(np.isfinite(Q)):
                defect = _neumaier_frobenius_norm(np.dot(Q.T, Q) - eye_r)
                if defect <= max(tol, 1e-13) and kappa_est <= float(kappa_fatal):
                    return Q, kappa_est, L0_est, "ACCEPTED_QDWH_POLAR"
        except np.linalg.LinAlgError:
            pass

        # 4. Fallback SVD polar de seguridad (única descomposición SVD tras intentar QDWH o cuando supera kappa_fatal)
        U, s, Vt = np.linalg.svd(X_scaled, full_matrices=False)
        sigma_max, sigma_min = float(s[0]), float(s[-1])
        kappa_exact = (sigma_max / sigma_min) if sigma_min > 0.0 else float("inf")
        r_rel_exact = (sigma_min / sigma_max) if sigma_max > 0.0 else 0.0
        Q = np.dot(U, Vt).astype(np.float64)
        if sigma_min <= 0.0 or not math.isfinite(kappa_exact) or kappa_exact >= 1e14:
            return Q, kappa_exact, r_rel_exact, "REJECTED_RANK_DEFICIENT_SVD"
        if kappa_exact > float(kappa_fatal) or r_rel_exact < (1.0 / float(kappa_fatal)):
            return Q, kappa_exact, r_rel_exact, "REJECTED_ILL_CONDITIONED"
        return Q, kappa_exact, r_rel_exact, "ACCEPTED_SVD_POLAR_FALLBACK"

    def project_to_spherical(self, h: np.ndarray) -> Tuple[np.ndarray, float]:
        """
        Proyección Dirección-Amplitud `(u, rho)` sobre S^(r-1) con regularización suave C^inf (T-MP16).

        Why:
            Pre-escala `z_raw = h @ W` por `max_abs` con suma compensada `math.fsum` y `math.hypot`,
            evitando overflow intermedio en `np.linalg.norm(z_raw)` y rechazando salidas no finitas.
        Bound:
            Rechaza `h`, `z_raw` o `rho` no finitos (`ValueError`, fail-closed); para `rho >= 1e-4`
            mantiene `| ||u||_2 - 1.0 | <= 1e-15` con regularización suave `C^inf` cerca de `eps_smooth = 1e-12`.
        Silicon Witness:
            `tests/test_redteam_council_20261216.py` y `tests/test_redteam_hardening_20261217.py`.
        """
        h_arr = np.asarray(h, dtype=np.float64)
        if h_arr.size == 0 or not bool(np.all(np.isfinite(h_arr))):
            raise ValueError("Non-finite or empty activation rejected in project_to_spherical (fail-closed)")
        h_max = float(np.max(np.abs(h_arr)))
        if h_max == 0.0:
            return np.zeros((self.W.shape[1],) if h_arr.ndim == 1 else (*h_arr.shape[:-1], self.W.shape[1]), dtype=np.float64), 0.0
        # Pre-escala h antes del dot para eliminar overflow/underflow intermedio y RuntimeWarning
        h_scaled = h_arr / h_max
        with np.errstate(over="ignore", invalid="ignore"):
            z_scaled = np.dot(h_scaled, self.W)
        if not bool(np.all(np.isfinite(z_scaled))):
            raise ValueError("Non-finite projection output rejected in project_to_spherical (fail-closed)")
        max_abs = float(np.max(np.abs(z_scaled)))
        eps_smooth = 1e-12
        if max_abs == 0.0:
            return np.zeros_like(z_scaled, dtype=np.float64), 0.0
        scaled = z_scaled / max_abs
        norm_scaled = math.sqrt(max(0.0, _chunked_fsum_sq(scaled)))
        with np.errstate(over="ignore", invalid="ignore"):
            rho = (h_max * max_abs) * norm_scaled
        if not math.isfinite(rho):
            raise ValueError("Projection amplitude overflow rejected in project_to_spherical (fail-closed)")
        rho_smooth = math.hypot(rho, eps_smooth)
        u = (scaled / norm_scaled) * (rho / rho_smooth)
        return u, rho

    def inject_stiefel_residual(
        self,
        h: np.ndarray,
        u_prime: np.ndarray,
        rho_prime: float,
        u_orig: np.ndarray,
        rho_orig: float,
        beta: float = 1.0,
        enabled: bool = True
    ) -> np.ndarray:
        """
        Puente Stiefel Residual con bypass exacto de identidad (T-MP16, T-MP21).
        Para beta = 0.0 o intervención nula, copia defensiva bit a bit idéntica.
        """
        if not enabled:
            return h.copy()
        if not math.isfinite(float(beta)):
            raise ValueError(f"beta no finito en Puente Stiefel Residual: {beta!r}")
        if abs(beta) == 0.0:
            return h.copy()

        z_orig = rho_orig * u_orig
        z_prime = rho_prime * u_prime
        delta_z = z_prime - z_orig

        if np.all(delta_z == 0.0):
            return h.copy()

        if not np.all(np.isfinite(delta_z)):
            raise FloatingPointError("Delta z no finito en Puente Stiefel Residual")

        delta_h = beta * np.dot(delta_z, self.W.T)
        return h + delta_h

    # ------------------------------------------------------------------------
    # ABI NEURONAL SEQUENCE-TO-CORE (T-MP21, MP-60) — DUAL-MODE (TORCH + NUMPY)
    # ------------------------------------------------------------------------
    def extract_sequence_latent(
        self,
        H: Any,
        token_pos: int = -1
    ) -> Tuple[np.ndarray, float]:
        """
        Extrae coordenadas esféricas (u, rho) a partir del tensor de activación
        tridimensional H in R^(B x L x D) del LLM, por defecto en el último token L-1.
        Soporta transparentemente torch.Tensor y np.ndarray.
        """
        if hasattr(H, "dim"):
            if H.dim() != 3:
                raise ValueError(f"H debe ser de rango 3 (B, L, D), recibido: {H.shape}")
            h_vec = H[0, token_pos, :].detach().to(torch.float64).cpu().numpy()
        else:
            if getattr(H, "ndim", 0) != 3:
                raise ValueError(f"H debe ser de rango 3 (B, L, D), recibido: {getattr(H, 'shape', None)}")
            h_vec = np.asarray(H[0, token_pos, :], dtype=np.float64)
        return self.project_to_spherical(h_vec)

    def inject_sequence_residual(
        self,
        H: Any,
        u_prime: np.ndarray,
        rho_prime: float,
        u_orig: np.ndarray,
        rho_orig: float,
        beta: float = 1.0,
        token_pos: int = -1,
        enabled: bool = True
    ) -> Any:
        """
        Inyecta la modulación latente residual exclusivamente en token_pos (L-1).
        Preserva intactos todos los tokens previos [0 ... L-2] y clona defensivamente
        para erradicar el aliasing destructivo in-place (MP-59, MP-60).
        Soporta transparentemente torch.Tensor y np.ndarray.
        """
        if not enabled or abs(beta) == 0.0:
            return H.clone() if hasattr(H, "clone") else H.copy()

        if (
            not math.isfinite(float(rho_orig))
            or not math.isfinite(float(rho_prime))
            or not math.isfinite(float(beta))
            or not bool(np.all(np.isfinite(u_orig)))
            or not bool(np.all(np.isfinite(u_prime)))
        ):
            raise FloatingPointError("Entrada no finita en inject_sequence_residual")

        z_orig = rho_orig * u_orig
        z_prime = rho_prime * u_prime
        delta_z = z_prime - z_orig

        if not bool(np.all(np.isfinite(delta_z))):
            raise FloatingPointError("Delta z no finito en inject_sequence_residual")

        if hasattr(H, "is_floating_point"):
            if not H.is_floating_point():
                raise TypeError(f"Se requiere tensor H de punto flotante real en inject_sequence_residual (recibido {H.dtype})")
        else:
            if not np.issubdtype(np.asarray(H).dtype, np.floating):
                raise TypeError(f"Se requiere arreglo H de punto flotante real en inject_sequence_residual (recibido {H.dtype})")

        if np.all(delta_z == 0.0):
            return H.clone() if hasattr(H, "clone") else H.copy()

        with np.errstate(over="ignore", invalid="ignore"):
            delta_h_np = beta * np.dot(delta_z, self.W.T)
        if not bool(np.all(np.isfinite(delta_h_np))):
            raise FloatingPointError("Delta h no finito en inject_sequence_residual")
        if hasattr(H, "clone"):
            fmax = float(torch.finfo(H.dtype).max)
            if float(np.max(np.abs(delta_h_np))) > fmax:
                raise FloatingPointError(f"Delta h excede finfo.max ({fmax:.3e}) de dtype {H.dtype}")
            H_out = H.clone()
            delta_h_tensor = torch.from_numpy(delta_h_np).to(dtype=H.dtype, device=H.device)
            if not bool(torch.all(torch.isfinite(delta_h_tensor))):
                raise FloatingPointError("Delta h no finito tras conversión a dtype de H")
            H_out[0, token_pos, :] = H_out[0, token_pos, :] + delta_h_tensor
            if not bool(torch.all(torch.isfinite(H_out[0, token_pos, :]))):
                raise FloatingPointError("H_out no finito tras inyección residual")
            return H_out
        else:
            fmax = float(np.finfo(H.dtype).max)
            if float(np.max(np.abs(delta_h_np))) > fmax:
                raise FloatingPointError(f"Delta h excede finfo.max ({fmax:.3e}) de dtype {H.dtype}")
            H_out = H.copy()
            with np.errstate(over="ignore", invalid="ignore"):
                delta_h_cast = delta_h_np.astype(H.dtype)
            if not bool(np.all(np.isfinite(delta_h_cast))):
                raise FloatingPointError("Delta h no finito tras conversión a dtype de H")
            with np.errstate(over="ignore", invalid="ignore"):
                H_out[0, token_pos, :] = H_out[0, token_pos, :] + delta_h_cast
            if not bool(np.all(np.isfinite(H_out[0, token_pos, :]))):
                raise FloatingPointError("H_out no finito tras inyección residual")
            return H_out

    def compute_orthogonality_defect(self) -> float:
        """Calcula ||W^T W - I||_F (Frobenius compensada con math.fsum) en precisión float64."""
        with np.errstate(over="ignore", invalid="ignore"):
            gram = np.dot(self.W.T, self.W)
        if not bool(np.all(np.isfinite(gram))):
            raise FloatingPointError("Gram matrix no finita en compute_orthogonality_defect")
        eye = np.eye(self.d_latent, dtype=np.float64)
        defect = _neumaier_frobenius_norm(gram - eye)
        if not math.isfinite(defect):
            raise FloatingPointError("Defecto de ortogonalidad no finito en compute_orthogonality_defect")
        return defect

    @classmethod
    def symplectic_polar_retract(cls, X: np.ndarray) -> dict:
        """
        Retracción Polar sobre el subespacio compacto unitario-simpléctico U(n, k) ~= St(2k, 2n) ∩ Sp(2k, 2n)
        con Inversa de Forma Cerrada W^+ = -J_{2k} W^T J_{2n} (ALADIN SOTA C16.1).
        Rechaza entradas J-antilineales o singulares donde U0+iV0 = 0.
        Garantiza simultáneamente (norma de Frobenius compensada):
          1) ||W^T W - I_{2k}||_F <= 1e-14 (Isometría Stiefel)
          2) ||W^T J_{2n} W - J_{2k}||_F <= 1e-14 (Invariancia Simpléctica de Hamiltoniano)
          3) ||W^+ W - I_{2k}||_F <= 1e-14 (Inversa cerrada O(1) sin inversión matricial)
        """
        X_arr = np.asarray(X, dtype=np.float64)
        if X_arr.ndim != 2 or (X_arr.shape[0] % 2 != 0) or (X_arr.shape[1] % 2 != 0):
            raise ValueError("SpSt(2k, 2n) exige dimensiones pares (2n, 2k).")
        two_n, two_k = X_arr.shape
        if two_k > two_n or two_k < 2:
            raise ValueError(f"Dimensiones inválidas SpSt({two_k}, {two_n}).")
        if not np.all(np.isfinite(X_arr)):
            raise ValueError("Matriz contiene NaN o Inf.")

        n = two_n // 2
        k = two_k // 2
        # Proyección al subespacio complejo-unitario isomorfo U(n, k) ~= O(2n, 2k) ∩ Sp(2n, 2k)
        U0 = 0.5 * (X_arr[:n, :k] + X_arr[n:, k:])
        V0 = 0.5 * (X_arr[n:, :k] - X_arr[:n, k:])
        Z = U0 + 1j * V0
        max_abs = float(np.max(np.abs(Z)))
        if max_abs <= 0.0 or not math.isfinite(max_abs):
            raise ValueError(
                "Proyección simpléctica singular: componente U(n,k) nula (U0=V0=0; entrada J-antilineal o nula)."
            )
        Z = Z / max_abs

        Q, R = np.linalg.qr(Z, mode="reduced")
        diag_r = np.diag(R)
        if float(np.min(np.abs(diag_r))) <= 1e-12 * float(np.max(np.abs(diag_r))):
            raise ValueError("Rango simpléctico deficiente.")
        phases = np.where(np.abs(diag_r) > 0, diag_r / np.abs(diag_r), 1.0 + 0j)
        Z = Q * np.conj(phases)

        I_k = np.eye(k, dtype=np.complex128)
        for _ in range(3):
            G = Z.conj().T @ Z
            E = 0.5 * (G + G.conj().T) - I_k
            if float(np.max(np.abs(E))) <= 2.5e-16:
                break
            E2 = E @ E
            Z = Z @ (I_k - 0.5 * E + 0.375 * E2 - 0.3125 * (E2 @ E) + 0.2734375 * (E2 @ E2))

        U = np.real(Z)
        V = np.imag(Z)
        W = np.block([[U, -V], [V, U]]).astype(np.float64)

        # Inversa simpléctica de forma cerrada: W^+ = -J_{2k} W^T J_{2n} (cero inversión O(k^3))
        # Multiplicación por J_{2m} = [[0, I_m], [-I_m, 0]] implementada por permutación de bloques O(n*k)
        Wt = W.T
        Wt_J2n = np.hstack([-Wt[:, n:], Wt[:, :n]])
        W_pinv = -np.vstack([Wt_J2n[k:, :], -Wt_J2n[:k, :]])

        I_2k = np.eye(two_k, dtype=np.float64)
        J_2k = np.block([[np.zeros((k, k)), np.eye(k)], [-np.eye(k), np.zeros((k, k))]])
        J_2n_W = np.vstack([W[n:, :], -W[:n, :]])

        stiefel_defect = _neumaier_frobenius_norm((W.T @ W) - I_2k)
        symplectic_defect = _neumaier_frobenius_norm((W.T @ J_2n_W) - J_2k)
        inverse_defect = _neumaier_frobenius_norm((W_pinv @ W) - I_2k)

        return {
            "W": W,
            "W_pinv": W_pinv,
            "stiefel_defect": stiefel_defect,
            "symplectic_defect": symplectic_defect,
            "closed_form_inverse_defect": inverse_defect,
            "status": "CERTIFIED_SYMPLECTIC_STIEFEL" if max(stiefel_defect, symplectic_defect, inverse_defect) <= 1e-14 else "PRECISION_WARN"
        }

    @classmethod
    def lyapunov_energy_halting(cls, X: np.ndarray, max_turing_t: int = 25, tol: float = 1e-15) -> dict:
        """
        Parada Temprana Dinámica por Energía Riemanniana de Lyapunov en St(k, D) (ALADIN SOTA C16.2).
        Detiene el bucle turing=T cuando E_t = ||W_t^T W_t - I_k||_inf <= tol o por estancamiento de mantisa FP64.
        """
        X_arr = np.asarray(X, dtype=np.float64)
        D, k = X_arr.shape
        max_abs = float(np.max(np.abs(X_arr)))
        if max_abs <= 0.0 or not np.all(np.isfinite(X_arr)):
            raise ValueError("Matriz inválida para evolución de Lyapunov.")
        Q, R = np.linalg.qr(X_arr / max_abs, mode="reduced")
        W = Q * np.where(np.diag(R) >= 0.0, 1.0, -1.0)
        I_k = np.eye(k, dtype=np.float64)

        energy_trace = []
        halted_step = max_turing_t
        prev_e = float("inf")
        for step in range(1, max(1, max_turing_t) + 1):
            G = W.T @ W
            E = 0.5 * (G + G.T) - I_k
            err_inf = float(np.max(np.abs(E)))
            energy_trace.append(err_inf)
            if err_inf <= tol or abs(prev_e - err_inf) <= 1e-16 * max(prev_e, 1e-16):
                halted_step = step
                break
            prev_e = err_inf
            E2 = E @ E
            W = W @ (I_k - 0.5 * E + 0.375 * E2 - 0.3125 * (E2 @ E) + 0.2734375 * (E2 @ E2))

        saved_pct = round(max(0.0, (1.0 - (halted_step / max(1, max_turing_t))) * 100.0), 2)
        return {
            "W": W,
            "halted_step": halted_step,
            "max_turing_t": max_turing_t,
            "final_energy": energy_trace[-1],
            "energy_trace": energy_trace,
            "cycles_saved_pct": saved_pct
        }

    @classmethod
    def kvmark_fragile_signature(
        cls,
        W: np.ndarray,
        channel_tag: str = "SHM_DIRECT",
        slab_nonce: bytes = b"",
        auth_key: Optional[bytes] = None,
    ) -> str:
        """
        Integridad binaria bit-exacta KVMARK v2 (BLAKE2s con dominio, shape y etiqueta de canal).
        Nota de honestidad (C-02 / P0-2): un hash sin estado sobre float64 NO puede distinguir
        un round-trip JSON sin pérdida (`json.dumps -> json.loads`, biyectivo en IEEE-754) de
        una copia binaria directa; la detección de canal 1D requiere `channel_tag` + `slab_nonce`
        autenticado con `auth_key` desde PmtpShmBus. Detecta truncamiento con pérdida (`%.6f`,
        `float32`), cambios de shape (`(D,k)` vs `(D*k,)`), `-0.0` vs `+0.0` y mutaciones de bits.
        """
        import hashlib
        import struct
        W_arr = np.ascontiguousarray(W, dtype=np.float64)
        key = auth_key if auth_key is not None else b""
        if len(key) > 32:
            key = hashlib.blake2s(key, digest_size=32).digest()
        h = hashlib.blake2s(digest_size=32, key=key, person=b"KVMARKv2")
        tag_bytes = channel_tag.encode("utf-8")
        h.update(struct.pack("<II", len(tag_bytes), len(slab_nonce)))
        h.update(tag_bytes)
        h.update(slab_nonce)
        h.update(struct.pack("<I", W_arr.ndim))
        for dim in W_arr.shape:
            h.update(struct.pack("<Q", dim))
        h.update(W_arr.tobytes())
        return h.hexdigest()

    @classmethod
    def verify_kvmark_fragile(
        cls,
        W: np.ndarray,
        expected_sig: str,
        channel_tag: str = "SHM_DIRECT",
        slab_nonce: bytes = b"",
        auth_key: Optional[bytes] = None,
    ) -> tuple[bool, str]:
        import hmac
        actual = cls.kvmark_fragile_signature(
            W, channel_tag=channel_tag, slab_nonce=slab_nonce, auth_key=auth_key
        )
        if hmac.compare_digest(actual, expected_sig):
            return True, "VERIFIED_BIT_EXACT_COPY"
        return False, "BIT_INTEGRITY_OR_CHANNEL_MISMATCH"


def unit_sphere_retract(
    vec: Any,
    allow_zero_fallback: bool = False,
    fallback_seed: int = 2027,
) -> Tuple[np.ndarray, float]:
    """Canonical FP64 unit-sphere retraction S^{D-1} without overflow/underflow or O(D) Python list spikes.

    Uses max_abs pre-scaling and block-compensated ``_chunked_fsum_sq`` so extreme scales
    (1e200, 1e-200, subnormals 1e-320) and large dimensions (D >= 1e7) avoid intermediate
    overflow/underflow and ``.tolist()`` memory spikes. Fails closed on empty, NaN/Inf,
    or zero inputs unless ``allow_zero_fallback=True``.
    """
    arr = np.asarray(vec, dtype=np.float64).ravel()
    if arr.size == 0:
        raise ValueError("El vector no puede estar vacío.")
    if not bool(np.all(np.isfinite(arr))):
        raise ValueError("El vector contiene NaN o Inf (rechazado por Gate Stiefel).")
    m = float(np.max(np.abs(arr)))
    if m == 0.0:
        if not allow_zero_fallback:
            raise ValueError("Vector nulo (max_abs == 0.0) rechazado por invariante S^{D-1}.")
        rng = np.random.default_rng(fallback_seed)
        arr = rng.standard_normal(arr.size)
        m = float(np.max(np.abs(arr)))
    scaled = arr / m
    if not bool(np.all(np.isfinite(scaled))):
        raise ValueError("Escalado max_abs produjo valores no finitos (subnormal/overflow).")
    sn = math.sqrt(max(0.0, _chunked_fsum_sq(scaled)))
    if not math.isfinite(sn) or sn <= 0.0:
        raise ValueError("Norma escalada inválida (rechazada por Gate Stiefel).")
    unit = (scaled / sn).astype(np.float64)
    if not bool(np.all(np.isfinite(unit))):
        raise ValueError("Vector unitario no finito (rechazado por Gate Stiefel).")
    unit_norm = math.sqrt(max(0.0, _chunked_fsum_sq(unit)))
    defect = abs(unit_norm - 1.0)
    return unit, float(defect)

