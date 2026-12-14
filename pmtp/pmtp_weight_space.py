# ============================================================================
# PMTP WEIGHT-SPACE PROGRAMMING DIRECTLY OVER .SAFETENSORS
# Proyecto: PMTP (Polydim Memory Tensor Protocol) — Deep Council Fase 3 (Area 5)
# Autor: Ariel García Traba — Independent Research / EinsofOS
# Base Teórica: Weight-Space Programming (Zenodo 24802013),
#               Stiefel Polar Retraction Order 4, Orthogonal Procrustes O(k)
# ============================================================================
"""
Operadores directos en espacio de pesos (Weight-Space Programming) sobre
archivos `.safetensors` sin deserialización pickle ni carga completa de runtime:
  - Inspección espectral & defecto Stiefel fail-closed
  - Proyección ortonormal directa a St(k, D) con guarda de rango
  - Fusión geodésica / Procrustes-aligned entre checkpoints `.safetensors`
  - Aritmética de vectores de tarea (task vectors) con re-proyección Stiefel
  - Steering de espacio nulo directo sobre matrices de pesos
"""

from dataclasses import dataclass
import math
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple, Union
import numpy as np

from .pmtp_procrustes import PmtpOrthogonalProcrustes
from .pmtp_security import assert_safe_checkpoint_path
from .pmtp_sota_operators import polar_retract_order4_np


def _require_safetensors():
    try:
        from safetensors.numpy import load_file, save_file
        return load_file, save_file
    except ImportError as exc:
        raise ImportError(
            "safetensors es obligatorio para SafetensorsWeightSpaceOps (pip install safetensors)"
        ) from exc


@dataclass(frozen=True)
class TensorWeightMetrics:
    name: str
    shape: Tuple[int, ...]
    dtype: str
    frobenius_norm: float
    stiefel_defect: Optional[float]


@dataclass(frozen=True)
class WeightSpaceReport:
    path: str
    num_tensors: int
    total_params: int
    max_stiefel_defect: float
    tensors: Tuple[TensorWeightMetrics, ...]


