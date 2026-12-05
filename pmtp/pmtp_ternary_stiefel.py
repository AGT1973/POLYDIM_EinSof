# ============================================================================
# PMTP HYBRID TERNARY {-1, 0, 1} -> STIEFEL St(k, D) WITH RANK GUARD
# Proyecto: PMTP (Polydim Memory Tensor Protocol) — Deep Council Fase 2 (Area 2)
# Autor: Ariel García Traba — Independent Research / EinsofOS
# Base Teórica: Ternary Algebra (Zenodo 24776315), Glimpse Edge Speculation
#               (arXiv:2611.39994 preprint), Teorema 35 Prop. 35.1 Anti-Polvo
# ============================================================================
"""
Frontera explícita entre inferencia/cómputo ternario {-1, 0, +1} en el borde
(sin multiplicaciones flotantes sobre pesos, con empaquetado sub-byte 2-bit)
y retracción polar FP64 certificada hacia la variedad de Stiefel St(k, D).

Invariante Anti-Colapso de Rango (Ciclo 3/4 + Teorema 35 Prop. 35.1):
- Las matrices ternarias discretas pueden perder rango o anular columnas antes
  de la retracción polar.
- Si min_j ||y_j||_2^2 <= norm_sq_tol o sigma_min / sigma_max <= cond_inv_tol
  o sigma_min <= rank_tol, el puente rechaza fail-closed (`REJECTED_RANK_COLLAPSE`)
  sin normalizar residuo IEEE-754 espurio.
"""

from dataclasses import dataclass
import math
from typing import Optional, Tuple
import numpy as np

from .pmtp_sota_operators import polar_retract_order4_np


_TRIT_TO_CODE = {-1: 0, 0: 1, 1: 2}
_CODE_TO_TRIT = np.array([-1, 0, 1, 127], dtype=np.int8)  # 3 = inválido (sentinel 127)


@dataclass(frozen=True)
class TernaryProjectionVerdict:
    admitted: bool
    W_stiefel: Optional[np.ndarray]
    stiefel_defect: float
    effective_rank: int
    expected_rank: int
    sigma_min: float
    sigma_max: float
    condition_number: float
    compression_ratio_vs_fp64: float
    status: str


def validate_ternary_matrix(W_tern: np.ndarray) -> np.ndarray:
    """Valida que todos los elementos pertenezcan estrictamente a {-1, 0, +1}."""
    arr = np.asarray(W_tern)
    if arr.ndim != 2 or arr.size == 0:
        raise ValueError(f"W_tern debe ser matriz 2D no vacía, recibido shape={arr.shape}")
    if np.issubdtype(arr.dtype, np.floating) and not np.all(np.isfinite(arr)):
        raise ValueError("W_tern contiene valores no finitos (NaN/Inf)")
    valid = (arr == -1) | (arr == 0) | (arr == 1)
    if not bool(np.all(valid)):
        raise ValueError("W_tern contiene elementos fuera de {-1, 0, +1}")
    return arr.astype(np.int8, copy=False)


def pack_ternary_2bit(W_tern: np.ndarray) -> Tuple[np.ndarray, Tuple[int, int]]:
    """
    Empaqueta una matriz ternaria {-1, 0, +1} a 2 bits por trit (4 trits por uint8).
    Codificación: -1 -> 0b00, 0 -> 0b01, +1 -> 0b10 (0b11 reservado/inválido).
    """
    arr = validate_ternary_matrix(W_tern)
    shape = (int(arr.shape[0]), int(arr.shape[1]))
    flat = arr.ravel()
    codes = np.empty_like(flat, dtype=np.uint8)
    codes[flat == -1] = 0
    codes[flat == 0] = 1
    codes[flat == 1] = 2

    pad = (-len(codes)) % 4
    if pad:
        codes = np.concatenate([codes, np.ones(pad, dtype=np.uint8)])  # padding con code=1 (0)
    quads = codes.reshape(-1, 4)
    packed = (
        quads[:, 0]
        | (quads[:, 1] << 2)
        | (quads[:, 2] << 4)
        | (quads[:, 3] << 6)
    ).astype(np.uint8)
    return packed, shape


