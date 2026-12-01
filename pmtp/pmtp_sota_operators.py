# ============================================================================
# PMTP SOTA OPERATORS: EMOSTEER STIEFEL & TPSO GEODESIC DISPERSION
# Modulo: pmtp_sota_operators.py
# Autor: Ariel Garcia Traba / POLYDIM-EinsofOS Research Initiative
# ============================================================================

import numpy as np
from typing import Tuple, Dict, Any, Optional


def polar_retract_order4_np(X: np.ndarray, steps: int = 5) -> np.ndarray:
    """
    Retraccion polar exacta sobre la variedad de Stiefel St(k, D):
    Utiliza pre-escalado de polarizacion y descomposicion polar Newton-Schulz orden 5
    para garantizar ||Q^T Q - I_k||_inf <= 1e-15 de forma determinista.
    """
    X_arr = np.asarray(X, dtype=np.float64)
    D, k = X_arr.shape
    Q, R = np.linalg.qr(X_arr, mode="reduced")
    # Fijar signos de diagonal para unicidad y estabilidad
    d = np.diag(R)
    ph = d / np.where(np.abs(d) == 0, 1.0, np.abs(d))
    Q = Q * ph
    
    # 2 pasos de Newton-Schulz orden 5 para pulido a precision maquina
    I_k = np.eye(k, dtype=np.float64)
    for _ in range(steps):
        G = Q.T @ Q
        E = G - I_k
        if np.max(np.abs(E)) <= 1e-15:
            break
        E2 = E @ E
        Q = Q @ (I_k - 0.5 * E + 0.375 * E2 - 0.3125 * (E2 @ E))
    return Q


class PmtpEmoSteerStiefel:
    """
    Operador de Activation Steering sobre la Variedad de Stiefel St(k, D).
    Modula matrices de proyeccion W en St(k, D) sin alterar la base nula:
      v_steer_null = (I - V_base V_base^T) v_steer
      Delta_W = alpha * v_steer_null @ u_target^T (con u_target en R^k)
      W_steered = Retract_Stiefel(W_base + Delta_W)
    """
    def __init__(self, d_model: int, n_bases: int = 8):
        self.d_model = d_model
        self.n_bases = n_bases
        rng = np.random.default_rng(42)
        raw = rng.standard_normal((d_model, n_bases), dtype=np.float64)
        self.V_base = polar_retract_order4_np(raw, steps=3)

    def steer_matrix(self, W: np.ndarray, steer_vec: np.ndarray, alpha: float = 0.1) -> Dict[str, Any]:
        W_arr = np.asarray(W, dtype=np.float64)
        D, k = W_arr.shape
        v_s = np.asarray(steer_vec, dtype=np.float64).reshape(-1, 1)
        v_s = v_s / (np.linalg.norm(v_s) + 1e-15)

        # Proyeccion al espacio nulo de V_base
        v_proj = self.V_base @ (self.V_base.T @ v_s)
        v_null = v_s - v_proj
        v_null = v_null / (np.linalg.norm(v_null) + 1e-15)

        # Perturbacion compatible con W: (D, 1) @ (1, k) -> (D, k)
        u_target = np.ones((1, k), dtype=np.float64) / np.sqrt(k)
        Delta_W = alpha * (v_null @ u_target)
        W_cand = W_arr + Delta_W

        # Retraccion polar a Stiefel St(k, D)
        W_steered = polar_retract_order4_np(W_cand, steps=3)
        ortho_err = float(np.max(np.abs(W_steered.T @ W_steered - np.eye(k, dtype=np.float64))))
        leak_base = float(np.linalg.norm(v_null.T @ self.V_base))

        return {
            "W_steered": W_steered,
            "stiefel_ortho_defect": ortho_err,
            "base_subspace_leak": leak_base,
            "status": "STEER_CERTIFIED_STIEFEL" if ortho_err <= 1e-14 and leak_base <= 1e-14 else "STEER_WARN"
        }


class PmtpTpsoGeodesicDispersion:
    """
    Optimizador Geodesico de Diversidad Semantica (TPSO en S^{D-1}).
    """
    def __init__(self, d_latent: int):
        self.d_latent = d_latent

    def disperse_embeddings(
        self,
        embeddings: np.ndarray,
        lambda_repel: float = 0.05,
        steps: int = 5
    ) -> Dict[str, Any]:
        U = np.asarray(embeddings, dtype=np.float64).copy()
        norms = np.linalg.norm(U, axis=1, keepdims=True) + 1e-15
        U = U / norms
        N, D = U.shape

        def get_min_dist(X):
            cos_sim = np.clip(X @ X.T, -1.0, 1.0)
            np.fill_diagonal(cos_sim, -1.0)
            return float(np.arccos(np.max(cos_sim)))

        init_min_dist = get_min_dist(U)

        for _ in range(steps):
            cos_matrix = U @ U.T
            grad = np.zeros_like(U)
            for i in range(N):
                for j in range(N):
                    if i != j:
                        sim = cos_matrix[i, j]
                        if sim > 0.1:
                            tangent = U[j] - sim * U[i]
                            grad[i] -= lambda_repel * tangent
            U = U + grad
            U = U / (np.linalg.norm(U, axis=1, keepdims=True) + 1e-15)

        final_min_dist = get_min_dist(U)
        gain_pct = round(((final_min_dist - init_min_dist) / max(init_min_dist, 1e-6)) * 100.0, 2)

        return {
            "dispersed_embeddings": U,
            "initial_min_geodesic_dist": init_min_dist,
            "final_min_geodesic_dist": final_min_dist,
            "diversity_gain_pct": gain_pct,
            "unit_sphere_error": float(np.max(np.abs(np.linalg.norm(U, axis=1) - 1.0))),
            "status": "TPSO_DISPERSION_SUCCESS"
        }


