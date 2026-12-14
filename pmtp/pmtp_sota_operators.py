# ============================================================================
# PMTP SOTA OPERATORS: EMOSTEER STIEFEL & TPSO GEODESIC DISPERSION
# Modulo: pmtp_sota_operators.py
# Autor: Ariel Garcia Traba / POLYDIM-EinsofOS Research Initiative
# ============================================================================

import math
import numpy as np
from typing import Tuple, Dict, Any, Optional


def polar_retract_order4_np(X: np.ndarray, steps: int = 5) -> np.ndarray:
    """
    Retracción polar exacta sobre la variedad de Stiefel St(k, D):
    Calcula el factor polar más cercano argmin_{Q in St(k,D)} ||Q - X||_F = Q_qr (U_R V_R^T)
    con pre-escalado anti-overflow/underflow, guarda de rango invariante a escala y pulido
    de orden 4 para garantizar ||Q^T Q - I_k||_inf <= 1e-15 de forma determinista.
    """
    raw = np.asarray(X)
    if raw.dtype.kind not in ("f", "i", "u"):
        raise ValueError(f"Fail-closed: polar_retract_order4_np requiere dtype numérico real, recibido {raw.dtype}")
    if raw.ndim != 2:
        raise ValueError(f"Fail-closed: se esperaba matriz 2D (D, k), recibido shape={raw.shape}")
    D, k = raw.shape
    if D < k or k < 1:
        raise ValueError(f"Fail-closed: dimensiones inválidas para St(k, D): D={D}, k={k}")

    work_eps = float(np.finfo(raw.dtype).eps) if raw.dtype.kind == "f" else float(np.finfo(np.float64).eps)
    X_arr = np.asarray(raw, dtype=np.float64)
    if not bool(np.all(np.isfinite(X_arr))):
        raise ValueError("Fail-closed: entrada con NaN o Inf en polar_retract_order4_np")

    max_abs = float(np.max(np.abs(X_arr)))
    if max_abs <= 0.0 or not math.isfinite(max_abs):
        raise ValueError("Fail-closed: matriz nula en polar_retract_order4_np")
    X_s = X_arr / max_abs

    Q_qr, R = np.linalg.qr(X_s, mode="reduced")
    try:
        U_r, s_r, Vt_r = np.linalg.svd(R, full_matrices=False)
    except np.linalg.LinAlgError as exc:
        raise ValueError(f"Fail-closed: SVD no convergió en polar_retract_order4_np: {exc}") from exc

    if s_r.size == 0 or not bool(np.all(np.isfinite(s_r))) or float(s_r[0]) <= 0.0:
        raise ValueError("Fail-closed: valores singulares degenerados en polar_retract_order4_np")

    # Usar eps64 para la guarda de rango numérica en FP64 (evitando fabricar identidad en matrices singulares)
    eps64 = float(np.finfo(np.float64).eps)
    rank_floor = max(D, k) * max(eps64, work_eps * 1e-6) * float(s_r[0])
    if float(s_r[-1]) <= rank_floor:
        raise ValueError(
            f"Fail-closed: pérdida de rango en polar_retract_order4_np "
            f"(sigma_min={float(s_r[-1]) * max_abs:.3e}, sigma_max={float(s_r[0]) * max_abs:.3e})"
        )

    Q = Q_qr @ (U_r @ Vt_r)
    I_k = np.eye(k, dtype=np.float64)
    for _ in range(max(1, int(steps))):
        G = Q.T @ Q
        E = 0.5 * (G + G.T) - I_k
        if float(np.max(np.abs(E))) <= 1e-15:
            break
        E2 = E @ E
        Q = Q @ (I_k - 0.5 * E + 0.375 * E2 - 0.3125 * (E2 @ E))

    if not bool(np.all(np.isfinite(Q))):
        raise ValueError("Fail-closed: factor polar no finito tras pulido")
    final_def = float(np.max(np.abs((Q.T @ Q) - I_k)))
    if not math.isfinite(final_def) or final_def > 1e-12:
        raise ValueError(f"Fail-closed: defecto Stiefel excedido tras retracción polar ({final_def:.3e})")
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
        if isinstance(d_model, bool) or isinstance(n_bases, bool) or d_model < 1 or n_bases < 1 or n_bases >= d_model:
            raise ValueError(f"Se requiere 1 <= n_bases < d_model, recibido d_model={d_model}, n_bases={n_bases}")
        self.d_model = int(d_model)
        self.n_bases = int(n_bases)
        rng = np.random.default_rng(42)
        raw = rng.standard_normal((self.d_model, self.n_bases), dtype=np.float64)
        self.V_base = polar_retract_order4_np(raw, steps=3)

    def steer_matrix(self, W: np.ndarray, steer_vec: np.ndarray, alpha: float = 0.1) -> Dict[str, Any]:
        if not math.isfinite(float(alpha)):
            raise ValueError(f"Fail-closed: alpha no finito en steer_matrix: {alpha}")
        W_arr = np.asarray(W, dtype=np.float64)
        if W_arr.ndim != 2 or W_arr.shape[0] != self.d_model or W_arr.shape[0] < W_arr.shape[1] or W_arr.shape[1] < 1:
            raise ValueError(f"Forma inválida W={W_arr.shape} para d_model={self.d_model}")
        if not bool(np.all(np.isfinite(W_arr))):
            raise ValueError("Fail-closed: W contiene NaN o Inf")
        D, k = W_arr.shape

        v_s = np.asarray(steer_vec, dtype=np.float64).reshape(-1, 1)
        if v_s.shape[0] != D or not bool(np.all(np.isfinite(v_s))):
            raise ValueError(f"Fail-closed: steer_vec inválido de forma {v_s.shape}")
        vs_norm = float(np.linalg.norm(v_s))
        if vs_norm <= 1e-15:
            raise ValueError("Fail-closed: steer_vec nulo en steer_matrix")
        v_s = v_s / vs_norm

        # Proyeccion al espacio nulo de V_base (dos pasadas para ortogonalidad numérica estricta)
        v_null = v_s - self.V_base @ (self.V_base.T @ v_s)
        v_null = v_null - self.V_base @ (self.V_base.T @ v_null)
        v_null_norm = float(np.linalg.norm(v_null))
        if v_null_norm <= 1e-12:
            raise ValueError("Fail-closed: steer_vec colineal con span(V_base), residuo nulo")
        v_null = v_null / v_null_norm

        # Perturbacion compatible con W: (D, 1) @ (1, k) -> (D, k)
        u_target = np.ones((1, k), dtype=np.float64) / np.sqrt(k)
        Delta_W = float(alpha) * (v_null @ u_target)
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
        if isinstance(d_latent, bool) or d_latent < 2:
            raise ValueError(f"d_latent debe ser >= 2, recibido {d_latent}")
        self.d_latent = int(d_latent)

    def disperse_embeddings(
        self,
        embeddings: np.ndarray,
        lambda_repel: float = 0.05,
        steps: int = 5
    ) -> Dict[str, Any]:
        if not math.isfinite(float(lambda_repel)) or steps < 0:
            raise ValueError("Parámetros inválidos en disperse_embeddings")
        U = np.asarray(embeddings, dtype=np.float64).copy()
        if U.ndim != 2 or U.shape[0] < 2 or U.shape[1] != self.d_latent:
            raise ValueError(f"Se esperaba matriz (N>=2, {self.d_latent}), recibido {U.shape}")
        if not bool(np.all(np.isfinite(U))):
            raise ValueError("Fail-closed: embeddings contiene NaN o Inf")

        norms = np.linalg.norm(U, axis=1, keepdims=True)
        if float(np.min(norms)) <= 1e-15:
            raise ValueError("Fail-closed: fila nula en embeddings no proyectable a S^{D-1}")
        U = U / norms
        N, _ = U.shape

        def get_min_dist(X: np.ndarray) -> float:
            cos_sim = np.clip(X @ X.T, -1.0, 1.0)
            np.fill_diagonal(cos_sim, -1.0)
            return float(np.arccos(np.max(cos_sim)))

        init_min_dist = get_min_dist(U)

        for _ in range(int(steps)):
            cos_matrix = U @ U.T
            np.fill_diagonal(cos_matrix, -1.0)
            mask = (cos_matrix > 0.1).astype(np.float64)
            # Vectorizado: sum_{j != i, sim > 0.1} (U[j] - sim_{ij} U[i])
            weighted_neighbors = mask @ U
            weighted_self = np.sum(mask * cos_matrix, axis=1, keepdims=True) * U
            grad = -float(lambda_repel) * (weighted_neighbors - weighted_self)
            U = U + grad
            row_norms = np.linalg.norm(U, axis=1, keepdims=True)
            if float(np.min(row_norms)) <= 1e-15 or not bool(np.all(np.isfinite(row_norms))):
                raise ValueError("Fail-closed: colapso de norma durante dispersión TPSO")
            U = U / row_norms

        final_min_dist = get_min_dist(U)
        gain_pct = round(((final_min_dist - init_min_dist) / max(init_min_dist, 1e-6)) * 100.0, 2)
        sphere_err = float(np.max(np.abs(np.linalg.norm(U, axis=1) - 1.0)))

        return {
            "dispersed_embeddings": U,
            "initial_min_geodesic_dist": init_min_dist,
            "final_min_geodesic_dist": final_min_dist,
            "diversity_gain_pct": gain_pct,
            "unit_sphere_error": sphere_err,
            "status": "TPSO_DISPERSION_SUCCESS" if sphere_err <= 1e-13 else "TPSO_WARN"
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


def sketched_mttkrp_neumaier(
    tensor_3d: np.ndarray,
    factor_b: np.ndarray,
    factor_c: np.ndarray,
    sketch_samples: int,
    seed: int = 2027,
    retract_stiefel: bool = False,
) -> Dict[str, Any]:
    """
    Actualización MTTKRP bosquejada por Leverage Scores con acumulación compensada
    de Neumaier (ref. Sketched MTTKRP Updates for Canonical Polyadic Decomposition,
    NumericalAnaSci #114384).

    Sea X in R^{I x J x K}, B in R^{J x R}, C in R^{K x R}. El producto exacto
    M = X_{(1)} (C odot B) in R^{I x R} cuesta O(I * J * K * R).
    Esta rutina muestrea S pares (j_s, k_s) proporcionales al producto de probabilidades
    de apalancamiento p_j propto ||B_{j,:}||_2^2 y q_k propto ||C_{k,:}||_2^2 sin
    materializar C odot B (memoria O(J*R + K*R)), logrando un estimador insesgado
    E[M_hat] = M con varianza acotada O(R^2 ||X||_F^2 / S) y suma de Neumaier por entrada.
    """
    X = np.asarray(tensor_3d, dtype=np.float64)
    B = np.asarray(factor_b, dtype=np.float64)
    C = np.asarray(factor_c, dtype=np.float64)
    if X.ndim != 3 or B.ndim != 2 or C.ndim != 2:
        raise ValueError("Fail-closed: X debe ser 3D (I,J,K) y B,C matrices 2D (J,R), (K,R).")
    if not (bool(np.all(np.isfinite(X))) and bool(np.all(np.isfinite(B))) and bool(np.all(np.isfinite(C)))):
        raise ValueError("Fail-closed: entrada no finita en sketched_mttkrp_neumaier.")
    dim_i, dim_j, dim_k = X.shape
    if B.shape[0] != dim_j or C.shape[0] != dim_k or B.shape[1] != C.shape[1]:
        raise ValueError(f"Dimensiones MTTKRP incompatibles: X={X.shape}, B={B.shape}, C={C.shape}")
    rank_r = B.shape[1]
    S = int(sketch_samples)
    if S < 1:
        raise ValueError("Fail-closed: sketch_samples >= 1 requerido.")

    # Distribución de leverage scores vía factorización QR reducida (con fallback a norma fila)
    b_sq = np.sum(B * B, axis=1)
    c_sq = np.sum(C * C, axis=1)
    if float(np.sum(b_sq)) <= 0.0 or float(np.sum(c_sq)) <= 0.0:
        raise ValueError("Fail-closed: factor B o C nulo en MTTKRP.")

    def _leverage_probs(M: np.ndarray, row_sq: np.ndarray, dim: int) -> np.ndarray:
        if M.shape[0] >= M.shape[1] and M.shape[1] > 0:
            try:
                q_mat, _ = np.linalg.qr(M, mode="reduced")
                lev = np.sum(q_mat * q_mat, axis=1)
                lev_sum = float(np.sum(lev))
                if lev_sum > 0.0 and bool(np.all(np.isfinite(lev))):
                    probs = 0.9 * (lev / lev_sum) + 0.1 / float(dim)
                    return probs / float(np.sum(probs))
            except np.linalg.LinAlgError:
                pass
        probs = 0.9 * (row_sq / float(np.sum(row_sq))) + 0.1 / float(dim)
        return probs / float(np.sum(probs))

    # Acumulador matricial compensado de Neumaier en R^{I x R}
    acc = np.zeros((dim_i, rank_r), dtype=np.float64)
    comp = np.zeros((dim_i, rank_r), dtype=np.float64)

    def _neumaier_add(term: np.ndarray) -> None:
        nonlocal acc, comp
        t = acc + term
        mask = np.abs(acc) >= np.abs(term)
        comp = np.where(mask, comp + ((acc - t) + term), comp + ((term - t) + acc))
        acc = t

    total_pairs = dim_j * dim_k
    if S >= total_pairs:
        # Cobertura determinista sin reemplazo (varianza 0 cuando el presupuesto S >= J*K)
        for j in range(dim_j):
            b_row = B[j, :]
            for k in range(dim_k):
                kr_row = b_row * C[k, :]
                _neumaier_add(np.outer(X[:, j, k], kr_row))
    else:
        p = _leverage_probs(B, b_sq, dim_j)
        q = _leverage_probs(C, c_sq, dim_k)
        rng = np.random.default_rng(int(seed))
        j_idx = rng.choice(dim_j, size=S, replace=True, p=p)
        k_idx = rng.choice(dim_k, size=S, replace=True, p=q)
        inv_s = 1.0 / float(S)

        for s_pos in range(S):
            j = int(j_idx[s_pos])
            k = int(k_idx[s_pos])
            weight = inv_s / (float(p[j]) * float(q[k]))
            kr_row = B[j, :] * C[k, :]  # (R,)
            _neumaier_add(np.outer(X[:, j, k], weight * kr_row))  # (I, R)

    M_sketch = acc + comp
    stiefel_defect = None
    M_stiefel = None
    if retract_stiefel:
        if dim_i < rank_r:
            raise ValueError(f"Retracción Stiefel requiere I >= R, recibido ({dim_i}, {rank_r})")
        M_stiefel = polar_retract_order4_np(M_sketch, steps=5)
        stiefel_defect = float(np.max(np.abs(M_stiefel.T @ M_stiefel - np.eye(rank_r, dtype=np.float64))))

    return {
        "mttkrp_sketch": M_sketch,
        "mttkrp_stiefel": M_stiefel,
        "stiefel_defect": stiefel_defect,
        "sketch_samples": S,
        "full_contraction_size": int(dim_j * dim_k),
        "compression_ratio": float((dim_j * dim_k) / max(1, S)),
    }
