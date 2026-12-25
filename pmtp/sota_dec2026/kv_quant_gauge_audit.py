"""
D: KV Quantization Shift-Gauge Audit (arXiv:2612.38796v1)
Tests the EXACT mathematical claim vs potential hype:
  1. In exact FP64 softmax attention, adding a shared key offset mu to every key k_i
     cancels identically: softmax(q^T (K + 1 mu^T) / sqrt(d)) == softmax(q^T K / sqrt(d)).
  2. Under low-precision rounding (INT8 symmetric per-row/tensor or simulated FP8 E4M3),
     a large shared offset mu changes the exponent/scale bin and destroys resolution
     on the centered component (k_i - mu).
  3. De-meaning keys BEFORE quantization (storing mu once in FP32/BF16 + quantizing centered
     residuals) removes ONLY the offset-axis error energy and can dramatically reduce
     attention-logit / KL divergence — we ALSO test when the claim FAILS (mu == 0).
"""
from __future__ import annotations

import math
from typing import Dict
import numpy as np


def _softmax(x: np.ndarray) -> np.ndarray:
    z = x - np.max(x, axis=-1, keepdims=True)
    e = np.exp(z)
    return e / np.sum(e, axis=-1, keepdims=True)


def _kl_div(p: np.ndarray, q: np.ndarray) -> float:
    p_c = np.clip(p, 1e-15, 1.0)
    q_c = np.clip(q, 1e-15, 1.0)
    return float(np.mean(np.sum(p_c * (np.log(p_c) - np.log(q_c)), axis=-1)))


def quant_fp8_e4m3_sim(X: np.ndarray) -> np.ndarray:
    """
    Deterministic software simulation of IEEE-style FP8 E4M3 (1 sign, 4 exp, 3 mantissa,
    bias=7, max finite=448.0, 8 mantissa steps per power of 2).
    """
    A = np.asarray(X, dtype=np.float64)
    sign = np.sign(A)
    ax = np.abs(A)
    out = np.zeros_like(A)
    nz = ax > 0.0
    if not np.any(nz):
        return out
    vals = np.clip(ax[nz], 2.0 ** -9, 448.0)
    # Normal range exponent >= -6; subnormal step = 2^-9
    exp = np.floor(np.log2(vals))
    normal = exp >= -6.0
    q = np.empty_like(vals)
    # Normal: 3 mantissa bits -> step = 2^(exp - 3)
    step_n = np.power(2.0, exp[normal] - 3.0)
    q[normal] = np.round(vals[normal] / step_n) * step_n
    # Subnormal: step = 2^-9
    step_s = 2.0 ** -9
    q[~normal] = np.round(vals[~normal] / step_s) * step_s
    q = np.clip(q, 0.0, 448.0)
    out[nz] = sign[nz] * q
    return out