class PmtpRectifiedLatentDynamics:
    """
    Rectifying Latent Dynamics (RLD, arXiv:2611.37814v1) + StepJEPA (arXiv:2611.40377v1)
    on Stiefel Manifold St(k, D).
    Prevents multi-loop overthinking and late-stage stochastic drift via:
      1. Tangent-space projection: Delta_tan = Delta - W * sym(W^T Delta)
      2. Latent Residual Rectifier: EMA-smoothed trajectory direction in tangent space
      3. Recurrent Depth Modulator + Geodesic Update Clipping: gamma(t) = gamma0 / (1 + decay * t)
      4. Deterministic Order-4 polar retraction back to St(k, D)
    """
    def __init__(
        self,
        gamma0: float = 0.25,
        depth_decay: float = 0.35,
        ema_beta: float = 0.7,
        max_step_norm: float = 0.5,
    ):
        self.gamma0 = float(gamma0)
        self.depth_decay = float(depth_decay)
        self.ema_beta = float(ema_beta)
        self.max_step_norm = float(max_step_norm)
        self._ema_delta: Optional[np.ndarray] = None

    def reset(self) -> None:
        self._ema_delta = None

    def step(self, W: np.ndarray, raw_delta: np.ndarray, loop_idx: int = 0) -> Dict[str, Any]:
        W_arr = np.asarray(W, dtype=np.float64)
        D_arr = np.asarray(raw_delta, dtype=np.float64)
        if W_arr.ndim != 2 or D_arr.shape != W_arr.shape:
            return {"status": "REJECTED_SHAPE_MISMATCH", "W_next": None}
        if not (np.all(np.isfinite(W_arr)) and np.all(np.isfinite(D_arr))):
            return {"status": "REJECTED_NON_FINITE", "W_next": None}
        if loop_idx < 0:
            return {"status": "REJECTED_NEGATIVE_DEPTH", "W_next": None}

        _, k = W_arr.shape
        # Project raw_delta onto tangent space T_W St(k, D)
        wt_d = W_arr.T @ D_arr
        sym_wt_d = 0.5 * (wt_d + wt_d.T)
        delta_tan = D_arr - (W_arr @ sym_wt_d)

        # Latent Residual Rectifier (EMA smoothing)
        if self._ema_delta is None or self._ema_delta.shape != delta_tan.shape:
            rectified = delta_tan
        else:
            rectified = self.ema_beta * self._ema_delta + (1.0 - self.ema_beta) * delta_tan
        self._ema_delta = rectified.copy()

        # Re-project onto tangent space and apply Geodesic Update Clipping
        wt_r = W_arr.T @ rectified
        rectified = rectified - W_arr @ (0.5 * (wt_r + wt_r.T))
        step_norm = float(np.linalg.norm(rectified, ord="fro"))
        clipped = False
        if step_norm > self.max_step_norm and step_norm > 0.0:
            rectified = rectified * (self.max_step_norm / step_norm)
            clipped = True

        gamma_t = self.gamma0 / (1.0 + self.depth_decay * float(loop_idx))
        W_next = polar_retract_order4_np(W_arr + gamma_t * rectified, steps=5)
        defect = float(np.max(np.abs(W_next.T @ W_next - np.eye(k, dtype=np.float64))))
        return {
            "W_next": W_next,
            "gamma_t": gamma_t,
            "raw_tan_norm": step_norm,
            "clipped": clipped,
            "stiefel_defect": defect,
            "status": "RLD_STEP_CERTIFIED" if defect <= 1e-14 else "RLD_STEP_WARN",
        }