def unpack_ternary_2bit(packed: np.ndarray, shape: Tuple[int, int]) -> np.ndarray:
    """Desempaqueta stream sub-byte 2-bit validando que no existan códigos corruptos (0b11)."""
    rows, cols = int(shape[0]), int(shape[1])
    if rows <= 0 or cols <= 0:
        raise ValueError(f"Shape inválido para unpack_ternary_2bit: {shape}")
    total = rows * cols
    p = np.asarray(packed, dtype=np.uint8).ravel()
    expected_bytes = (total + 3) // 4
    if len(p) != expected_bytes:
        raise ValueError(f"Longitud de buffer empaquetado inválida: {len(p)} != {expected_bytes}")

    c0 = p & 0x03
    c1 = (p >> 2) & 0x03
    c2 = (p >> 4) & 0x03
    c3 = (p >> 6) & 0x03
    codes = np.stack([c0, c1, c2, c3], axis=1).ravel()[:total]
    if bool(np.any(codes == 3)):
        raise ValueError("Corrupción sub-byte detectada: código ternario reservado 0b11")
    trits = _CODE_TO_TRIT[codes]
    return trits.reshape(rows, cols)


def quantize_to_ternary(W: np.ndarray, eps: float = 1e-12) -> Tuple[np.ndarray, float]:
    """
    Cuantización absmean estilo BitNet b1.58: W_tern = clip(round(W / (mean|W| + eps)), -1, 1).
    Retorna (W_tern int8, escala_absmean).
    """
    W_f = np.asarray(W, dtype=np.float64)
    if W_f.ndim != 2 or W_f.size == 0 or not np.all(np.isfinite(W_f)):
        raise ValueError("Matriz de entrada no finita o inválida para cuantización ternaria")
    scale = float(np.mean(np.abs(W_f)))
    denom = scale if scale > eps else eps
    q = np.clip(np.round(W_f / denom), -1.0, 1.0).astype(np.int8)
    return q, scale


def ternary_edge_matmul(X: np.ndarray, W_tern: np.ndarray) -> np.ndarray:
    """
    Multiplicación matricial libre de multiplicadores flotantes sobre pesos ternarios:
      Y[:, j] = sum_{i: W[i,j]==+1} X[:, i] - sum_{i: W[i,j]==-1} X[:, i]
    para X in R^{D x M}, W_tern in {-1, 0, +1}^{M x k} -> Y in R^{D x k}.
    """
    X_f = np.asarray(X, dtype=np.float64)
    W_t = validate_ternary_matrix(W_tern)
    if X_f.ndim != 2 or not np.all(np.isfinite(X_f)):
        raise ValueError("X debe ser matriz 2D finita")
    if X_f.shape[1] != W_t.shape[0]:
        raise ValueError(f"Dimensiones incompatibles: X={X_f.shape}, W_tern={W_t.shape}")

    D, _ = X_f.shape
    k = W_t.shape[1]
    Y = np.zeros((D, k), dtype=np.float64)
    for j in range(k):
        col = W_t[:, j]
        pos_idx = np.flatnonzero(col == 1)
        neg_idx = np.flatnonzero(col == -1)
        if pos_idx.size > 0:
            Y[:, j] += np.sum(X_f[:, pos_idx], axis=1)
        if neg_idx.size > 0:
            Y[:, j] -= np.sum(X_f[:, neg_idx], axis=1)
    return Y


