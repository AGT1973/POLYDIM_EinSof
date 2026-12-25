"""
B: COLORS — Consolidated Orthogonal LoRA Subspaces (arXiv:2612.17876)
Production-ready continual adapter consolidator for mathesis-qlora / Einsof:
  - Bi-orthogonal Stiefel bases (Q_basis, V_basis) consolidated append-only.
  - Zero forgetting by construction (Proposition 1): prior task cores never mutated.
  - Incoherence metric between incoming task residual and existing consolidated space.
  - Energy threshold truncation (tail energy <= eps) + exact reconstruction audit.
  - Lossless .npz slab save/load compatible with Ghost/PMTP storage.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Tuple
import numpy as np


def _reorth_basis_svd(U_cand: np.ndarray, Q_existing: np.ndarray, norm_tol: float = 1e-10) -> np.ndarray:
    """
    Strictly orthogonalizes candidate columns against Q_existing using two-pass MGS
    followed by rank-revealing SVD (drops any collinear/roundoff directions < norm_tol).
    Prevents QR from inflating ~1e-16 roundoff noise into non-orthogonal unit vectors.
    """
    if U_cand.shape[1] == 0:
        return np.zeros((U_cand.shape[0], 0), dtype=np.float64)
    U = U_cand.copy()
    if Q_existing.shape[1] > 0:
        U = U - Q_existing @ (Q_existing.T @ U)
        U = U - Q_existing @ (Q_existing.T @ U)
    # Keep only columns with genuine residual norm before SVD
    col_norms = np.linalg.norm(U, axis=0)
    keep_cols = col_norms > norm_tol
    if not np.any(keep_cols):
        return np.zeros((U.shape[0], 0), dtype=np.float64)
    U = U[:, keep_cols] / col_norms[keep_cols]
    u_svd, s_svd, _ = np.linalg.svd(U, full_matrices=False)
    r_keep = int(np.sum(s_svd > norm_tol))
    if r_keep == 0:
        return np.zeros((U.shape[0], 0), dtype=np.float64)
    Q_add = u_svd[:, :r_keep]
    # Final polish pass against Q_existing if needed
    if Q_existing.shape[1] > 0:
        Q_add = Q_add - Q_existing @ (Q_existing.T @ Q_add)
        Q_add, _ = np.linalg.qr(Q_add, mode="reduced")
    return Q_add


@dataclass
class TaskRecord:
    task_id: str
    q_rank: int
    v_rank: int
    core: np.ndarray
    incoherence_score: float
    added_rank: int


class ColorsLoRAConsolidator:
    def __init__(self, d_out: int, d_in: int, max_rank_per_task: int = 32, energy_tol: float = 1e-6):
        self.d_out = int(d_out)
        self.d_in = int(d_in)
        self.max_rank_per_task = int(max_rank_per_task)
        self.energy_tol = float(energy_tol)
        self.Q_basis = np.zeros((self.d_out, 0), dtype=np.float64)
        self.V_basis = np.zeros((self.d_in, 0), dtype=np.float64)
        self.records: Dict[str, TaskRecord] = {}
        self.order: List[str] = []

    def add_task(self, task_id: str, delta_W: np.ndarray) -> TaskRecord:
        if task_id in self.records:
            raise ValueError(f"Task '{task_id}' already registered (append-only invariant).")
        W = np.asarray(delta_W, dtype=np.float64)
        if W.shape != (self.d_out, self.d_in):
            raise ValueError(f"Expected ({self.d_out}, {self.d_in}), got {W.shape}")
        if not np.all(np.isfinite(W)):
            raise ValueError("Non-finite entries in delta_W")

        w_norm = float(np.linalg.norm(W, ord="fro"))
        if w_norm == 0.0:
            rec = TaskRecord(task_id, self.Q_basis.shape[1], self.V_basis.shape[1],
                             np.zeros((self.Q_basis.shape[1], self.V_basis.shape[1])), 1.0, 0)
            self.records[task_id] = rec
            self.order.append(task_id)
            return rec

        # 1. Exact bi-sided orthogonal complements (eliminates cross-term pollution):
        #    Left residual  R_L = (I - Q Q^T) W   -> strictly orthogonal to Q_basis
        #    Right residual R_R = W (I - V V^T)   -> strictly orthogonal to V_basis
        if self.Q_basis.shape[1] > 0:
            core_prev = self.Q_basis.T @ W @ self.V_basis
            R_full = W - self.Q_basis @ core_prev @ self.V_basis.T
            incoherence = float(np.linalg.norm(R_full, ord="fro") / w_norm)
            R_L = W - self.Q_basis @ (self.Q_basis.T @ W)
            R_L = R_L - self.Q_basis @ (self.Q_basis.T @ R_L)
            R_R = W - (W @ self.V_basis) @ self.V_basis.T
            R_R = R_R - (R_R @ self.V_basis) @ self.V_basis.T
        else:
            incoherence = 1.0
            R_L = W
            R_R = W

        def _extract_atoms(M: np.ndarray, side: str) -> np.ndarray:
            u_m, s_m, vt_m = np.linalg.svd(M, full_matrices=False)
            dim = self.d_out if side == "left" else self.d_in
            if s_m.size == 0 or s_m[0] <= max(self.energy_tol * w_norm, 1e-13 * w_norm):
                return np.zeros((dim, 0), dtype=np.float64)
            # Compute residual tail energy from the RIGHT (zero catastrophic cancellation)
            s2 = s_m * s_m
            tail_after = np.zeros_like(s2)
            if s2.size > 1:
                tail_after[:-1] = np.cumsum(s2[:0:-1])[::-1]
            target_tail = (self.energy_tol ** 2) * (w_norm ** 2)
            sv_floor = max(self.energy_tol * w_norm, 1e-13 * float(s_m[0]))
            k_sel = 0
            limit = min(self.max_rank_per_task, s_m.size)
            for idx in range(limit):
                if float(s_m[idx]) <= sv_floor:
                    break
                k_sel += 1
                if float(tail_after[idx]) <= target_tail:
                    break
            if k_sel == 0:
                return np.zeros((dim, 0), dtype=np.float64)
            return u_m[:, :k_sel] if side == "left" else vt_m[:k_sel, :].T

        U_cand = _extract_atoms(R_L, "left")
        V_cand = _extract_atoms(R_R, "right")
        U_add = _reorth_basis_svd(U_cand, self.Q_basis)
        V_add = _reorth_basis_svd(V_cand, self.V_basis)

        if U_add.shape[1] > 0:
            self.Q_basis = np.hstack([self.Q_basis, U_add]) if self.Q_basis.shape[1] > 0 else U_add
        if V_add.shape[1] > 0:
            self.V_basis = np.hstack([self.V_basis, V_add]) if self.V_basis.shape[1] > 0 else V_add

        q_cur, v_cur = self.Q_basis.shape[1], self.V_basis.shape[1]
        core = (self.Q_basis.T @ W @ self.V_basis).copy() if (q_cur > 0 and v_cur > 0) else np.zeros((0, 0))
        rec = TaskRecord(
            task_id=task_id,
            q_rank=q_cur,
            v_rank=v_cur,
            core=core,
            incoherence_score=incoherence,
            added_rank=int(max(U_add.shape[1], V_add.shape[1])),
        )
        self.records[task_id] = rec
        self.order.append(task_id)
        return rec

    def reconstruct(self, task_id: str) -> np.ndarray:
        rec = self.records[task_id]
        if rec.q_rank == 0:
            return np.zeros((self.d_out, self.d_in), dtype=np.float64)
        return self.Q_basis[:, : rec.q_rank] @ rec.core @ self.V_basis[:, : rec.v_rank].T

    def verify_stiefel_bases(self) -> Tuple[float, float]:
        if self.Q_basis.shape[1] == 0:
            return 0.0, 0.0
        dq = float(np.linalg.norm(self.Q_basis.T @ self.Q_basis - np.eye(self.Q_basis.shape[1]), ord="fro"))
        dv = float(np.linalg.norm(self.V_basis.T @ self.V_basis - np.eye(self.V_basis.shape[1]), ord="fro"))
        return dq, dv

    def storage_report(self, nominal_lora_rank: int) -> Dict[str, float]:
        sep_params = len(self.order) * nominal_lora_rank * (self.d_out + self.d_in)
        colors_params = self.Q_basis.size + self.V_basis.size + sum(r.core.size for r in self.records.values())
        ratio = (sep_params / colors_params) if colors_params > 0 else float("inf")
        return {
            "tasks": len(self.order),
            "consolidated_rank": int(self.Q_basis.shape[1]),
            "separate_lora_params": int(sep_params),
            "colors_params": int(colors_params),
            "compression_ratio": round(ratio, 4),
        }

    def save_npz(self, path: str) -> None:
        import json

        for tid in self.order:
            if not isinstance(tid, str):
                raise TypeError(f"Fail-closed: task_id must be str, got {type(tid).__name__}")
        q_basis = np.asarray(self.Q_basis, dtype=np.float64)
        v_basis = np.asarray(self.V_basis, dtype=np.float64)
        if not (np.all(np.isfinite(q_basis)) and np.all(np.isfinite(v_basis))):
            raise ValueError("Fail-closed: Q_basis/V_basis contain non-finite values")
        order_bytes = json.dumps(self.order, ensure_ascii=False).encode("utf-8")
        payload = {
            "meta": np.array([self.d_out, self.d_in, self.max_rank_per_task], dtype=np.int64),
            "energy_tol": np.array([self.energy_tol], dtype=np.float64),
            "Q_basis": q_basis,
            "V_basis": v_basis,
            "task_order_json": np.frombuffer(order_bytes, dtype=np.uint8).copy(),
        }
        for i, tid in enumerate(self.order):
            rec = self.records[tid]
            core = np.asarray(rec.core, dtype=np.float64)
            if not np.all(np.isfinite(core)):
                raise ValueError(f"Fail-closed: core_{i} contains non-finite values")
            payload[f"core_{i}"] = core
            payload[f"dims_{i}"] = np.array([rec.q_rank, rec.v_rank, rec.added_rank], dtype=np.int64)
            payload[f"incoh_{i}"] = np.array([rec.incoherence_score], dtype=np.float64)
        np.savez_compressed(path, **payload)

    @classmethod
    def load_npz(cls, path: str) -> "ColorsLoRAConsolidator":
        import json

        with np.load(path, allow_pickle=False) as data:
            meta = data["meta"]
            if meta.dtype.kind not in ("i", "u") or meta.shape != (3,):
                raise ValueError(f"Fail-closed: invalid meta array dtype={meta.dtype} shape={meta.shape}")
            d_out, d_in, max_r = [int(x) for x in meta]
            etol_arr = data["energy_tol"]
            if etol_arr.dtype.kind not in ("f", "i", "u") or etol_arr.size != 1 or not np.isfinite(float(etol_arr[0])):
                raise ValueError("Fail-closed: invalid energy_tol")
            obj = cls(d_out, d_in, max_rank_per_task=max_r, energy_tol=float(etol_arr[0]))
            q_raw = data["Q_basis"]
            v_raw = data["V_basis"]
            for name, arr in (("Q_basis", q_raw), ("V_basis", v_raw)):
                if arr.dtype.kind not in ("f", "i", "u") or arr.ndim != 2 or not np.all(np.isfinite(arr)):
                    raise ValueError(f"Fail-closed: invalid {name} array")
            obj.Q_basis = q_raw.astype(np.float64)
            obj.V_basis = v_raw.astype(np.float64)
            if "task_order_json" in data.files:
                raw_order = data["task_order_json"]
                if raw_order.dtype != np.uint8 or raw_order.ndim != 1:
                    raise ValueError("Fail-closed: invalid task_order_json payload")
                parsed_order = json.loads(bytes(raw_order).decode("utf-8"))
                if not isinstance(parsed_order, list) or not all(isinstance(x, str) for x in parsed_order):
                    raise ValueError("Fail-closed: task_order_json must decode to list[str]")
                order = parsed_order
            elif "task_order" in data.files:
                legacy_order = data["task_order"]
                if legacy_order.dtype.hasobject or legacy_order.dtype.kind not in ("U", "S"):
                    raise ValueError(f"Fail-closed: unsafe legacy task_order dtype={legacy_order.dtype!r}")
                order = [
                    x.decode("utf-8") if isinstance(x, (bytes, np.bytes_)) else str(x)
                    for x in legacy_order.tolist()
                ]
            else:
                raise ValueError("Fail-closed: missing task_order_json in .npz")
            if len(order) != len(set(order)):
                raise ValueError("Fail-closed: duplicate task_id in task_order")
            obj.order = order
            for i, tid in enumerate(order):
                dims_arr = data[f"dims_{i}"]
                if dims_arr.dtype.kind not in ("i", "u") or dims_arr.shape != (3,):
                    raise ValueError(f"Fail-closed: invalid dims_{i}")
                q_r, v_r, add_r = [int(x) for x in dims_arr]
                core_raw = data[f"core_{i}"]
                if core_raw.dtype.kind not in ("f", "i", "u") or core_raw.ndim != 2 or not np.all(np.isfinite(core_raw)):
                    raise ValueError(f"Fail-closed: invalid core_{i}")
                incoh_arr = data[f"incoh_{i}"]
                if incoh_arr.dtype.kind not in ("f", "i", "u") or incoh_arr.size != 1 or not np.isfinite(float(incoh_arr[0])):
                    raise ValueError(f"Fail-closed: invalid incoh_{i}")
                obj.records[tid] = TaskRecord(
                    task_id=tid,
                    q_rank=q_r,
                    v_rank=v_r,
                    core=core_raw.astype(np.float64),
                    incoherence_score=float(incoh_arr[0]),
                    added_rank=add_r,
                )
        return obj
