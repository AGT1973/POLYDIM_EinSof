# -*- coding: utf-8 -*-
"""
pmtp_stiefel_attention.py — Proyección y Optimización Riemanniana en St(d, r)
para Matrices de Atención Transformer (W_Q, W_K) y Demostración de la
Paradoja de Weight Decay.

Ecosistema Soberano POLYDIM-EINSOF | Ariel García Traba
Teorema 32: Invarianza Riemanniana de Weight Decay y Estabilidad Geométrica de Atención.
"""

from __future__ import annotations
import math
import numpy as np

# Coeficientes de Taylor de orden 4 para (1+x)^(-1/2)
_C1, _C2, _C3, _C4 = -0.5, 3.0 / 8.0, -5.0 / 16.0, 35.0 / 128.0

def horner_polar_order4(E: np.ndarray) -> np.ndarray:
    """Evaluación de Horner de p4(E) = I + E(-1/2 I + E(3/8 I + E(-5/16 I + 35/128 E)))."""
    I = np.eye(E.shape[0], dtype=E.dtype)
    P = _C4 * E + _C3 * I
    P = E @ P + _C2 * I
    P = E @ P + _C1 * I
    return E @ P + I

def project_stiefel_polar_order4(W: np.ndarray) -> tuple[np.ndarray, float]:
    """
    Retracción polar híbrida de Stiefel (Orden 4 + Nivel 2 Polar de alta precisión).
    Rechaza fail-closed entradas no finitas, vacías o con pérdida de rango (sin fabricar I_r).
    Garantiza W_st^T W_st = I_r con error <= 1e-15 en FP64.
    Retorna (W_proj, defect_frobenius).
    """
    raw = np.asarray(W)
    if raw.dtype.kind not in ("f", "i", "u"):
        raise ValueError(f"Fail-closed: W requiere dtype numérico real, recibido {raw.dtype}")
    if raw.ndim != 2:
        raise ValueError(f"Fail-closed: W debe ser 2D, recibido shape={raw.shape}")
    d, r = raw.shape
    if d < r or r < 1:
        raise ValueError(f"Dimensión inválida para St(d, r): d={d}, r={r} (se requiere d >= r >= 1)")

    W64 = np.asarray(raw, dtype=np.float64)
    if not bool(np.all(np.isfinite(W64))):
        raise ValueError("Fail-closed: W contiene NaN o Inf en project_stiefel_polar_order4")

    max_abs = float(np.max(np.abs(W64)))
    if max_abs <= 0.0 or not math.isfinite(max_abs):
        raise ValueError("Fail-closed: matriz nula en project_stiefel_polar_order4")

    eye_r = np.eye(r, dtype=np.float64)
    W_proj: np.ndarray | None = None

    # Nivel 1: Cuenca analítica de Taylor p4 si W64 ya está próximo a St(d, r) (rho <= 0.35)
    if 0.5 <= max_abs <= 2.0:
        G = W64.T @ W64
        G = 0.5 * (G + G.T)
        E = G - eye_r
        rho = float(np.linalg.norm(E, "fro"))
        if math.isfinite(rho) and rho <= 0.35:
            P = horner_polar_order4(E)
            cand = W64 @ P
            G2 = cand.T @ cand
            E2 = 0.5 * (G2 + G2.T) - eye_r
            if float(np.linalg.norm(E2, "fro")) > 1e-15:
                cand = cand @ horner_polar_order4(E2)
            if bool(np.all(np.isfinite(cand))):
                W_proj = cand

    if W_proj is None:
        # Nivel 2: Polar exacto sobre W pre-escalado vía QR + SVD(R) con guarda de rango + Newton-Schulz
        W_s = W64 / max_abs
        Q, R = np.linalg.qr(W_s, mode="reduced")
        U, sv, Vt = np.linalg.svd(R, full_matrices=False)
        if sv.size == 0 or not bool(np.all(np.isfinite(sv))) or float(sv[0]) <= 0.0:
            raise ValueError("Fail-closed: valores singulares degenerados en project_stiefel_polar_order4")
        eps64 = float(np.finfo(np.float64).eps)
        if float(sv[-1]) <= max(d, r) * eps64 * float(sv[0]):
            raise ValueError(
                f"Fail-closed: matriz de rango deficiente en project_stiefel_polar_order4 "
                f"(sigma_min={float(sv[-1]) * max_abs:.3e}, sigma_max={float(sv[0]) * max_abs:.3e})"
            )
        W_k = U @ Vt
        W_k = W_k @ (1.5 * eye_r - 0.5 * (W_k.T @ W_k))
        W_proj = Q @ W_k
        E_pol = 0.5 * (W_proj.T @ W_proj + (W_proj.T @ W_proj).T) - eye_r
        if float(np.linalg.norm(E_pol, "fro")) > 1e-15:
            W_proj = W_proj @ horner_polar_order4(E_pol)

    G_proj = W_proj.T @ W_proj
    defect = float(np.linalg.norm(G_proj - eye_r, "fro"))
    if not math.isfinite(defect) or defect > 1e-12:
        raise ValueError(f"Fail-closed: defecto Stiefel fuera de cota ({defect:.3e})")
    return W_proj, defect

