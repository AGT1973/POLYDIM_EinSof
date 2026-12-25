"""
E: Stiefel-Projected 4D Tucker Fast-Weight Memory (arXiv:2611.36196v1)
Verifies the EXACT mathematical theorems AND exposes the honest scaling trap:
  - Theorem 1 (Zero-SVD Isomorphism): projecting outer-product updates
      T_t = T_{t-1} + v_t (x) k_t (x) k_t (x) k_t
    through orthonormal Stiefel frames U_v in St(r_v, D), U_k in St(r_k, D)
    maps EXACTLY into core C_t = C_{t-1} + (U_v^T v_t) (x) (U_k^T k_t)^{x3}
    with ZERO SVD truncation error inside the projected subspace.
  - Theorem 2 (Dual-Form Cubic Kernel): readout matches
      sum_{i<=t} v_hat_i * (q_hat^T k_hat_i)^3
    identically to FP64 precision.
  - Exact Subspace Unlearning: projecting a forbidden key subspace P_perp = I - u_bad u_bad^T
    on the key modes erases the target association completely while preserving orthogonal keys.
  - HONEST MEMORY AUDIT (anti-hallucination): exposes exact float count r_v * r_k^3 vs 2D r_v * r_k
    so nobody claims "free O(1) memory" at large r_k!
"""
from __future__ import annotations

import math
from typing import Dict
import numpy as np


def _stiefel_frame(D: int, r: int, rng: np.random.Generator) -> np.ndarray:
    Q, _ = np.linalg.qr(rng.standard_normal((D, r)), mode="reduced")
    return Q.astype(np.float64)


class StiefelTucker4DMemory:
    def __init__(self, d_model: int, r_v: int, r_k: int, seed: int = 42):
        if r_v > d_model or r_k > d_model or r_v <= 0 or r_k <= 0:
            raise ValueError(f"Invalid ranks r_v={r_v}, r_k={r_k} for d_model={d_model}")
        self.d_model = int(d_model)
        self.r_v = int(r_v)
        self.r_k = int(r_k)
        # Hard guard against accidental O(r_k^3) RAM explosion
        core_elems = self.r_v * (self.r_k ** 3)
        if core_elems > 8_000_000:
            raise MemoryError(f"4D Tucker core too large ({core_elems} float64 elements > 8M cap)")
        rng = np.random.default_rng(seed)
        self.U_v = _stiefel_frame(self.d_model, self.r_v, rng)
        self.U_k = _stiefel_frame(self.d_model, self.r_k, rng)
        self.core = np.zeros((self.r_v, self.r_k, self.r_k, self.r_k), dtype=np.float64)

    def write(self, key: np.ndarray, val: np.ndarray) -> None:
        k = np.asarray(key, dtype=np.float64)
        v = np.asarray(val, dtype=np.float64)
        if not (np.all(np.isfinite(k)) and np.all(np.isfinite(v))):
            raise ValueError("Non-finite key/val")
        kh = self.U_k.T @ k
        vh = self.U_v.T @ v
        # Outer product v_hat (x) k_hat (x) k_hat (x) k_hat (Zero-SVD exact insert!)
        self.core += np.einsum("a,b,c,d->abcd", vh, kh, kh, kh, optimize=True)

    def read(self, query: np.ndarray) -> np.ndarray:
        q = np.asarray(query, dtype=np.float64)
        if not np.all(np.isfinite(q)):
            raise ValueError("Non-finite query")
        qh = self.U_k.T @ q
        vh = np.einsum("abcd,b,c,d->a", self.core, qh, qh, qh, optimize=True)
        return self.U_v @ vh

    def unlearn_key_direction(self, u_bad: np.ndarray) -> None:
        """Exact orthogonal projection (I - u u^T) applied along all 3 key modes in latent space."""
        uh = self.U_k.T @ np.asarray(u_bad, dtype=np.float64)
        n = float(np.linalg.norm(uh))
        if n <= 1e-15:
            return
        uh = uh / n
        P = np.eye(self.r_k, dtype=np.float64) - np.outer(uh, uh)
        c = np.einsum("abce,ed->abcd", self.core, P, optimize=True)
        c = np.einsum("abed,ec->abcd", c, P, optimize=True)
        c = np.einsum("aecd,eb->abcd", c, P, optimize=True)
        self.core = c

    def memory_audit(self) -> Dict[str, object]:
        elems_4d = self.r_v * (self.r_k ** 3)
        elems_2d = self.r_v * self.r_k
        return {
            "core_shape": [self.r_v, self.r_k, self.r_k, self.r_k],
            "core_fp64_elements": elems_4d,
            "core_fp64_mb": round(elems_4d * 8 / (1024 * 1024), 4),
            "equiv_2d_elements": elems_2d,
            "bloat_factor_4d_vs_2d": round(elems_4d / elems_2d, 1),
        }


