# ============================================================================
# PMTP RIEMANNIAN STIEFEL ENGINE: CAYLEY-WOODBURY O(D*r^2) & EDELMAN GEODESIC
# Proyecto: PMTP (Polydim Memory Tensor Protocol)
# Autor: Ariel García Traba (Independent Research / EinsofOS)
# Base Teórica: Edelman, Arias & Smith (1998), Absil et al. (2008), T-MP08 SOTA
# ============================================================================

import math
import time
import numpy as np
import scipy.linalg
from typing import Any, Dict, Tuple

class PmtpRiemannianStiefel:
    """
    Motor Geométrico de Retracción Riemanniana de Stiefel St(D, r) con:
    1. Retracción Cayley-Woodbury O(D*r^2): inversión exacta en subespacio 2r x 2r.
    2. Proyector Tangente canónico Pi_TW(G) = G - W * sym(W^T G).
    3. Geodésica analítica de Edelman sobre Stiefel.
    4. Garantía de ortogonalidad post-retracción: ||R^T R - I_r||_inf <= defect_tol (1e-13)
       con fallback automático a `qr_retraction` cuando el redondeo O(u*(1 + alpha*cond(K))) lo supera.
    """

    @staticmethod
    def project_tangent(
        W: np.ndarray,
        G: np.ndarray,
        verify_stiefel: bool = True,
        stiefel_tol: float = 1e-5,
    ) -> np.ndarray:
        """
        Proyecta un gradiente o perturbación G in R^(D x r) sobre el espacio tangente
        T_W St(D, r) = { Delta in R^(D x r) : W^T Delta + Delta^T W = 0 }.
        Formula: Delta = G - W * sym(W^T G) con sym(A) = 0.5 * (A + A^T).
        """
        W_arr = np.asarray(W, dtype=np.float64)
        G_arr = np.asarray(G, dtype=np.float64)
        if W_arr.ndim != 2 or W_arr.shape[0] == 0 or W_arr.shape[1] == 0:
            raise ValueError(f"project_tangent requires non-empty 2D W, got shape={W_arr.shape}")
        if W_arr.shape != G_arr.shape:
            raise ValueError(f"project_tangent dimension mismatch: W={W_arr.shape}, G={G_arr.shape}")
        if not np.all(np.isfinite(W_arr)) or not np.all(np.isfinite(G_arr)):
            raise ValueError("Non-finite input (NaN/Inf) in project_tangent")
        if verify_stiefel:
            r = W_arr.shape[1]
            if W_arr.shape[0] < r:
                raise ValueError(f"project_tangent requires D >= r for St(D, r), got {W_arr.shape}")
            gram_err = float(np.linalg.norm(W_arr.T @ W_arr - np.eye(r, dtype=np.float64), ord="fro"))
            if not math.isfinite(gram_err) or gram_err > stiefel_tol:
                raise ValueError(f"project_tangent base W not on Stiefel manifold: ||W^T W - I||_F={gram_err:.3e} > {stiefel_tol:.3e}")
        WtG = np.dot(W_arr.T, G_arr)
        sym_WtG = 0.5 * (WtG + WtG.T)
        return G_arr - np.dot(W_arr, sym_WtG)

    @classmethod
    def cayley_woodbury_retraction(
        cls,
        W: np.ndarray,
        Delta: np.ndarray,
        alpha: float = 1.0,
        cond_max: float = 1e6,
        defect_tol: float = 1e-13,
    ) -> np.ndarray:
        """
        Retracción racional de Cayley optimizada con Sherman-Morrison-Woodbury:
        R_W(Delta) = (I_D - 0.5 * alpha * Omega)^(-1) * (I_D + 0.5 * alpha * Omega) * W
        con Omega = Delta W^T - W Delta^T = U J U^T.
        Garantías SOTA:
        1. Validación estricta NaN/Inf en W, Delta y alpha.
        2. Proyección defensiva tangencial Pi_TW(Delta) para preservar antisimetría.
        3. Guarda espectral cond(K) <= cond_max + verificación post-retracción
           ||R^T R - I_r||_inf <= defect_tol con fallback automático único a `qr_retraction`.
        Complejidad computacional: O(D * r^2) en lugar de O(D^3).
        """
        if W.shape != Delta.shape:
            raise ValueError(f"cayley_woodbury dimension mismatch: W={W.shape}, Delta={Delta.shape}")
        if not np.isfinite(alpha) or not np.all(np.isfinite(W)) or not np.all(np.isfinite(Delta)):
            raise ValueError("Non-finite input (NaN/Inf) in cayley_woodbury_retraction")
        D, r = W.shape

        # 1. Proyección defensiva sobre el espacio tangente T_W St(D, r) (SOTA Red Team)
        Delta_tangent = cls.project_tangent(W, Delta)
        step_Delta = alpha * Delta_tangent

        # 2. Corrección mitad-vertical de Wen & Yin (2013):
        #    Delta_hat = (I_D - 0.5 * W W^T) step_Delta
        #    Omega = Delta_hat W^T - W Delta_hat^T = U J U^T con U = [W, Delta_hat]
        #    Garantiza Omega W = step_Delta => d/dalpha R_W(0) = Delta_tangent exacto,
        #    y V = (I_D + 0.5 * Omega) W = W + 0.5 * step_Delta consistente con U.
        Wt_step = np.dot(W.T, step_Delta)
        Delta_hat = step_Delta - 0.5 * np.dot(W, Wt_step)
        U = np.hstack([W, Delta_hat])
        V = W + 0.5 * step_Delta
        if not (np.all(np.isfinite(U)) and np.all(np.isfinite(V))):
            return cls.qr_retraction(W, Delta_tangent, alpha=alpha)

        # Matriz simpléctica canónica J in R^(2r x 2r): J_inv = -J
        eye_r = np.eye(r, dtype=np.float64)
        zero_r = np.zeros((r, r), dtype=np.float64)
        J_inv = np.block([
            [zero_r,  eye_r],
            [-eye_r, zero_r]
        ])

        # Núcleo de Woodbury K in R^(2r x 2r): K = J_inv - 0.5 * (U^T U)
        UtU = np.dot(U.T, U)
        K = J_inv - 0.5 * UtU
        if not np.all(np.isfinite(K)):
            return cls.qr_retraction(W, Delta_tangent, alpha=alpha)

        # Guarda de condicionamiento espectral anti-singularidad (SOTA)
        try:
            cond_K = float(np.linalg.cond(K))
            if cond_K > cond_max or not np.isfinite(cond_K):
                return cls.qr_retraction(W, Delta_tangent, alpha=alpha)
            UtV = np.dot(U.T, V)
            K_inv_UtV = np.linalg.solve(K, UtV)
        except np.linalg.LinAlgError:
            return cls.qr_retraction(W, Delta_tangent, alpha=alpha)

        # R_W = V + 0.5 * U * K_inv_UtV in R^(D x r)
        R = V + 0.5 * np.dot(U, K_inv_UtV)
        if not np.all(np.isfinite(R)):
            return cls.qr_retraction(W, Delta_tangent, alpha=alpha)
        defect = float(np.max(np.abs(np.dot(R.T, R) - eye_r)))
        if not np.isfinite(defect) or defect > defect_tol:
            return cls.qr_retraction(W, Delta_tangent, alpha=alpha)
        return R

    @classmethod
    def qr_retraction(
        cls,
        W: np.ndarray,
        Delta: np.ndarray,
        alpha: float = 1.0
    ) -> np.ndarray:
        """
        Retracción polar/QR analíticamente incondicional (Absil et al. 2008):
        R_W(Delta) = qf(W + alpha * Pi_TW(Delta)) con alineación canónica de signos en diagonal R.
        Garantiza ||R^T R - I|| <= machine epsilon incluso para alpha >> 1 o matrices mal condicionadas.
        """
        if W.shape != Delta.shape:
            raise ValueError(f"qr_retraction dimension mismatch: W={W.shape}, Delta={Delta.shape}")
        if not np.isfinite(alpha) or not np.all(np.isfinite(W)) or not np.all(np.isfinite(Delta)):
            raise ValueError("Non-finite input (NaN/Inf) in qr_retraction")
        Delta_tan = cls.project_tangent(W, Delta)
        max_dt = float(np.max(np.abs(Delta_tan)))
        if max_dt > 0.0 and abs(float(alpha)) > (np.finfo(np.float64).max / 4.0) / max_dt:
            raise np.linalg.LinAlgError("Step alpha * Delta_tan exceeds FP64 range in qr_retraction (overflow)")
        step = alpha * Delta_tan
        cand = W + step
        if not bool(np.all(np.isfinite(cand))):
            raise np.linalg.LinAlgError("Non-finite matrix W + alpha * Delta_tan in qr_retraction (overflow)")
        Q, R_mat = np.linalg.qr(cand, mode='reduced')
        if not bool(np.all(np.isfinite(Q))) or not bool(np.all(np.isfinite(R_mat))):
            raise np.linalg.LinAlgError("Non-finite QR factor in qr_retraction")
        diag_R = np.diag(R_mat)
        if np.any(np.abs(diag_R) <= 1e-12):
            raise np.linalg.LinAlgError("Rank-deficient QR factor in qr_retraction (min|diag(R)| <= 1e-12)")
        phase = np.where(diag_R >= 0, 1.0, -1.0)
        return Q * phase

    @classmethod
    def adaptive_retraction(
        cls,
        W: np.ndarray,
        Delta: np.ndarray,
        alpha: float = 1.0,
        cond_k_threshold: float = 1e4,
        defect_tol: float = 1e-13,
    ) -> Tuple[np.ndarray, str]:
        """
        Retracción adaptativa unificada (un solo ensamblado/factorización de K):
        1. Valida finitud, proyecta Delta a T_W St(D, r) y aplica corrección mitad-vertical Wen-Yin.
        2. Si cond(K) <= threshold y el defecto post-retracción <= defect_tol, retorna Cayley-Woodbury.
        3. En caso contrario (o ante LinAlgError), conmuta a fallback incondicional QR.
        """
        if W.shape != Delta.shape:
            raise ValueError(f"adaptive_retraction dimension mismatch: W={W.shape}, Delta={Delta.shape}")
        if not np.isfinite(alpha) or not np.all(np.isfinite(W)) or not np.all(np.isfinite(Delta)):
            raise ValueError("Non-finite input (NaN/Inf) in adaptive_retraction")
        r = W.shape[1]
        Delta_tan = cls.project_tangent(W, Delta)
        step_Delta = alpha * Delta_tan
        Delta_hat = step_Delta - 0.5 * np.dot(W, np.dot(W.T, step_Delta))
        U = np.hstack([W, Delta_hat])
        V = W + 0.5 * step_Delta
        eye_r = np.eye(r, dtype=np.float64)
        zero_r = np.zeros((r, r), dtype=np.float64)
        J_inv = np.block([[zero_r, eye_r], [-eye_r, zero_r]])
        K = J_inv - 0.5 * np.dot(U.T, U)

        cond_K = float("inf")
        if np.all(np.isfinite(K)) and np.all(np.isfinite(V)):
            try:
                cond_K = float(np.linalg.cond(K))
                if np.isfinite(cond_K) and cond_K <= cond_k_threshold:
                    K_inv_UtV = np.linalg.solve(K, np.dot(U.T, V))
                    R = V + 0.5 * np.dot(U, K_inv_UtV)
                    if np.all(np.isfinite(R)):
                        defect = float(np.max(np.abs(np.dot(R.T, R) - eye_r)))
                        if np.isfinite(defect) and defect <= defect_tol:
                            return R, f"CAYLEY_WOODBURY (cond={cond_K:.2e})"
            except np.linalg.LinAlgError:
                pass

        R = cls.qr_retraction(W, Delta_tan, alpha=alpha)
        return R, f"QR_FALLBACK_STABLE (cond={cond_K:.2e})"

    @classmethod
    def edelman_geodesic(
        cls,
        W: np.ndarray,
        Delta: np.ndarray,
        t: float = 1.0
    ) -> np.ndarray:
        """
        Geodésica Riemanniana analítica exacta en St(D, r) (Edelman, Arias & Smith 1998):
        Proyecta Delta a T_W St(D, r) (garantizando A = W^T Delta_tan antisimétrica)
        y construye una base ortonormal U_p in W^perp de rango exacto p <= min(r, D - r)
        mediante SVD truncada + re-ortogonalización contra W (soportando D < 2r, D == r y rango deficiente).
        """
        if W.shape != Delta.shape:
            raise ValueError(f"edelman_geodesic dimension mismatch: W={W.shape}, Delta={Delta.shape}")
        if not np.isfinite(t) or not np.all(np.isfinite(W)) or not np.all(np.isfinite(Delta)):
            raise ValueError("Non-finite input (NaN/Inf) in edelman_geodesic")
        D, r = W.shape
        if float(np.max(np.abs(np.dot(W.T, W) - np.eye(r, dtype=np.float64)))) > 1e-11:
            raise ValueError("W must belong to St(D, r) in edelman_geodesic")

        Delta_tan = cls.project_tangent(W, Delta)
        A_raw = np.dot(W.T, Delta_tan)
        A = 0.5 * (A_raw - A_raw.T)

        Delta_normal = Delta_tan - np.dot(W, A)
        Delta_normal = Delta_normal - np.dot(W, np.dot(W.T, Delta_normal))

        u_svd, s_svd, vt_svd = np.linalg.svd(Delta_normal, full_matrices=False)
        tol = max(D, r) * np.finfo(np.float64).eps * (float(s_svd[0]) if s_svd.size > 0 else 1.0)
        keep = [idx for idx, sv in enumerate(s_svd) if sv > max(tol, 1e-15)]
        max_perp = max(0, D - r)
        keep = keep[:max_perp]
        p = len(keep)

        if p == 0:
            exp_tA = scipy.linalg.expm(t * A)
            return np.dot(W, exp_tA)

        U_p = u_svd[:, keep]
        # Re-ortogonalizar U_p contra W para garantizar [W, U_p]^T [W, U_p] = I_{r+p}
        U_p = U_p - np.dot(W, np.dot(W.T, U_p))
        U_p, R_corr = np.linalg.qr(U_p, mode='reduced')
        R_p = R_corr @ (s_svd[keep, None] * vt_svd[keep, :])

        zero_p = np.zeros((p, p), dtype=np.float64)
        M = np.block([
            [A, -R_p.T],
            [R_p, zero_p]
        ])
        exp_tM = scipy.linalg.expm(t * M)
        sub_exp = exp_tM[:, :r]
        gamma = np.dot(W, sub_exp[:r, :]) + np.dot(U_p, sub_exp[r:, :])
        return gamma

    @staticmethod
    def measure_defect(W: np.ndarray) -> float:
        """Calcula ||W^T W - I_r||_inf."""
        r = W.shape[1]
        gram = np.dot(W.T, W)
        eye = np.eye(r, dtype=np.float64)
        return float(np.max(np.abs(gram - eye)))

    @classmethod
    def riemannian_step_with_decoupled_scale(
        cls,
        Q: np.ndarray,
        scale: np.ndarray,
        grad_Q: np.ndarray,
        grad_scale: np.ndarray,
        momentum_Q: np.ndarray,
        lr_Q: float = 1e-3,
        lr_scale: float = 1e-3,
        beta1: float = 0.9,
        weight_decay_scale: float = 1e-2,
    ) -> Tuple[np.ndarray, np.ndarray, np.ndarray, str]:
        """
        Paso Riemanniano desacoplado (Remediación T2 de Rondas 10/10b3 + Perplexity sonar-pro):
        - Mantiene dirección Q in St(D, r) sin aplicar weight decay sobre Q (evita expulsión de variedad).
        - Aplica weight decay desacoplado de primer orden exclusivamente sobre el factor de escala libre `scale`.
        - Proyecta grad_Q al espacio tangente T_Q St(D, r), actualiza momento con transporte paralelo
          al nuevo punto retraído R_Q y preserva ortogonalidad a nivel de máquina.
        """
        if Q.shape != grad_Q.shape or Q.shape != momentum_Q.shape:
            raise ValueError("Q, grad_Q y momentum_Q deben tener la misma forma (D, r)")

        # 1. Proyección tangente euclídea Pi_TQ(grad_Q) y actualización de momento en T_Q
        g_tan = cls.project_tangent(Q, grad_Q)
        m_cur = beta1 * cls.project_tangent(Q, momentum_Q) + (1.0 - beta1) * g_tan

        # 2. Retracción adaptativa Cayley-Woodbury / QR sobre St(D, r) (sin weight decay en Q)
        Q_next, solver_tag = cls.adaptive_retraction(Q, -m_cur, alpha=lr_Q)

        # 3. Transporte paralelo aproximado del momento al nuevo espacio tangente T_{Q_next} St(D, r)
        m_transported = cls.project_tangent(Q_next, m_cur)

        # 4. Actualización con weight decay desacoplado SOLO sobre la escala Frobenius libre
        scale_next = scale * (1.0 - lr_scale * weight_decay_scale) - lr_scale * grad_scale

        return Q_next, scale_next, m_transported, solver_tag

    @classmethod
    def _polar_retract_order4_exact(cls, Y: np.ndarray, iters: int = 4) -> np.ndarray:
        """Retracción polar de orden 4 hacia St(D, r) con guarda espectral y SVD fail-closed."""
        X = np.asarray(Y, dtype=np.float64)
        if X.ndim != 2 or X.shape[0] < X.shape[1] or not bool(np.all(np.isfinite(X))):
            raise ValueError("Fail-closed: entrada inválida o no finita en retracción polar RK4.")
        r = X.shape[1]
        eye = np.eye(r, dtype=np.float64)
        max_abs = float(np.max(np.abs(X)))
        if max_abs == 0.0 or not math.isfinite(max_abs):
            raise ValueError("Fail-closed: matriz nula o no finita en retracción polar RK4.")
        # Evitar overflow en X.T @ X o divergencia cuando ||E||_2 >= 0.45 (||E||_inf no acota ||E||_2)
        need_svd = max_abs > 1e75
        if not need_svd:
            G0 = X.T @ X
            if not bool(np.all(np.isfinite(G0))):
                need_svd = True
            else:
                E0 = G0 - eye
                fro_e0 = float(np.linalg.norm(E0, ord="fro"))
                if not math.isfinite(fro_e0) or fro_e0 > 0.45:
                    need_svd = True
        if need_svd:
            U, S, Vt = np.linalg.svd(X / max_abs, full_matrices=False)
            if S.size == 0 or float(S[-1]) <= max(X.shape) * float(np.finfo(np.float64).eps) * float(S[0]):
                raise ValueError("Fail-closed: colapso de rango durante integración RK4 Stiefel.")
            X = U @ Vt
        for _ in range(iters):
            G = X.T @ X
            if not bool(np.all(np.isfinite(G))):
                raise ValueError("Fail-closed: overflow en Gram durante retracción polar RK4.")
            E = G - eye
            if float(np.max(np.abs(E))) <= 2.0 * float(np.finfo(np.float64).eps):
                break
            X_next = X @ (eye - 0.5 * E + 0.375 * (E @ E) - 0.3125 * (E @ E @ E))
            if not bool(np.all(np.isfinite(X_next))):
                raise ValueError("Fail-closed: divergencia numérica en retracción polar RK4.")
            X = X_next
        return X

    @classmethod
    def projected_rk4_stiefel(
        cls,
        X0: np.ndarray,
        vector_field_fn,
        dt: float,
        num_steps: int,
        t0: float = 0.0,
        project_stages: bool = False,
    ) -> Dict[str, Any]:
        """
        Integrador Runge-Kutta Proyectado de Orden 4 (PRK4, Hairer-Lubich-Wanner IV.4) para
        ecuaciones diferencial-algebraicas de índice 1 en la variedad de Stiefel St(D, r).

        Evalúa las 4 etapas RK4 sin retraer etapas intermedias (evitando deriva O(dt^2) en
        los coeficientes de Butcher) y ejecuta retracción polar de orden 4 al cierre de cada paso.
        Complejidad de truncamiento local O(dt^5), error global O(dt^4) y deriva algebraica
        ||X(T)^T X(T) - I_r||_inf <= c * eps_mach uniforme en T -> inf.
        """
        X = np.asarray(X0, dtype=np.float64)
        if X.ndim != 2 or X.shape[0] < X.shape[1] or not bool(np.all(np.isfinite(X))):
            raise ValueError("Fail-closed: condición inicial X0 inválida para projected_rk4_stiefel.")
        if not math.isfinite(dt) or dt == 0.0 or int(num_steps) < 1:
            raise ValueError("Fail-closed: dt finito no nulo y num_steps >= 1 requeridos.")

        X = cls._polar_retract_order4_exact(X)
        t = float(t0)
        h = float(dt)
        max_defect = cls.measure_defect(X)

        for _ in range(int(num_steps)):
            k1 = cls.project_tangent(X, np.asarray(vector_field_fn(t, X), dtype=np.float64))

            X2 = X + 0.5 * h * k1
            if project_stages:
                X2 = cls._polar_retract_order4_exact(X2, iters=2)
            k2 = cls.project_tangent(X2, np.asarray(vector_field_fn(t + 0.5 * h, X2), dtype=np.float64), verify_stiefel=project_stages)

            X3 = X + 0.5 * h * k2
            if project_stages:
                X3 = cls._polar_retract_order4_exact(X3, iters=2)
            k3 = cls.project_tangent(X3, np.asarray(vector_field_fn(t + 0.5 * h, X3), dtype=np.float64), verify_stiefel=project_stages)

            X4 = X + h * k3
            if project_stages:
                X4 = cls._polar_retract_order4_exact(X4, iters=2)
            k4 = cls.project_tangent(X4, np.asarray(vector_field_fn(t + h, X4), dtype=np.float64), verify_stiefel=project_stages)

            incr = (h / 6.0) * (k1 + 2.0 * k2 + 2.0 * k3 + k4)
            X = cls._polar_retract_order4_exact(X + incr, iters=4)
            t += h
            max_defect = max(max_defect, cls.measure_defect(X))

        return {
            "X_final": X,
            "t_final": t,
            "num_steps": int(num_steps),
            "final_stiefel_defect": cls.measure_defect(X),
            "max_trajectory_stiefel_defect": max_defect,
        }