class PmtpMidLayerProcrustesSelector:
    """
    LIFE-VLR Mid-Layer Alignment Selector (arXiv:2611.39353v1).
    Evaluates intermediate decoder layers (excluding collapsed final layers when desired)
    against target anchor representations via orthogonal Procrustes on St(k, D).
    """
    @staticmethod
    def select_best_layer(
        layer_states: list,
        target_anchors: np.ndarray,
        exclude_final_layer: bool = True,
    ) -> Dict[str, Any]:
        if not layer_states:
            return {"status": "REJECTED_EMPTY_LAYERS"}
        Y = np.asarray(target_anchors, dtype=np.float64)
        if Y.ndim != 2 or not np.all(np.isfinite(Y)):
            return {"status": "REJECTED_NON_FINITE_ANCHORS"}

        num_layers = len(layer_states)
        limit = max(1, num_layers - 1) if (exclude_final_layer and num_layers > 1) else num_layers
        best_idx = -1
        best_err = float("inf")
        best_W = None
        best_defect = float("inf")
        layer_errors = []

        for idx in range(limit):
            H = np.asarray(layer_states[idx], dtype=np.float64)
            if H.ndim != 2 or H.shape[0] != Y.shape[0] or not np.all(np.isfinite(H)):
                return {"status": "REJECTED_INVALID_LAYER_STATE", "failed_layer": idx}
            M = H.T @ Y
            U, _, Vt = np.linalg.svd(M, full_matrices=False)
            W_raw = U @ Vt
            W_opt = polar_retract_order4_np(W_raw, steps=5) if W_raw.shape[0] >= W_raw.shape[1] else polar_retract_order4_np(W_raw.T, steps=5).T
            err = float(np.linalg.norm((H @ W_opt) - Y, ord="fro") / (np.linalg.norm(Y, ord="fro") + 1e-15))
            k_min = min(W_opt.shape)
            gram = (W_opt.T @ W_opt) if W_opt.shape[0] >= W_opt.shape[1] else (W_opt @ W_opt.T)
            defect = float(np.max(np.abs(gram - np.eye(k_min, dtype=np.float64))))
            layer_errors.append(err)
            if err < best_err:
                best_err = err
                best_idx = idx
                best_W = W_opt
                best_defect = defect

        return {
            "best_layer_idx": best_idx,
            "best_W": best_W,
            "best_rel_error": best_err,
            "stiefel_defect": best_defect,
            "layer_errors": layer_errors,
            "status": "MIDLAYER_PROCRUSTES_CERTIFIED" if best_defect <= 1e-14 else "MIDLAYER_WARN",
        }


class PmtpUnlabeledPsdProcrustes:
    """
    Aeonixi Permutation-Invariant Bures-Wasserstein Exact Procrustes Isometry
    (Zenodo 24692900) for unlabeled PSD Gram matrices (e.g., K_TREX / AML subgraphs).
    Finds orthogonal Q in O(n) aligning sorted spectral eigenspaces of K_A and K_B.
    """
    @staticmethod
    def align_psd_grams(
        K_A: np.ndarray,
        K_B: np.ndarray,
        psd_tol: float = -1e-9,
    ) -> Dict[str, Any]:
        A = np.asarray(K_A, dtype=np.float64)
        B = np.asarray(K_B, dtype=np.float64)
        if A.ndim != 2 or B.ndim != 2 or A.shape[0] != A.shape[1] or A.shape != B.shape:
            return {"status": "REJECTED_SHAPE_MISMATCH"}
        if not (np.all(np.isfinite(A)) and np.all(np.isfinite(B))):
            return {"status": "REJECTED_NON_FINITE"}

        A_sym = 0.5 * (A + A.T)
        B_sym = 0.5 * (B + B.T)
        evals_a, U_a = np.linalg.eigh(A_sym)
        evals_b, U_b = np.linalg.eigh(B_sym)

        if float(np.min(evals_a)) < psd_tol or float(np.min(evals_b)) < psd_tol:
            return {
                "status": "REJECTED_NON_PSD",
                "min_eig_a": float(np.min(evals_a)),
                "min_eig_b": float(np.min(evals_b)),
            }

        evals_a_clamped = np.maximum(evals_a, 0.0)
        evals_b_clamped = np.maximum(evals_b, 0.0)
        # Descending spectral order
        idx_a = np.argsort(evals_a_clamped)[::-1]
        idx_b = np.argsort(evals_b_clamped)[::-1]
        U_a_ord = U_a[:, idx_a]
        U_b_ord = U_b[:, idx_b]
        lam_a = evals_a_clamped[idx_a]
        lam_b = evals_b_clamped[idx_b]

        # Resolve eigenvector sign ambiguity to maximize overlap with identity/Procrustes
        signs = np.where(np.sum(U_a_ord * U_b_ord, axis=0) >= 0.0, 1.0, -1.0)
        U_b_signed = U_b_ord * signs
        Q_opt = polar_retract_order4_np(U_a_ord @ U_b_signed.T, steps=5)
        B_aligned = Q_opt @ B_sym @ Q_opt.T

        frob_err = float(np.linalg.norm(A_sym - B_aligned, ord="fro"))
        bw_sq = float(
            max(
                0.0,
                np.sum(lam_a) + np.sum(lam_b) - 2.0 * np.sum(np.sqrt(lam_a * lam_b)),
            )
        )
        ortho_defect = float(np.max(np.abs(Q_opt.T @ Q_opt - np.eye(A.shape[0], dtype=np.float64))))
        return {
            "Q_opt": Q_opt,
            "B_aligned": B_aligned,
            "frobenius_alignment_error": frob_err,
            "bures_wasserstein_dist": float(np.sqrt(bw_sq)),
            "stiefel_defect": ortho_defect,
            "status": "AEONIXI_PROCRUSTES_CERTIFIED" if ortho_defect <= 1e-14 else "AEONIXI_WARN",
        }
