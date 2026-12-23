"""Isolated silicon test for openalex:W7253927995 (Certified Quantized KV Cache Reads).

Verifies deterministic Cauchy-Schwarz group error bounds with zero violations,
documents that INT4 g=128 triggers 100% FP16 fallback (net negative), while
INT8 g=128 achieves 0 fallbacks and +48.44% net byte savings vs FP16.
Does not touch production DLLs.
"""

from __future__ import annotations

import numpy as np
import pytest


def certify_kv_reads(
    K: np.ndarray, q: np.ndarray, bits: int, group_size: int, tol: float
) -> dict[str, float | int]:
    """Quantize K symmetrically per group and certify |q.k - q.k_q| <= tol."""
    K = np.asarray(K, dtype=np.float64)
    q = np.asarray(q, dtype=np.float64)
    if K.ndim != 2 or q.ndim != 1 or K.shape[1] != q.shape[0]:
        raise ValueError("SHAPE_MISMATCH")
    if not (np.all(np.isfinite(K)) and np.all(np.isfinite(q)) and np.isfinite(tol)):
        raise ValueError("NON_FINITE_INPUT")
    if tol <= 0.0:
        raise ValueError("INVALID_TOLERANCE")
    seq_len, d_head = K.shape
    if group_size <= 0 or d_head % group_size != 0:
        raise ValueError("INVALID_GROUP_SIZE")
    if bits not in (4, 8):
        raise ValueError("UNSUPPORTED_BITS")

    qmax = 7.0 if bits == 4 else 127.0
    n_groups = d_head // group_size
    Kg = K.reshape(seq_len, n_groups, group_size)
    scales = np.maximum(np.max(np.abs(Kg), axis=2, keepdims=True) / qmax, 1e-12)
    Kg_q = np.round(Kg / scales) * scales
    err_g = Kg - Kg_q

    Kq = Kg_q.reshape(seq_len, d_head)
    true_abs_err = np.abs((K @ q) - (Kq @ q))

    qg = q.reshape(1, n_groups, group_size)
    err_l2 = np.linalg.norm(err_g, axis=2)
    q_l2 = np.linalg.norm(qg, axis=2)
    bound_tight = np.sum(err_l2 * q_l2, axis=1)

    fallback = int(np.sum(bound_tight > tol))
    violations = int(np.sum((bound_tight <= tol) & (true_abs_err > tol)))

    fp16_bytes_per_vec = d_head * 2
    meta_bytes_per_vec = n_groups * 4  # scale FP16 + residual norm FP16
    always_fp16_bytes = seq_len * fp16_bytes_per_vec
    total_bytes = seq_len * (d_head * bits // 8 + meta_bytes_per_vec) + fallback * fp16_bytes_per_vec
    net_savings_pct = (always_fp16_bytes - total_bytes) / always_fp16_bytes * 100.0

    return {
        "seq_len": seq_len,
        "fallback": fallback,
        "violations": violations,
        "meta_bytes_per_vec": meta_bytes_per_vec,
        "net_savings_pct": float(net_savings_pct),
    }


def _sample_kv(seed: int = 20261223, seq_len: int = 2048, d_head: int = 128):
    rng = np.random.default_rng(seed)
    q = rng.standard_normal(d_head)
    K = rng.standard_normal((seq_len, d_head))
    tol = 0.35 * float(np.std(K @ q))
    return K, q, tol


def test_int8_g128_saves_over_45pct_with_zero_violations():
    K, q, tol = _sample_kv()
    res = certify_kv_reads(K, q, bits=8, group_size=128, tol=tol)
    assert res["violations"] == 0
    assert res["fallback"] == 0
    assert res["net_savings_pct"] >= 45.0


def test_int4_g128_triggers_full_fallback_net_negative():
    K, q, tol = _sample_kv()
    res = certify_kv_reads(K, q, bits=4, group_size=128, tol=tol)
    assert res["violations"] == 0
    assert res["fallback"] == res["seq_len"]
    assert res["net_savings_pct"] < 0.0


@pytest.mark.parametrize("bad_val", [np.nan, np.inf, -np.inf])
def test_kv_cert_blocks_non_finite(bad_val: float):
    K, q, tol = _sample_kv(seq_len=64)
    q_bad = q.copy()
    q_bad[0] = bad_val
    with pytest.raises(ValueError, match="NON_FINITE_INPUT"):
        certify_kv_reads(K, q_bad, bits=8, group_size=128, tol=tol)


def test_kv_cert_blocks_invalid_tolerance_and_group():
    K, q, tol = _sample_kv(seq_len=64)
    with pytest.raises(ValueError, match="INVALID_TOLERANCE"):
        certify_kv_reads(K, q, bits=8, group_size=128, tol=0.0)
    with pytest.raises(ValueError, match="INVALID_GROUP_SIZE"):
        certify_kv_reads(K, q, bits=8, group_size=30, tol=tol)