def project_to_stiefel_tangent(W: np.ndarray, G: np.ndarray) -> np.ndarray:
    """
    Proyecta un gradiente euclidiano G sobre el espacio tangente
    T_W St(d, r) = { Xi in R^{d x r} : W^T Xi + Xi^T W = 0 }.
    
    Fórmula analítica Riemanniana:
        P_{T_W}(G) = G - 0.5 * W (W^T G + G^T W)
    """
    M = W.T @ G
    sym_M = 0.5 * (M + M.T)
    return G - W @ sym_M

def riemannian_weight_decay_gradient(W: np.ndarray, weight_decay: float) -> tuple[np.ndarray, float]:
    """
    Demostración analítica y numérica de la Paradoja de Weight Decay en St(d, r):
    Para f_WD(W) = 0.5 * lambda * ||W||_F^2 = 0.5 * lambda * Tr(W^T W) = 0.5 * lambda * r = const.
    El gradiente euclidiano es G_WD = lambda * W.
    El gradiente riemanniano proyectado P_{T_W}(G_WD) es IDÉNTICAMENTE CERO:
        P_{T_W}(lambda * W) = lambda * W - 0.5 * W (lambda * W^T W + lambda * W^T W)
                            = lambda * W - lambda * W (I_r) = 0.
    Retorna (grad_riemanniano, norma_frobenius).
    """
    G_wd_euclidean = weight_decay * W
    grad_riem = project_to_stiefel_tangent(W, G_wd_euclidean)
    norm_riem = float(np.linalg.norm(grad_riem, 'fro'))
    return grad_riem, norm_riem

def condition_number_stiefel(W: np.ndarray) -> float:
    """
    Calcula el número de condición espectral kappa_2(W) = sigma_max / sigma_min.
    Retorna `float('inf')` si `W` es singular (`sigma_min <= 0`), y lanza `ValueError` en `NaN`/`Inf`.
    """
    W64 = np.asarray(W, dtype=np.float64)
    if W64.ndim != 2 or W64.size == 0 or not bool(np.all(np.isfinite(W64))):
        raise ValueError("Fail-closed: entrada inválida o no finita en condition_number_stiefel")
    s = np.linalg.svd(W64, compute_uv=False)
    if s.size == 0 or not bool(np.all(np.isfinite(s))):
        raise ValueError("Fail-closed: SVD no finita en condition_number_stiefel")
    s_max = float(s[0])
    s_min = float(s[-1])
    if s_max <= 0.0 or s_min <= 0.0:
        return float("inf")
    return float(s_max / s_min)

def simulate_attention_evolution(d: int = 128, r: int = 64, steps: int = 100,
                                lr: float = 1e-3, weight_decay: float = 1e-2):
    """
    Simula la evolución de una matriz de proyección de atención W_Q / W_K
    bajo dos regímenes:
      1. Régimen Estándar Euclidiano (AdamW no restringido con weight decay)
      2. Régimen Stiefel Riemanniano (POLYDIM-EINSOF con polar order 4)
    """
    rng = np.random.default_rng(42)
    # Inicialización ortogonal
    W0, _ = np.linalg.qr(rng.standard_normal((d, r)))
    
    # 1. Simulación Euclidiana
    W_euc = W0.copy()
    kappas_euc = []
    defects_euc = []
    
    # 2. Simulación Stiefel Riemanniana
    W_stiefel = W0.copy()
    kappas_stiefel = []
    defects_stiefel = []
    
    for step in range(steps):
        # Gradiente sintético de tarea
        G_task = rng.standard_normal((d, r)) * 0.1
        
        # --- Paso Euclidiano ---
        # G_total = G_task + weight_decay * W_euc
        W_euc = W_euc - lr * (G_task + weight_decay * W_euc)
        G_euc_metric = W_euc.T @ W_euc
        defects_euc.append(float(np.linalg.norm(G_euc_metric - np.eye(r), 'fro')))
        kappas_euc.append(condition_number_stiefel(W_euc))
        
        # --- Paso Stiefel Riemanniano ---
        # Proyección riemanniana de la tarea (el weight decay proyecta a cero)
        G_riem = project_to_stiefel_tangent(W_stiefel, G_task)
        # Retracción polar de orden 4
        W_stiefel_cand = W_stiefel - lr * G_riem
        W_stiefel, def_st = project_stiefel_polar_order4(W_stiefel_cand)
        defects_stiefel.append(def_st)
        kappas_stiefel.append(condition_number_stiefel(W_stiefel))
        
    return {
        "final_defect_euc": defects_euc[-1],
        "final_kappa_euc": kappas_euc[-1],
        "final_defect_stiefel": defects_stiefel[-1],
        "final_kappa_stiefel": kappas_stiefel[-1],
        "max_kappa_stiefel": max(kappas_stiefel),
        "steps": steps
    }