class TernaryStiefelBridge:
    """
    Puente Híbrido Ternario {-1, 0, 1} -> St(k, D) con Guarda Explícita de Rango.
    """

    def __init__(
        self,
        rank_tol: float = 1e-10,
        cond_inv_tol: float = 1e-10,
        norm_sq_tol: float = 1e-26,
        stiefel_tol: float = 1e-14,
        polish_steps: int = 5,
    ) -> None:
        self.rank_tol = float(rank_tol)
        self.cond_inv_tol = float(cond_inv_tol)
        self.norm_sq_tol = float(norm_sq_tol)
        self.stiefel_tol = float(stiefel_tol)
        self.polish_steps = int(polish_steps)

    def project_to_stiefel(self, Y_edge: np.ndarray) -> TernaryProjectionVerdict:
        """
        Evalúa guarda de rango (Prop. 35.1 + SVD espectral) antes de cruzar la
        frontera hacia retracción polar FP64 en St(k, D).
        """
        Y = np.asarray(Y_edge, dtype=np.float64)
        if Y.ndim != 2 or Y.size == 0 or not np.all(np.isfinite(Y)):
            return TernaryProjectionVerdict(
                admitted=False,
                W_stiefel=None,
                stiefel_defect=float("inf"),
                effective_rank=0,
                expected_rank=0 if Y.ndim != 2 else int(Y.shape[1]),
                sigma_min=0.0,
                sigma_max=0.0,
                condition_number=float("inf"),
                compression_ratio_vs_fp64=32.0,
                status="REJECTED_NON_FINITE_OR_SHAPE",
            )

        D, k = int(Y.shape[0]), int(Y.shape[1])
        if D < k or k <= 0:
            return TernaryProjectionVerdict(
                admitted=False,
                W_stiefel=None,
                stiefel_defect=float("inf"),
                effective_rank=0,
                expected_rank=k,
                sigma_min=0.0,
                sigma_max=0.0,
                condition_number=float("inf"),
                compression_ratio_vs_fp64=32.0,
                status="REJECTED_INVALID_DIMENSIONS",
            )

        # Guarda anti-polvo IEEE-754 por columna (Prop. 35.1)
        col_norms_sq = np.sum(Y * Y, axis=0)
        if float(np.min(col_norms_sq)) <= self.norm_sq_tol:
            eff_r = int(np.sum(col_norms_sq > self.norm_sq_tol))
            return TernaryProjectionVerdict(
                admitted=False,
                W_stiefel=None,
                stiefel_defect=float("inf"),
                effective_rank=eff_r,
                expected_rank=k,
                sigma_min=0.0,
                sigma_max=float(math.sqrt(max(0.0, float(np.max(col_norms_sq))))),
                condition_number=float("inf"),
                compression_ratio_vs_fp64=32.0,
                status="REJECTED_RANK_COLLAPSE_ZERO_COL",
            )

        # Pre-escalado seguro contra overflow/underflow antes de SVD
        max_abs = float(np.max(np.abs(Y)))
        Y_scaled = Y / max_abs
        sv_scaled = np.linalg.svd(Y_scaled, compute_uv=False)
        sv = sv_scaled * max_abs
        sigma_max = float(sv[0])
        sigma_min = float(sv[-1])
        cond_inv = (sigma_min / sigma_max) if sigma_max > 0.0 else 0.0
        cond_num = (sigma_max / sigma_min) if sigma_min > 0.0 else float("inf")
        eff_rank = int(np.sum((sv > self.rank_tol) & ((sv / max(sigma_max, 1e-300)) > self.cond_inv_tol)))

        if sigma_min <= self.rank_tol or cond_inv <= self.cond_inv_tol or eff_rank < k:
            return TernaryProjectionVerdict(
                admitted=False,
                W_stiefel=None,
                stiefel_defect=float("inf"),
                effective_rank=eff_rank,
                expected_rank=k,
                sigma_min=sigma_min,
                sigma_max=sigma_max,
                condition_number=cond_num,
                compression_ratio_vs_fp64=32.0,
                status="REJECTED_RANK_COLLAPSE",
            )

        # Frontera explícita a retracción polar FP64 en St(k, D)
        W_stiefel = polar_retract_order4_np(Y_scaled, steps=self.polish_steps)
        gram = W_stiefel.T @ W_stiefel
        defect = float(np.max(np.abs(gram - np.eye(k, dtype=np.float64))))
        admitted = defect <= self.stiefel_tol
        return TernaryProjectionVerdict(
            admitted=admitted,
            W_stiefel=W_stiefel if admitted else None,
            stiefel_defect=defect,
            effective_rank=eff_rank,
            expected_rank=k,
            sigma_min=sigma_min,
            sigma_max=sigma_max,
            condition_number=cond_num,
            compression_ratio_vs_fp64=32.0,
            status="TERNARY_STIEFEL_CERTIFIED" if admitted else "REJECTED_STIEFEL_DEFECT",
        )

    def hybrid_forward(
        self,
        X: np.ndarray,
        W_tern: np.ndarray,
        use_2bit_roundtrip: bool = False,
    ) -> TernaryProjectionVerdict:
        """
        Ejecuta multiplicación ternaria libre de multiplicadores en el borde
        (opcionalmente vía empaquetado 2-bit sub-byte) y retracción Stiefel con guarda de rango.
        """
        W_checked = validate_ternary_matrix(W_tern)
        if use_2bit_roundtrip:
            packed, shape = pack_ternary_2bit(W_checked)
            W_checked = unpack_ternary_2bit(packed, shape)
        Y_edge = ternary_edge_matmul(X, W_checked)
        return self.project_to_stiefel(Y_edge)
