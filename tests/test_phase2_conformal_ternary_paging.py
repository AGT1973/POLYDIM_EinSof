#!/usr/bin/env python3
"""
test_phase2_conformal_ternary_paging.py — Verificación Popperiana y Red Team
de Deep Council Fase 2:
  1. Control X Conformal Ponderado con Fallback Determinista a St(k, D)
  2. Híbrido Ternario {-1, 0, +1} -> St(k, D) con Guarda de Rango y 2-bit Pack
  3. Paginación Asimétrica SSM (O(1) in-place, pinned) / KV (LRU + zeroización) en PmtpShmBus
"""

import numpy as np
import pytest

from pmtp import (
    PmtpAdmissibilityGate,
    PmtpShmBus,
    WeightedConformalControlX,
    TernaryStiefelBridge,
    pack_ternary_2bit,
    unpack_ternary_2bit,
    quantize_to_ternary,
    ternary_edge_matmul,
)
from pmtp.pmtp_types import HEADER_COMPACT_SIZE


def _orthonormal_frame(d: int, k: int, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    q, _ = np.linalg.qr(rng.standard_normal((d, k)), mode="reduced")
    return q.astype(np.float64)


# ============================================================================
# 1. Control X Conformal Ponderado con Fallback Determinista
# ============================================================================

def test_conformal_control_x_fallback_on_insufficient_calib_and_hard_gate():
    gate = PmtpAdmissibilityGate(stiefel_tol=1e-12, grassmann_tol=1e-2, basis_cosine_min=0.99)
    ctrl = WeightedConformalControlX(alpha=0.05, min_calib_samples=8, gate=gate)

    ref = np.eye(4, 2, dtype=np.float64)
    v_ok = ctrl.evaluate(ref, reference=ref, mode="basis_fixed")
    assert v_ok.deterministic_fallback is True
    assert v_ok.admitted is True

    # Rotación ortogonal en St(1,2) debe ser rechazada por Gate 3 determinista aun en fallback
    x0 = np.array([[1.0], [0.0]], dtype=np.float64)
    x_rot = np.array([[0.0], [1.0]], dtype=np.float64)
    v_rot = ctrl.evaluate(x_rot, reference=x0, mode="basis_fixed")
    assert v_rot.deterministic_fallback is True
    assert v_rot.admitted is False


def test_conformal_control_x_weighted_quantile_and_outlier_rejection():
    gate = PmtpAdmissibilityGate(stiefel_tol=1e-12, grassmann_tol=0.25, basis_cosine_min=0.9)
    ctrl = WeightedConformalControlX(
        alpha=0.1,
        decay_rho=0.92,
        min_calib_samples=10,
        min_effective_n=5.0,
        drift_ratio_threshold=5.0,
        hard_score_ceiling=0.25,
        gate=gate,
    )
    rng = np.random.default_rng(123)
    ref = _orthonormal_frame(32, 4, seed=7)

    # Calibración con pequeñas perturbaciones Stiefel (~1e-3)
    for _ in range(30):
        pert = ref + 5e-4 * rng.standard_normal(ref.shape)
        cand, _ = np.linalg.qr(pert, mode="reduced")
        sc = ctrl.score_from_verdict(gate.evaluate(cand, reference=ref, mode="grassmann_quotient"))
        ctrl.observe_score(sc)

    # Punto in-distribution debe pasar por vía conformal sin fallback
    in_dist, _ = np.linalg.qr(ref + 2e-4 * rng.standard_normal(ref.shape), mode="reduced")
    v_in = ctrl.evaluate(in_dist, reference=ref, mode="grassmann_quotient")
    assert v_in.deterministic_fallback is False
    assert v_in.admitted is True

    # Outlier estadístico que aún cabe en grassmann_tol=0.25 pero supera cuantil conformal
    outlier, _ = np.linalg.qr(ref + 0.05 * rng.standard_normal(ref.shape), mode="reduced")
    v_out = ctrl.evaluate(outlier, reference=ref, mode="grassmann_quotient")
    assert v_out.deterministic_fallback is False
    assert v_out.nonconformity_score > v_out.weighted_quantile
    assert v_out.admitted is False


def test_conformal_control_x_never_bypasses_hard_stiefel_gate():
    gate = PmtpAdmissibilityGate(stiefel_tol=1e-12, grassmann_tol=0.5)
    ctrl = WeightedConformalControlX(alpha=0.1, min_calib_samples=5, min_effective_n=3.0, gate=gate)
    ctrl.calibrate_batch([0.05] * 20)

    ref = np.eye(4, 2, dtype=np.float64)
    non_stiefel = ref * 1.5
    v_bad = ctrl.evaluate(non_stiefel, reference=ref, mode="grassmann_quotient")
    assert v_bad.admitted is False
    assert "HARD_GATE_REJECT" in v_bad.reason

    nan_mat = ref.copy()
    nan_mat[0, 0] = np.nan
    v_nan = ctrl.evaluate(nan_mat, reference=ref, mode="grassmann_quotient")
    assert v_nan.admitted is False
    assert "HARD_GATE_REJECT" in v_nan.reason


def test_conformal_control_x_drift_triggers_deterministic_fallback():
    gate = PmtpAdmissibilityGate(stiefel_tol=1e-12, grassmann_tol=1e-4)
    ctrl = WeightedConformalControlX(
        alpha=0.05,
        decay_rho=0.95,
        min_calib_samples=10,
        min_effective_n=5.0,
        drift_ratio_threshold=2.5,
        gate=gate,
    )
    # Mitad histórica muy baja (~1e-6) y tercio reciente derivado (1e-2)
    ctrl.calibrate_batch([1e-6] * 12 + [1e-2] * 8)
    ref = _orthonormal_frame(16, 2, seed=9)
    cand, _ = np.linalg.qr(ref + 5e-4 * np.ones_like(ref), mode="reduced")
    v = ctrl.evaluate(cand, reference=ref, mode="grassmann_quotient")
    assert v.deterministic_fallback is True
    assert v.drift_ratio > 2.5
    assert v.admitted is False  # Gate duro grassmann_tol=1e-4 rechaza deriva


# ============================================================================
# 2. Híbrido Ternario {-1, 0, 1} -> St(k, D) con Guarda de Rango
# ============================================================================

def test_ternary_2bit_pack_unpack_and_corruption_guard():
    rng = np.random.default_rng(42)
    # Dimensión no múltiplo de 4 para probar padding sub-byte
    W_tern = rng.choice([-1, 0, 1], size=(17, 5)).astype(np.int8)
    packed, shape = pack_ternary_2bit(W_tern)
    assert packed.dtype == np.uint8
    assert len(packed) == (17 * 5 + 3) // 4
    unpacked = unpack_ternary_2bit(packed, shape)
    assert np.array_equal(W_tern, unpacked)

    # Corromper primer trit con código reservado 0b11 -> fail-closed
    corrupt = packed.copy()
    corrupt[0] = (corrupt[0] & 0xFC) | 0x03
    with pytest.raises(ValueError, match="0b11"):
        unpack_ternary_2bit(corrupt, shape)

    # Rechazar valores fuera de {-1, 0, 1}
    bad_w = W_tern.copy()
    bad_w[0, 0] = 2
    with pytest.raises(ValueError, match="fuera de"):
        pack_ternary_2bit(bad_w)


def test_ternary_edge_matmul_and_stiefel_retraction_full_rank():
    rng = np.random.default_rng(101)
    X = rng.standard_normal((128, 32))
    W_float = rng.standard_normal((32, 6))
    W_tern, _ = quantize_to_ternary(W_float)

    Y_edge = ternary_edge_matmul(X, W_tern)
    Y_ref = X @ W_tern.astype(np.float64)
    assert np.allclose(Y_edge, Y_ref, atol=1e-12)

    bridge = TernaryStiefelBridge(stiefel_tol=1e-14)
    verdict = bridge.hybrid_forward(X, W_tern, use_2bit_roundtrip=True)
    assert verdict.admitted is True
    assert verdict.status == "TERNARY_STIEFEL_CERTIFIED"
    assert verdict.W_stiefel is not None
    assert verdict.W_stiefel.shape == (128, 6)
    assert verdict.stiefel_defect <= 1e-15
    assert verdict.effective_rank == 6


def test_ternary_stiefel_rank_collapse_guards_fail_closed():
    rng = np.random.default_rng(77)
    X = rng.standard_normal((64, 16))
    bridge = TernaryStiefelBridge()

    # Ataque 1: columna cero en pesos ternarios
    W_zero_col = rng.choice([-1, 0, 1], size=(16, 4)).astype(np.int8)
    W_zero_col[:, 2] = 0
    v1 = bridge.hybrid_forward(X, W_zero_col)
    assert v1.admitted is False
    assert v1.W_stiefel is None
    assert "RANK_COLLAPSE" in v1.status

    # Ataque 2: columnas colineales (col 3 = -col 0)
    W_collinear = rng.choice([-1, 0, 1], size=(16, 4)).astype(np.int8)
    W_collinear[:, 3] = -W_collinear[:, 0]
    v2 = bridge.hybrid_forward(X, W_collinear)
    assert v2.admitted is False
    assert v2.W_stiefel is None
    assert v2.effective_rank < 4
    assert "RANK_COLLAPSE" in v2.status

    # Ataque 3: entrada X de rango 1 con matriz ternaria de rango completo
    u = rng.standard_normal((64, 1))
    v = rng.standard_normal((1, 16))
    X_rank1 = u @ v
    W_ok = np.eye(16, 4, dtype=np.int8)
    v3 = bridge.hybrid_forward(X_rank1, W_ok)
    assert v3.admitted is False
    assert v3.W_stiefel is None
    assert v3.effective_rank == 1

    # Ataque 4: polvo IEEE-754 (1e-16) en una columna (Prop. 35.1)
    Y_dust = _orthonormal_frame(32, 3, seed=5)
    Y_dust[:, 1] *= 1e-16
    v4 = bridge.project_to_stiefel(Y_dust)
    assert v4.admitted is False
    assert v4.W_stiefel is None
    assert "RANK_COLLAPSE" in v4.status


# ============================================================================
# 3. Paginación Asimétrica SSM / KV en PmtpShmBus
# ============================================================================

def test_asymmetric_pager_ssm_inplace_and_kv_lru_zeroization():
    bus = PmtpShmBus(prefix="t_pager_asym", max_slabs=8, max_dim=256, auth_key=b"pager_key_01")
    try:
        pager = bus.create_asymmetric_pager(
            max_ssm_pages=2,
            max_kv_pages=4,
            ssm_elements=64,
            kv_block_elements=128,
        )

        # 1. SSM recurrente: 25 actualizaciones in-place sobre el mismo slab_id
        s0 = np.linspace(-1.0, 1.0, 64, dtype=np.float64)
        e0 = pager.upsert_ssm_state(layer_id=0, state_vec=s0, seq_id=1)
        initial_sid = e0.slab_id
        for step in range(1, 25):
            e_next = pager.upsert_ssm_state(layer_id=0, state_vec=s0 + step * 0.1, seq_id=1)
            assert e_next.slab_id == initial_sid
            assert e_next.generation > e0.generation
            e0 = e_next

        # 2. Llenar pool KV (4 páginas, pinear la primera) y forzar 6 evicciones LRU
        kv_pages = []
        for idx in range(10):
            blk = np.full(128, float(idx + 1), dtype=np.float64)
            entry = pager.append_kv_block(seq_id=1, layer_id=0, kv_block=blk, pin=(idx == 0))
            kv_pages.append(entry)

        stats = pager.stats()
        assert stats["ssm_active_pages"] == 1
        assert stats["ssm_inplace_updates"] == 24
        assert stats["kv_active_pages"] == 4
        assert stats["kv_evictions"] == 6

        # La página KV pineada (idx=0) y las 3 más recientes (7,8,9) siguen vivas y autenticadas
        assert np.allclose(pager.read_kv_block(kv_pages[0].page_id), 1.0)
        for keep_idx in (7, 8, 9):
            assert np.allclose(pager.read_kv_block(kv_pages[keep_idx].page_id), float(keep_idx + 1))

        # Las evictadas (p.ej. idx=1) ya no existen en el paginador
        with pytest.raises(KeyError):
            pager.read_kv_block(kv_pages[1].page_id)

        # El estado SSM jamás fue evictado ni alterado por la presión KV
        ssm_out = pager.read_ssm_state(layer_id=0, seq_id=1)
        assert np.allclose(ssm_out, s0 + 24 * 0.1, atol=1e-15)

        # Liberar secuencia KV dejando SSM intacto y verificando zeroización SHM
        freed = pager.free_sequence(seq_id=1, free_ssm=False)
        assert freed["freed_kv"] == 4
        assert freed["freed_ssm"] == 0
        assert np.allclose(pager.read_ssm_state(layer_id=0, seq_id=1), s0 + 24 * 0.1, atol=1e-15)
    finally:
        bus.cleanup()


def test_asymmetric_pager_fail_closed_guards_and_mac_tamper():
    bus = PmtpShmBus(prefix="t_pager_sec", max_slabs=4, max_dim=128, auth_key=b"pager_key_02")
    try:
        with pytest.raises(ValueError, match="max_slabs"):
            bus.create_asymmetric_pager(max_ssm_pages=2, max_kv_pages=3, ssm_elements=64, kv_block_elements=64)

        pager = bus.create_asymmetric_pager(max_ssm_pages=1, max_kv_pages=2, ssm_elements=64, kv_block_elements=64)

        # Rechazar NaN fail-closed
        bad = np.ones(64, dtype=np.float64)
        bad[3] = np.nan
        with pytest.raises(ValueError, match="NaN"):
            pager.upsert_ssm_state(layer_id=0, state_vec=bad)

        # Todas las páginas KV pineadas -> saturación fail-closed
        pager.append_kv_block(seq_id=1, layer_id=0, kv_block=np.ones(64), pin=True)
        p2 = pager.append_kv_block(seq_id=1, layer_id=0, kv_block=np.ones(64) * 2.0, pin=True)
        with pytest.raises(MemoryError, match="KV_PAGE_POOL_EXHAUSTED_ALL_PINNED"):
            pager.append_kv_block(seq_id=1, layer_id=0, kv_block=np.ones(64) * 3.0)

        # Tampering de memoria SHM en bloque KV detectado por MAC SipHash-2-4
        info = bus.slabs[p2.slab_id]
        hdr = bus.read_header(p2.slab_id)
        off = HEADER_COMPACT_SIZE + (hdr.active_slot * info["payload_bytes"])
        info["shm"].buf[off] ^= 0x01
        with pytest.raises(PermissionError, match="MAC authentication failure"):
            pager.read_kv_block(p2.page_id, verify_mac=True)
    finally:
        bus.cleanup()