def run_stiefel_tucker4d_audit(seed: int = 20261225) -> Dict[str, object]:
    """Verify Theorems 1 & 2, subspace unlearning, SNR vs 2D linear attention, and scaling limit."""
    rng = np.random.default_rng(seed)
    D, r_v, r_k, n_items = 64, 16, 12, 24

    mem = StiefelTucker4DMemory(D, r_v, r_k, seed=seed)
    keys = []
    vals = []
    # Construct keys strictly inside span(U_k) to test exact isomorphism,
    # plus also compare correlated retrieval SNR vs degree-1 2D memory.
    for _ in range(n_items):
        kh = rng.standard_normal(r_k)
        kh /= np.linalg.norm(kh)
        vh = rng.standard_normal(r_v)
        k = mem.U_k @ kh
        v = mem.U_v @ vh
        mem.write(k, v)
        keys.append(k)
        vals.append(v)

    K = np.array(keys)
    V = np.array(vals)

    # 1. Dual-form cubic kernel equivalence: sum_i (U_v U_v^T v_i) * (q_hat^T k_hat_i)^3
    q = mem.U_k @ (rng.standard_normal(r_k) / 2.0)
    out_core = mem.read(q)
    q_hat = mem.U_k.T @ q
    K_hat = K @ mem.U_k
    V_hat = V @ mem.U_v
    w3 = (K_hat @ q_hat) ** 3
    out_dual = mem.U_v @ (V_hat.T @ w3)
    dual_err = float(np.linalg.norm(out_core - out_dual))

    # 2. Theorem 1 Zero-SVD error vs full ambient 4D tensor (small check D_s=12)
    m_s = StiefelTucker4DMemory(12, 6, 5, seed=7)
    T_amb = np.zeros((12, 12, 12, 12), dtype=np.float64)
    for _ in range(5):
        kk = rng.standard_normal(12); kk /= np.linalg.norm(kk)
        vv = rng.standard_normal(12)
        m_s.write(kk, vv)
        T_amb += np.einsum("a,b,c,d->abcd", vv, kk, kk, kk, optimize=True)
    # Project ambient tensor directly into Stiefel core
    C_proj = np.einsum("ai,bj,ck,dl,ijkl->abcd", m_s.U_v.T, m_s.U_k.T, m_s.U_k.T, m_s.U_k.T, T_amb, optimize=True)
    zero_svd_err = float(np.linalg.norm(m_s.core - C_proj))

    # 3. Distractor bleed-through: cubic (degree 3) vs linear (degree 1) on correlated keys
    #    Test signal-to-bleed ratio on 1st key against n_items-1 distractors
    m_cmp = StiefelTucker4DMemory(D, r_v, r_k, seed=99)
    # Use orthonormal-ish + correlated keys inside span(U_k)
    base_dir = rng.standard_normal(r_k); base_dir /= np.linalg.norm(base_dir)
    c_keys, c_vals = [], []
    M_2d = np.zeros((r_v, r_k), dtype=np.float64)
    for i in range(16):
        z = rng.standard_normal(r_k)
        kh = 0.65 * base_dir + 0.76 * (z / np.linalg.norm(z))
        kh /= np.linalg.norm(kh)
        vh = rng.standard_normal(r_v); vh /= np.linalg.norm(vh)
        m_cmp.write(m_cmp.U_k @ kh, m_cmp.U_v @ vh)
        M_2d += np.outer(vh, kh)
        c_keys.append(kh); c_vals.append(vh)

    cos1 = [float((c_vals[i] @ (M_2d @ c_keys[i])) / max(np.linalg.norm(M_2d @ c_keys[i]), 1e-12)) for i in range(16)]
    cos3 = []
    for i in range(16):
        got = m_cmp.U_v.T @ m_cmp.read(m_cmp.U_k @ c_keys[i])
        cos3.append(float((c_vals[i] @ got) / max(np.linalg.norm(got), 1e-12)))

    # 4. Exact subspace unlearning test on a planted orthogonal key
    m_u = StiefelTucker4DMemory(D, r_v, r_k, seed=123)
    e0 = np.zeros(r_k); e0[0] = 1.0
    e1 = np.zeros(r_k); e1[1] = 1.0
    v_bad = m_u.U_v @ np.linspace(1.0, 2.0, r_v)
    v_keep = m_u.U_v @ np.linspace(-1.0, 1.0, r_v)
    k_bad = m_u.U_k @ e0
    k_keep = m_u.U_k @ e1
    m_u.write(k_bad, v_bad)
    m_u.write(k_keep, v_keep)
    m_u.unlearn_key_direction(k_bad)
    bad_after = float(np.linalg.norm(m_u.read(k_bad)))
    keep_err = float(np.linalg.norm(m_u.read(k_keep) - v_keep))

    # 5. Memory guard rejection at r_k=128 (would be 128*128^3 = 268M floats = 2.15 GB!)
    oom_guard_triggered = False
    try:
        StiefelTucker4DMemory(256, 128, 128)
    except MemoryError:
        oom_guard_triggered = True

    return {
        "zero_svd_theorem1_err": zero_svd_err,
        "dual_cubic_theorem2_err": dual_err,
        "correlated_retrieval_cos_2d": round(float(np.mean(cos1)), 4),
        "correlated_retrieval_cos_4d_cubic": round(float(np.mean(cos3)), 4),
        "unlearn_bad_norm_after": bad_after,
        "unlearn_keep_orth_err": keep_err,
        "memory_audit_rk12": mem.memory_audit(),
        "hyped_rk128_would_cost_gb": round((128 * 128 ** 3 * 8) / (1024 ** 3), 2),
        "oom_guard_triggered_at_rk128": oom_guard_triggered,
        "stiefel_Uv_def": float(np.linalg.norm(mem.U_v.T @ mem.U_v - np.eye(r_v), ord="fro")),
        "stiefel_Uk_def": float(np.linalg.norm(mem.U_k.T @ mem.U_k - np.eye(r_k), ord="fro")),
        "all_pass": bool(
            zero_svd_err <= 1e-13
            and dual_err <= 1e-13
            and bad_after <= 1e-13
            and keep_err <= 1e-13
            and oom_guard_triggered
        ),
    }