def audit_kv_shift_gauge(
    seq_len: int = 128,
    d_head: int = 64,
    n_queries: int = 32,
    offset_scale: float = 24.0,
    seed: int = 20261225,
) -> Dict[str, object]:
    """
    Compare:
      (a) Exact attention invariance under K -> K + 1*mu^T.
      (b) Naive FP8(K) vs Centered FP8(K - mu) + mu (offset gauge removal).
      (c) Equal-energy random orthogonal correction control (paper's core claim).
      (d) Negative control (mu = 0) to verify where offset removal gives zero gain.
    """
    if seq_len < 2 or d_head < 2 or n_queries < 1:
        raise ValueError("Invalid dimensions")
    rng = np.random.default_rng(seed)
    scale = 1.0 / math.sqrt(d_head)

    # Zero-mean signal keys + heavy shared offset along random direction
    K_sig = rng.standard_normal((seq_len, d_head)) * 0.5
    mu_dir = rng.standard_normal((d_head,))
    mu_dir /= np.linalg.norm(mu_dir)
    mu = mu_dir * offset_scale
    K = K_sig + mu[None, :]
    Q = rng.standard_normal((n_queries, d_head))

    # 1. Exact FP64 gauge cancellation
    attn_ref = _softmax((Q @ K.T) * scale)
    attn_sig = _softmax((Q @ K_sig.T) * scale)
    exact_gauge_err = float(np.max(np.abs(attn_ref - attn_sig)))

    # 2. Naive FP8 quantization of uncentered K
    K_fp8_naive = quant_fp8_e4m3_sim(K)
    attn_naive = _softmax((Q @ K_fp8_naive.T) * scale)
    kl_naive = _kl_div(attn_ref, attn_naive)
    top1_naive = float(np.mean(np.argmax(attn_naive, axis=-1) == np.argmax(attn_ref, axis=-1)))
    frob_err_naive = float(np.linalg.norm(K_fp8_naive - K, ord="fro"))

    # 3. Centered FP8: remove empirical mean offset before FP8 rounding
    mu_hat = np.mean(K, axis=0)
    K_centered_fp8 = quant_fp8_e4m3_sim(K - mu_hat[None, :]) + mu_hat[None, :]
    attn_centered = _softmax((Q @ K_centered_fp8.T) * scale)
    kl_centered = _kl_div(attn_ref, attn_centered)
    top1_centered = float(np.mean(np.argmax(attn_centered, axis=-1) == np.argmax(attn_ref, axis=-1)))
    frob_err_centered = float(np.linalg.norm(K_centered_fp8 - K, ord="fro"))

    # 4. Equal-energy test: remove ONLY offset-axis error vs random orthogonal error of SAME energy
    err_naive = K_fp8_naive - K
    # Project each key's rounding error onto mu_hat direction
    u_mu = mu_hat / np.linalg.norm(mu_hat)
    e_along_mu = np.outer(err_naive @ u_mu, u_mu)
    e_mu_energy = float(np.sum(e_along_mu * e_along_mu))
    e_tot_energy = float(np.sum(err_naive * err_naive))
    frac_energy_mu = e_mu_energy / max(e_tot_energy, 1e-30)

    # Random correction of EXACTLY equal Frobenius energy orthogonal to u_mu
    rand_dir = rng.standard_normal(K.shape)
    rand_dir = rand_dir - np.outer(rand_dir @ u_mu, u_mu)
    rand_dir *= math.sqrt(e_mu_energy) / max(float(np.linalg.norm(rand_dir, ord="fro")), 1e-30)
    K_eq_rand = K_fp8_naive - rand_dir
    attn_eq_rand = _softmax((Q @ K_eq_rand.T) * scale)
    kl_eq_rand = _kl_div(attn_ref, attn_eq_rand)
    top1_eq_rand = float(np.mean(np.argmax(attn_eq_rand, axis=-1) == np.argmax(attn_ref, axis=-1)))

    # 5. Remove ONLY e_along_mu (keeps same non-mu error as naive!)
    K_no_mu_err = K_fp8_naive - e_along_mu
    attn_no_mu_err = _softmax((Q @ K_no_mu_err.T) * scale)
    kl_no_mu_err = _kl_div(attn_ref, attn_no_mu_err)
    top1_no_mu_err = float(np.mean(np.argmax(attn_no_mu_err, axis=-1) == np.argmax(attn_ref, axis=-1)))

    # 6. Negative control: when offset_scale == 0 (no shared offset), centering shouldn't invent gains
    K_zero = K_sig
    attn_z_ref = _softmax((Q @ K_zero.T) * scale)
    attn_z_naive = _softmax((Q @ quant_fp8_e4m3_sim(K_zero).T) * scale)
    mu_z = np.mean(K_zero, axis=0)
    attn_z_cent = _softmax((Q @ (quant_fp8_e4m3_sim(K_zero - mu_z[None, :]) + mu_z[None, :]).T) * scale)
    kl_z_naive = _kl_div(attn_z_ref, attn_z_naive)
    kl_z_cent = _kl_div(attn_z_ref, attn_z_cent)

    return {
        "exact_fp64_gauge_cancel_err": exact_gauge_err,
        "offset_error_energy_fraction": round(frac_energy_mu, 4),
        "naive_fp8": {"frob_err": round(frob_err_naive, 4), "attn_kl": round(kl_naive, 6), "top1_match": round(top1_naive, 4)},
        "centered_fp8": {"frob_err": round(frob_err_centered, 4), "attn_kl": round(kl_centered, 6), "top1_match": round(top1_centered, 4)},
        "no_mu_err_only": {"attn_kl": round(kl_no_mu_err, 6), "top1_match": round(top1_no_mu_err, 4)},
        "equal_energy_rand_orth": {"attn_kl": round(kl_eq_rand, 6), "top1_match": round(top1_eq_rand, 4)},
        "negative_control_mu0": {"kl_naive": round(kl_z_naive, 6), "kl_centered": round(kl_z_cent, 6)},
        "kl_reduction_factor_centered": round(kl_naive / max(kl_centered, 1e-12), 2),
        "gauge_claim_verified": bool(exact_gauge_err < 1e-13 and kl_centered < kl_naive * 0.1),
    }