class SafetensorsWeightSpaceOps:
    """
    Motor de Weight-Space Programming fail-closed sobre `.safetensors`.
    """

    @staticmethod
    def load_safe_dict(path: Union[str, Path]) -> Dict[str, np.ndarray]:
        load_file, _ = _require_safetensors()
        safe_path = assert_safe_checkpoint_path(path)
        if not safe_path.exists():
            raise FileNotFoundError(f"Checkpoint .safetensors no encontrado: {safe_path}")
        tensors = load_file(str(safe_path))
        if not tensors:
            raise ValueError(f"Checkpoint .safetensors vacío: {safe_path}")
        for name, arr in tensors.items():
            if arr.size == 0:
                raise ValueError(f"Fail-closed: tensor '{name}' en {safe_path.name} está vacío (size=0)")
            if not bool(np.all(np.isfinite(arr))):
                raise ValueError(f"Fail-closed: tensor '{name}' en {safe_path.name} contiene NaN/Inf")
        return {k: np.array(v, copy=True) for k, v in tensors.items()}

    @staticmethod
    def save_safe_dict(
        tensors: Dict[str, np.ndarray],
        out_path: Union[str, Path],
        metadata: Optional[Dict[str, str]] = None,
    ) -> Path:
        _, save_file = _require_safetensors()
        safe_out = assert_safe_checkpoint_path(out_path)
        safe_out.parent.mkdir(parents=True, exist_ok=True)
        clean: Dict[str, np.ndarray] = {}
        for name, arr in tensors.items():
            np_arr = np.ascontiguousarray(arr)
            if not bool(np.all(np.isfinite(np_arr))):
                raise ValueError(f"Fail-closed: intento de escribir tensor no finito '{name}'")
            clean[name] = np_arr
        meta_str = {str(k): str(v) for k, v in (metadata or {}).items()}
        save_file(clean, str(safe_out), metadata=meta_str)
        return safe_out

    @classmethod
    def inspect_weight_space(cls, path: Union[str, Path]) -> WeightSpaceReport:
        tensors = cls.load_safe_dict(path)
        metrics: List[TensorWeightMetrics] = []
        total_params = 0
        max_defect = 0.0
        for name in sorted(tensors):
            arr = tensors[name]
            total_params += int(arr.size)
            frob = float(np.linalg.norm(arr.astype(np.float64)))
            defect: Optional[float] = None
            if arr.ndim == 2 and arr.shape[0] >= arr.shape[1] and arr.shape[1] > 0:
                arr64 = arr.astype(np.float64)
                k = arr64.shape[1]
                defect = float(np.max(np.abs((arr64.T @ arr64) - np.eye(k, dtype=np.float64))))
                max_defect = max(max_defect, defect)
            metrics.append(
                TensorWeightMetrics(
                    name=name,
                    shape=tuple(int(s) for s in arr.shape),
                    dtype=str(arr.dtype),
                    frobenius_norm=frob,
                    stiefel_defect=defect,
                )
            )
        return WeightSpaceReport(
            path=str(path),
            num_tensors=len(metrics),
            total_params=total_params,
            max_stiefel_defect=max_defect,
            tensors=tuple(metrics),
        )

    @staticmethod
    def _retract_with_rank_guard(W: np.ndarray, steps: int = 5, rank_tol: float = 1e-12) -> Tuple[np.ndarray, float]:
        raw = np.asarray(W)
        if raw.dtype.kind not in ("f", "i", "u"):
            raise ValueError(f"Fail-closed: dtype no numérico real para retracción St(k,D): {raw.dtype}")
        W64 = np.asarray(raw, dtype=np.float64)
        if W64.ndim != 2 or W64.shape[0] < W64.shape[1] or W64.shape[1] < 1:
            raise ValueError(f"Forma inválida para retracción St(k,D): {W64.shape}")
        if not bool(np.all(np.isfinite(W64))):
            raise ValueError("Fail-closed: entrada no finita (NaN/Inf) en _retract_with_rank_guard")
        if not math.isfinite(float(rank_tol)) or float(rank_tol) < 0.0:
            raise ValueError(f"rank_tol inválido: {rank_tol}")

        max_abs = float(np.max(np.abs(W64)))
        if max_abs <= 0.0 or not math.isfinite(max_abs):
            raise ValueError("Fail-closed: matriz nula o no finita en weight-space")
        W_normed = W64 / max_abs

        try:
            sv = np.linalg.svd(W_normed, compute_uv=False)
        except np.linalg.LinAlgError as exc:
            raise ValueError(f"Fail-closed: SVD no convergió en weight-space: {exc}") from exc
        if not bool(np.all(np.isfinite(sv))):
            raise ValueError("Fail-closed: valores singulares no finitos en weight-space")

        s_max = float(sv[0])
        s_min = float(sv[-1])
        eps64 = float(np.finfo(np.float64).eps)
        rel_cutoff = max(float(rank_tol), max(W64.shape) * eps64) * s_max
        if s_max <= 0.0 or s_min <= rel_cutoff:
            raise ValueError(
                f"Fail-closed: colapso de rango en weight-space "
                f"(sigma_min={s_min * max_abs:.3e}, sigma_max={s_max * max_abs:.3e})"
            )

        Q = polar_retract_order4_np(W_normed, steps=steps)
        eye_k = np.eye(Q.shape[1], dtype=np.float64)
        defect = float(np.max(np.abs((Q.T @ Q) - eye_k)))
        if not math.isfinite(defect) or defect > 1e-11:
            Qm, Rm = np.linalg.qr(W_normed, mode="reduced")
            Ur, _, Vtr = np.linalg.svd(Rm, full_matrices=False)
            Q = Qm @ (Ur @ Vtr)
            defect = float(np.max(np.abs((Q.T @ Q) - eye_k)))
        if not math.isfinite(defect):
            raise ValueError("Fail-closed: defecto Stiefel no finito tras retracción")
        return Q, defect

    @classmethod
    def project_stiefel_weights(
        cls,
        path: Union[str, Path],
        out_path: Union[str, Path],
        keys: Optional[Sequence[str]] = None,
        steps: int = 5,
        rank_tol: float = 1e-12,
        preserve_dtype: bool = False,
    ) -> Dict[str, Any]:
        """Proyecta matrices 2D (D >= k) de un `.safetensors` a St(k, D) con guarda de rango."""
        tensors = cls.load_safe_dict(path)
        target_keys = list(keys) if keys is not None else [
            k for k, v in tensors.items()
            if v.ndim == 2 and v.shape[0] >= v.shape[1] and np.issubdtype(v.dtype, np.floating)
        ]
        if not target_keys:
            raise ValueError("No hay tensores 2D flotantes (D >= k) elegibles para proyección Stiefel")

        defects: Dict[str, float] = {}
        defects_fp64: Dict[str, float] = {}
        for k in target_keys:
            if k not in tensors:
                raise KeyError(f"Clave '{k}' no encontrada en {path}")
            orig_dtype = tensors[k].dtype
            if preserve_dtype and not np.issubdtype(orig_dtype, np.floating):
                raise ValueError(
                    f"Fail-closed: preserve_dtype=True requiere dtype flotante para '{k}', recibido {orig_dtype}"
                )
            Q, defect_fp64 = cls._retract_with_rank_guard(tensors[k], steps=steps, rank_tol=rank_tol)
            defects_fp64[k] = defect_fp64
            stored = Q.astype(orig_dtype) if preserve_dtype else Q
            if not bool(np.all(np.isfinite(stored))):
                raise ValueError(f"Fail-closed: conversión a {orig_dtype} produjo NaN/Inf en '{k}'")
            tensors[k] = stored
            if preserve_dtype and orig_dtype != np.float64:
                s64 = stored.astype(np.float64)
                defects[k] = float(np.max(np.abs((s64.T @ s64) - np.eye(Q.shape[1], dtype=np.float64))))
            else:
                defects[k] = defect_fp64

        max_defect = max(defects.values())
        max_defect_fp64 = max(defects_fp64.values())
        saved = cls.save_safe_dict(
            tensors,
            out_path,
            metadata={
                "pmtp_weight_space": "stiefel_projected",
                "max_stiefel_defect": f"{max_defect:.3e}",
                "max_stiefel_defect_fp64": f"{max_defect_fp64:.3e}",
            },
        )
        return {
            "out_path": str(saved),
            "projected_keys": target_keys,
            "defects": defects,
            "defects_fp64": defects_fp64,
            "max_defect": max_defect,
            "max_defect_fp64": max_defect_fp64,
        }

    @classmethod
    def geodesic_stiefel_blend(
        cls,
        path_a: Union[str, Path],
        path_b: Union[str, Path],
        out_path: Union[str, Path],
        t: float = 0.5,
        stiefel_keys: Optional[Sequence[str]] = None,
        align_procrustes: bool = True,
        steps: int = 5,
    ) -> Dict[str, Any]:
        """
        Fusión geodésica directa sobre `.safetensors`:
        - Para `stiefel_keys` (o matrices 2D D>=k), alinea gauge O(k) por Procrustes
          (cuando `align_procrustes=True`), interpola y retracta a St(k, D).
        """
        if not (0.0 <= t <= 1.0) or not math.isfinite(t):
            raise ValueError(f"Parámetro t debe estar en [0, 1], recibido {t}")
        ta = cls.load_safe_dict(path_a)
        tb = cls.load_safe_dict(path_b)
        if set(ta.keys()) != set(tb.keys()):
            raise ValueError("Los checkpoints .safetensors tienen distinto conjunto de claves")

        st_set = set(stiefel_keys) if stiefel_keys is not None else {
            k for k, v in ta.items() if v.ndim == 2 and v.shape[0] >= v.shape[1]
        }

        out: Dict[str, np.ndarray] = {}
        defects: Dict[str, float] = {}
        for k in sorted(ta.keys()):
            a, b = ta[k], tb[k]
            if a.shape != b.shape:
                raise ValueError(f"Shape mismatch en '{k}': {a.shape} vs {b.shape}")
            a64, b64 = a.astype(np.float64), b.astype(np.float64)
            if k in st_set:
                if align_procrustes:
                    # Alinea b64 hacia a64 en la órbita derecha O(r): W_b' = W_b R
                    R, _, _ = PmtpOrthogonalProcrustes.align_spaces(b64, a64)
                    b_aligned = b64 @ R
                else:
                    b_aligned = b64
                blended = (1.0 - float(t)) * a64 + float(t) * b_aligned
                Q, defect = cls._retract_with_rank_guard(blended, steps=steps)
                out[k] = Q
                defects[k] = defect
            else:
                out[k] = ((1.0 - float(t)) * a64 + float(t) * b64).astype(a.dtype)

        max_defect = max(defects.values()) if defects else 0.0
        saved = cls.save_safe_dict(
            out,
            out_path,
            metadata={"pmtp_weight_space": "geodesic_stiefel_blend", "t": str(t), "max_stiefel_defect": f"{max_defect:.3e}"},
        )
        return {"out_path": str(saved), "stiefel_keys": sorted(st_set), "defects": defects, "max_defect": max_defect}

    @classmethod
    def task_vector_arithmetic(
        cls,
        base_path: Union[str, Path],
        tuned_paths: Sequence[Union[str, Path]],
        alphas: Sequence[float],
        out_path: Union[str, Path],
        retract_keys: Optional[Sequence[str]] = None,
        steps: int = 5,
    ) -> Dict[str, Any]:
        """Aritmética de task vectors Delta_i = W_tuned_i - W_base con re-proyección Stiefel."""
        if len(tuned_paths) != len(alphas) or not tuned_paths:
            raise ValueError("tuned_paths y alphas deben ser no vacíos y de igual longitud")
        for alpha in alphas:
            if not math.isfinite(float(alpha)):
                raise ValueError(f"Fail-closed: alpha no finito en task_vector_arithmetic: {alpha}")
        base = cls.load_safe_dict(base_path)
        models = [cls.load_safe_dict(p) for p in tuned_paths]
        for m in models:
            if set(m.keys()) != set(base.keys()):
                raise ValueError("Claves incompatibles entre modelo base y tuned")

        retract_set = set(retract_keys) if retract_keys is not None else set()
        for rk in retract_set:
            if rk not in base:
                raise KeyError(f"Clave retract_keys '{rk}' no existe en base")

        out: Dict[str, np.ndarray] = {}
        defects: Dict[str, float] = {}
        for k in sorted(base.keys()):
            acc = base[k].astype(np.float64).copy()
            for m, alpha in zip(models, alphas):
                if m[k].shape != base[k].shape:
                    raise ValueError(f"Shape mismatch en '{k}'")
                acc += float(alpha) * (m[k].astype(np.float64) - base[k].astype(np.float64))
            if k in retract_set:
                Q, defect = cls._retract_with_rank_guard(acc, steps=steps)
                out[k] = Q
                defects[k] = defect
            else:
                out[k] = acc.astype(base[k].dtype)

        max_defect = max(defects.values()) if defects else 0.0
        saved = cls.save_safe_dict(
            out,
            out_path,
            metadata={"pmtp_weight_space": "task_vector_arithmetic", "max_stiefel_defect": f"{max_defect:.3e}"},
        )
        return {"out_path": str(saved), "retracted_keys": sorted(retract_set), "defects": defects, "max_defect": max_defect}

    @classmethod
    def apply_nullspace_steer(
        cls,
        path: Union[str, Path],
        out_path: Union[str, Path],
        key: str,
        steer_vec: np.ndarray,
        v_base: Optional[np.ndarray] = None,
        alpha: float = 0.1,
        steps: int = 5,
    ) -> Dict[str, Any]:
        """
        Aplica weight steering ortogonal (espacio nulo de V_base) directo sobre `key`
        en un archivo `.safetensors` y retracta a St(k, D).
        """
        if not math.isfinite(float(alpha)):
            raise ValueError(f"Fail-closed: alpha no finito en apply_nullspace_steer: {alpha}")
        tensors = cls.load_safe_dict(path)
        if key not in tensors:
            raise KeyError(f"Clave '{key}' no encontrada en {path}")
        W = tensors[key].astype(np.float64)
        if W.ndim != 2 or W.shape[0] < W.shape[1]:
            raise ValueError(f"Matriz '{key}' inválida para steering Stiefel: {W.shape}")
        D, k = W.shape

        vs = np.asarray(steer_vec, dtype=np.float64).reshape(-1, 1)
        if vs.shape[0] != D or not bool(np.all(np.isfinite(vs))):
            raise ValueError(f"steer_vec debe ser finito de longitud {D}")
        vs_norm = float(np.linalg.norm(vs))
        if vs_norm <= 1e-15:
            raise ValueError("Fail-closed: steer_vec nulo")
        vs = vs / vs_norm

        if v_base is not None:
            Vb = np.asarray(v_base, dtype=np.float64)
            if Vb.ndim != 2 or Vb.shape[0] != D or not bool(np.all(np.isfinite(Vb))):
                raise ValueError(f"v_base inválido: esperado ({D}, r)")
            Qb, _ = cls._retract_with_rank_guard(Vb, steps=steps)
            v_eff = vs - Qb @ (Qb.T @ vs)
            leak = float(np.linalg.norm(v_eff.T @ Qb))
        else:
            v_eff = vs
            leak = 0.0

        eff_norm = float(np.linalg.norm(v_eff))
        if eff_norm <= 1e-15:
            raise ValueError("Fail-closed: steer_vec contenido enteramente en span(v_base)")
        v_eff = v_eff / eff_norm

        u_target = np.ones((1, k), dtype=np.float64) / math.sqrt(k)
        W_cand = W + float(alpha) * (v_eff @ u_target)
        W_steered, defect = cls._retract_with_rank_guard(W_cand, steps=steps)
        tensors[key] = W_steered

        saved = cls.save_safe_dict(
            tensors,
            out_path,
            metadata={"pmtp_weight_space": "nullspace_steer", "stiefel_defect": f"{defect:.3e}"},
        )
        return {
            "out_path": str(saved),
            "key": key,
            "stiefel_defect": defect,
            "base_subspace_leak": leak,
        }

    @classmethod
    def consolidate_orthogonal_lora_adapters(
        cls,
        adapter_deltas: list,
        energy_tol: float = 1e-7,
    ) -> Dict[str, Any]:
        """
        Consolidación continua de subespacios LoRA ortogonales (COLORS arXiv:2612.17876v1 +
        Joint Null-Space Projection arXiv:2611.17103v1 + Audit Before You Merge arXiv:2611.10684v2).

        Dado un conjunto ordenado de actualizaciones [DeltaW_1, ..., DeltaW_m] en R^{D_out x D_in}
        (o tuplas (B_i, A_i) con DeltaW_i = B_i @ A_i), construye bases ortonormales
        U_i in St(r_i, D_out) mutuamente ortogonales (U_i^T U_j = 0 para i != j) proyectando cada
        nuevo adaptador al espacio nulo izquierdo acumulado Pi_{ker(U_bank^T)} antes de retraer
        con orden 4 en Stiefel. Garantiza interferencia cruzada nula al fusionar adaptadores.
        """
        if not adapter_deltas:
            raise ValueError("Fail-closed: lista de adaptadores vacía.")

        parsed_deltas = []
        ref_shape = None
        for idx, item in enumerate(adapter_deltas):
            if isinstance(item, (tuple, list)) and len(item) == 2:
                B = np.asarray(item[0], dtype=np.float64)
                A = np.asarray(item[1], dtype=np.float64)
                if B.ndim != 2 or A.ndim != 2 or B.shape[1] != A.shape[0]:
                    raise ValueError(f"Dimensiones LoRA (B, A) incompatibles en índice {idx}: {B.shape}, {A.shape}")
                dW = B @ A
            else:
                dW = np.asarray(item, dtype=np.float64)
            if dW.ndim != 2 or not bool(np.all(np.isfinite(dW))):
                raise ValueError(f"Fail-closed: DeltaW inválido o no finito en índice {idx}")
            if ref_shape is None:
                ref_shape = dW.shape
            elif dW.shape != ref_shape:
                raise ValueError(f"Formas heterogéneas entre adaptadores: {dW.shape} != {ref_shape}")
            parsed_deltas.append(dW)

        d_out, d_in = ref_shape
        u_bank = np.zeros((d_out, 0), dtype=np.float64)
        b_factors = []
        a_factors = []
        adapter_reports = []
        max_stiefel_defect = 0.0

        for idx, dW in enumerate(parsed_deltas):
            raw_norm = float(np.linalg.norm(dW, ord="fro"))
            if u_bank.shape[1] > 0:
                # Proyección doble (Modified Gram-Schmidt en bloque) sobre ker(U_bank^T)
                dW_proj = dW - u_bank @ (u_bank.T @ dW)
                dW_proj = dW_proj - u_bank @ (u_bank.T @ dW_proj)
            else:
                dW_proj = dW.copy()

            U, S, Vt = np.linalg.svd(dW_proj, full_matrices=False)
            max_cap = d_out - u_bank.shape[1]
            if S.size == 0 or max_cap <= 0 or float(S[0]) <= energy_tol:
                adapter_reports.append({
                    "adapter_index": idx,
                    "kept_rank": 0,
                    "retained_energy_ratio": 0.0,
                    "stiefel_defect": 0.0,
                })
                continue

            cutoff = max(float(energy_tol) * float(S[0]), float(np.finfo(np.float64).eps) * max(d_out, d_in) * float(S[0]))
            r_keep = int(min(max_cap, int(np.sum(S > cutoff))))
            if r_keep == 0:
                adapter_reports.append({
                    "adapter_index": idx,
                    "kept_rank": 0,
                    "retained_energy_ratio": 0.0,
                    "stiefel_defect": 0.0,
                })
                continue

            U_new, defect_i = cls._retract_with_rank_guard(U[:, :r_keep])
            if u_bank.shape[1] > 0:
                # Re-ortogonalizar contra banco acumulado y retraer polar orden 4
                U_new = U_new - u_bank @ (u_bank.T @ U_new)
                U_new, defect_i = cls._retract_with_rank_guard(U_new)

            defect_i = float(np.max(np.abs(U_new.T @ U_new - np.eye(r_keep, dtype=np.float64))))
            max_stiefel_defect = max(max_stiefel_defect, defect_i)

            # Factor A_new absorbe la proyección exacta sobre U_new^T * dW_proj
            A_new = U_new.T @ dW_proj
            retained_norm = float(np.linalg.norm(U_new @ A_new, ord="fro"))
            retained_ratio = (retained_norm * retained_norm) / max(raw_norm * raw_norm, 1e-30)

            b_factors.append(U_new)
            a_factors.append(A_new)
            u_bank = np.hstack([u_bank, U_new])
            adapter_reports.append({
                "adapter_index": idx,
                "kept_rank": r_keep,
                "retained_energy_ratio": float(min(1.0, retained_ratio)),
                "stiefel_defect": defect_i,
            })

        total_rank = int(u_bank.shape[1])
        if total_rank > 0:
            gram_global = u_bank.T @ u_bank
            global_defect = float(np.max(np.abs(gram_global - np.eye(total_rank, dtype=np.float64))))
            # Máxima interferencia cruzada entre bloques distintos
            cross_mask = np.ones((total_rank, total_rank), dtype=bool)
            offset = 0
            for B_blk in b_factors:
                r_b = B_blk.shape[1]
                cross_mask[offset : offset + r_b, offset : offset + r_b] = False
                offset += r_b
            max_cross_interference = float(np.max(np.abs(gram_global[cross_mask]))) if np.any(cross_mask) else 0.0
            merged_delta = sum((B_i @ A_i for B_i, A_i in zip(b_factors, a_factors)), np.zeros((d_out, d_in), dtype=np.float64))
        else:
            global_defect = 0.0
            max_cross_interference = 0.0
            merged_delta = np.zeros((d_out, d_in), dtype=np.float64)

        return {
            "total_consolidated_rank": total_rank,
            "global_stiefel_defect": global_defect,
            "max_cross_subspace_interference": max_cross_interference,
            "max_block_stiefel_defect": max_stiefel_defect,
            "orthogonal_b_factors": b_factors,
            "projected_a_factors": a_factors,
            "merged_delta": merged_delta,
            "adapter_reports": adapter_reports,
        }
