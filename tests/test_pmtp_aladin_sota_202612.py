"""
Silicon Verification & Red Team Suite for ALADIN SOTA Upgrades (Cycle 2026-12-09..16).
Verifies P1.1..P1.5 and P2.1..P2.2 on physical silicon (FP64, Neumaier, Stiefel <= 1e-15).
"""

import sys
import numpy as np

import os; sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from polydim.transport.helena_carrier import HelenaCarrier, neumaier_norm_fp64, neumaier_unit_retract
from polydim.core.sota_aladin_202612 import (
    AdapterDelta,
    CliffordPolarDecomposer,
    LatentCartridgeCompressor,
    PauliErrorPropagationQEM,
    ReadOnlyAdapterCacheGuard,
    SlabPoisoningHound,
    polar_retract_order4_fp64,
)


def cosine_sim(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(a, b) / (neumaier_norm_fp64(a) * neumaier_norm_fp64(b)))


def test_p1_1_prokv_beats_standard_4bit_on_biased_kv():
    rng = np.random.default_rng(20261216)
    # Realistic pre-RoPE biased KV-cache vector (large channel mean offset)
    raw = rng.normal(loc=2.5, scale=0.35, size=4096)
    u = neumaier_unit_retract(raw)

    blk_std = HelenaCarrier.pack_4bit(u, slab_id="std_kv")
    _, rec_std = HelenaCarrier.parse_carrier_block(blk_std)
    cos_std = cosine_sim(u, rec_std)

    blk_pro = HelenaCarrier.pack_4bit_prokv(u, slab_id="pro_kv")
    _, rec_pro = HelenaCarrier.parse_carrier_block(blk_pro)
    cos_pro = cosine_sim(u, rec_pro)
    norm_err = abs(neumaier_norm_fp64(rec_pro) - 1.0)

    assert cos_pro > cos_std, f"PRO-KV ({cos_pro}) must beat std 4-bit ({cos_std})"
    assert cos_pro >= 0.999, f"Expected PRO-KV CosSim >= 0.999 on biased KV, got {cos_pro}"
    assert norm_err <= 1e-15, f"Stiefel/sphere norm error too high: {norm_err}"
    print(f"[PASS] P1.1 PRO-KV: std_cos={cos_std:.6f} -> prokv_cos={cos_pro:.6f} | norm_err={norm_err:.2e}")


def test_p2_2_scaleshift_handles_outlier_kv():
    rng = np.random.default_rng(20261217)
    raw = rng.normal(loc=0.4, scale=0.2, size=4096)
    # Inject 8 extreme attention-sink outliers (25x larger)
    raw[[17, 129, 512, 1024, 1536, 2048, 3072, 4001]] = 12.0
    u = neumaier_unit_retract(raw)

    blk_std = HelenaCarrier.pack_4bit(u, slab_id="std_out")
    _, rec_std = HelenaCarrier.parse_carrier_block(blk_std)
    cos_std = cosine_sim(u, rec_std)

    blk_ss = HelenaCarrier.pack_4bit_scaleshift(u, slab_id="ss_out", block_size=16)
    _, rec_ss = HelenaCarrier.parse_carrier_block(blk_ss)
    cos_ss = cosine_sim(u, rec_ss)
    norm_err = abs(neumaier_norm_fp64(rec_ss) - 1.0)

    assert cos_ss > cos_std + 0.05, f"ScaleShift ({cos_ss}) must substantially beat std 4-bit ({cos_std}) on outliers"
    assert cos_ss >= 0.985, f"Expected ScaleShift CosSim >= 0.985, got {cos_ss}"
    assert norm_err <= 1e-15
    print(f"[PASS] P2.2 ScaleShift: std_cos={cos_std:.6f} -> scaleshift_cos={cos_ss:.6f} | norm_err={norm_err:.2e}")


def test_p1_2_readonly_adapter_zero_contamination():
    rng = np.random.default_rng(42)
    base_k = rng.normal(size=(64, 128))
    base_v = rng.normal(size=(64, 128))
    guard = ReadOnlyAdapterCacheGuard(base_k, base_v)
    seal_before = guard.seal

    mathesis_adapter = AdapterDelta("qlora_mathesis_v1", rng.normal(scale=0.1, size=(64, 128)), rng.normal(scale=0.1, size=(64, 128)))
    k_mth, v_mth = guard.apply_readonly_adapter(mathesis_adapter)
    # Mutating returned view must NOT contaminate base slab
    k_mth[:] = 999.0
    k_clean, v_clean = guard.apply_readonly_adapter(None)

    assert guard.verify_integrity() and guard.seal == seal_before
    assert float(np.max(np.abs(k_clean - base_k))) == 0.0
    assert float(np.max(np.abs(v_clean - base_v))) == 0.0
    print(f"[PASS] P1.2 Read-Only Adapter: contamination=0.00e+00 | seal={seal_before[:12]}")


def test_p1_3_slab_poisoning_redteam_hound():
    rng = np.random.default_rng(99)
    anchor = polar_retract_order4_fp64(rng.normal(size=(256, 8)))
    hound = SlabPoisoningHound(anchor, expected_epoch=7, expected_adapter_id="einsof_mathesis")

    # 0. Clean O(k)-rotated slab must PASS (gauge invariant!)
    Q, _ = np.linalg.qr(rng.normal(size=(8, 8)))
    clean_res = hound.inspect_slab(anchor @ Q, slab_epoch=7, slab_adapter_id="einsof_mathesis")
    assert clean_res.admitted and clean_res.stiefel_defect <= 1e-14

    # 1. Stealthy subspace Trojan (still valid on St(k,D), passes Gate 2, CAUGHT by Gate 3!)
    trojan = polar_retract_order4_fp64(rng.normal(size=(256, 8)))
    res_trojan = hound.inspect_slab(trojan, slab_epoch=7, slab_adapter_id="einsof_mathesis")
    assert res_trojan.gate2_stiefel_ok and not res_trojan.admitted and res_trojan.reason == "GATE3_SUBSPACE_TROJAN_DRIFT"

    # 2. Stale epoch replay attack
    res_replay = hound.inspect_slab(anchor @ Q, slab_epoch=6, slab_adapter_id="einsof_mathesis")
    assert not res_replay.admitted and res_replay.reason == "GATE3_STALE_EPOCH_REPLAY"

    # 3. Cross-adapter contamination
    res_cross = hound.inspect_slab(anchor @ Q, slab_epoch=7, slab_adapter_id="rogue_adapter")
    assert not res_cross.admitted and res_cross.reason == "GATE3_CROSS_ADAPTER_CONTAMINATION"

    # 4. Spectral spike Trojan on St(k,D)
    spiky = np.zeros((256, 8), dtype=np.float64)
    for j in range(8):
        spiky[j, j] = 1.0
    hound_loose_drift = SlabPoisoningHound(
        anchor, expected_epoch=7, expected_adapter_id="einsof_mathesis",
        max_grassmann_drift=2.0, max_principal_angle_rad=2.0
    )
    res_spike = hound_loose_drift.inspect_slab(spiky, slab_epoch=7, slab_adapter_id="einsof_mathesis")
    assert res_spike.gate2_stiefel_ok and not res_spike.admitted and res_spike.reason == "GATE3_SPECTRAL_SPIKE_POISON"

    # 5. Stealthy rank-1 single-direction Trojan (low average chordal drift < 0.25, high max principal angle > 0.35!)
    # Tilt ONLY column 0 by 0.55 rad into orthogonal complement -> average chordal ~ sin(0.55)/sqrt(8) ~= 0.185 < 0.25!
    ortho = rng.normal(size=(256,))
    ortho = ortho - anchor @ (anchor.T @ ortho)
    ortho = ortho / neumaier_norm_fp64(ortho)
    tilted = anchor.copy()
    theta = 0.55
    tilted[:, 0] = np.cos(theta) * anchor[:, 0] + np.sin(theta) * ortho
    tilted = polar_retract_order4_fp64(tilted)
    res_rank1 = hound.inspect_slab(tilted, slab_epoch=7, slab_adapter_id="einsof_mathesis")
    assert res_rank1.gate2_stiefel_ok and res_rank1.grassmann_subspace_drift < 0.25
    assert not res_rank1.admitted and res_rank1.reason == "GATE3_RANK1_PRINCIPAL_ANGLE_POISON"

    print(
        f"[PASS] P1.3 SlabPoisoningHound: clean_drift={clean_res.grassmann_subspace_drift:.2e} | "
        f"5/5 attacks blocked (Rank1Angle={res_rank1.principal_angle_max_rad:.3f}rad, avg_drift={res_rank1.grassmann_subspace_drift:.3f})"
    )


def test_p1_4_qem_pauli_propagation_and_twirling():
    # 12-layer NISQ circuit matching Rule 19.3 regime
    rates = [0.0025] * 12
    cmp = PauliErrorPropagationQEM.compare_sampling_overhead(rates, commuting_cancellation_fraction=0.35, trex_gamma=1.0482)
    assert cmp.optimized_dual_gamma < cmp.naive_dual_gamma
    assert cmp.shot_reduction_factor > 1.05

    # Exact symplectic binary Pauli-frame propagation on a 4-qubit Clifford circuit
    gates = [("H", 0), ("CNOT", 0, 1), ("S", 1), ("CZ", 1, 2), ("CNOT", 2, 3), ("H", 3)]
    faults = [
        ("XIII", 0.004), ("ZIII", 0.004), ("IXII", 0.004), ("IZII", 0.004),
        ("IIXI", 0.004), ("IIZI", 0.004), ("IIIX", 0.004), ("IIIZ", 0.004),
    ]
    cmp_sym, kept, pruned = PauliErrorPropagationQEM.compare_circuit_propagation(
        faults, gates, observable_pauli="ZZZZ", trex_gamma=1.0482
    )
    assert pruned > 0 and kept > 0 and cmp_sym.optimized_dual_gamma < cmp_sym.naive_dual_gamma
    print(
        f"[PASS] P1.4 QEM Symplectic Pauli-Frame: pruned={pruned}/{kept+pruned} commuting faults | "
        f"naive_dual={cmp_sym.naive_dual_gamma:.4f} -> opt_dual={cmp_sym.optimized_dual_gamma:.4f} | shot_reduction={cmp_sym.shot_reduction_factor:.3f}x"
    )


def test_p1_5_clifford_cl3_and_cl4_polar_decomposition():
    rng = np.random.default_rng(314)
    mv8 = rng.normal(size=8)
    U3, P3, defect3, recon3 = CliffordPolarDecomposer.polar_decompose_cl3(mv8)
    assert defect3 <= 1e-15 and recon3 <= 1e-14 and float(np.min(np.linalg.eigvalsh(P3))) >= -1e-14

    # Verify Cl(4,0) generators satisfy e_i^2 = I_8 and e_i e_j + e_j e_i = 0
    gens = CliffordPolarDecomposer.cl4_generators()
    I8 = np.eye(8, dtype=np.float64)
    for i in range(4):
        assert np.allclose(gens[i] @ gens[i], I8, atol=1e-15)
        for j in range(i + 1, 4):
            assert np.allclose(gens[i] @ gens[j] + gens[j] @ gens[i], 0.0, atol=1e-15)
    mv16 = rng.normal(size=16)
    U4, P4, defect4, recon4 = CliffordPolarDecomposer.polar_decompose_cl4(mv16)
    assert defect4 <= 1e-15 and recon4 <= 1e-14 and float(np.min(np.linalg.eigvalsh(P4))) >= -1e-14
    print(
        f"[PASS] P1.5 Clifford Polar: Cl(3,0) defect={defect3:.2e} | "
        f"Cl(4,0) defect={defect4:.2e}, recon={recon4:.2e}"
    )


def test_redteam_asymptotic_1m_and_hostile_edge_cases():
    import time
    rng = np.random.default_rng(1000000)

    # 1. Hostile NaN / Inf / Zero fail-closed
    for bad in [np.array([1.0, np.nan, 2.0]), np.array([1.0, np.inf]), np.array([0.0, 0.0, 0.0])]:
        try:
            neumaier_unit_retract(bad)
            raise AssertionError("Expected ValueError on hostile input")
        except ValueError:
            pass

    # 2. Overflow (1e+200), extreme underflow-prone normal (1e-300), and true IEEE-754 subnormal (1e-315) immunity
    v_huge = np.array([3e200, 4e200], dtype=np.float64)
    assert abs(neumaier_norm_fp64(v_huge) - 5e200) / 5e200 <= 1e-15
    v_tiny = np.array([3e-300, 4e-300], dtype=np.float64)
    assert abs(neumaier_norm_fp64(v_tiny) - 5e-300) / 5e-300 <= 1e-15
    v_sub = np.array([3e-315, 4e-315], dtype=np.float64)
    assert abs(neumaier_norm_fp64(v_sub) - 5e-315) / 5e-315 <= 1e-8  # IEEE-754 subnormal ~30-bit precision limit

    # 3. Kaizen speedup check (D=4096 & D=1,000,000)
    v4k = neumaier_unit_retract(rng.normal(size=4096))
    t0 = time.perf_counter(); _ = neumaier_norm_fp64(v4k); t_norm_4k = (time.perf_counter() - t0) * 1000
    t0 = time.perf_counter(); _ = HelenaCarrier.pack_4bit_scaleshift(v4k, block_size=16); t_ss_4k = (time.perf_counter() - t0) * 1000

    v1m = rng.normal(size=1_000_000)
    t0 = time.perf_counter(); u1m = neumaier_unit_retract(v1m); t_1m = (time.perf_counter() - t0) * 1000
    err_1m = abs(neumaier_norm_fp64(u1m) - 1.0)
    assert err_1m <= 1e-15
    print(
        f"[PASS] REDTEAM D=10^6 & Edge Cases: norm_4k={t_norm_4k:.2f}ms | scaleshift_4k={t_ss_4k:.2f}ms | "
        f"retract_1M={t_1m:.1f}ms (err={err_1m:.2e}) | 1e200 & 1e-315 immune"
    )


def test_rust_avx2_dll_parity_and_speed():
    import ctypes, time
    import pytest
    from polydim.transport.helena_carrier import _HELENA_AVX2
    if _HELENA_AVX2 is None:
        if os.environ.get("PMTP_REQUIRE_NATIVE_FFI", "0") == "1":
            raise AssertionError("Native helena_avx2_kernel library required (PMTP_REQUIRE_NATIVE_FFI=1) but not loaded!")
        pytest.skip("Optional native helena_avx2_kernel binary not compiled in this environment")

    rng = np.random.default_rng(20261216)
    raw = rng.normal(loc=0.5, scale=0.25, size=4096)
    raw[[17, 129, 512, 1024, 1536, 2048, 3072, 4001]] = 12.0
    u = np.ascontiguousarray(neumaier_unit_retract(raw), dtype=np.float64)

    # Rust AVX2 PRO-KV pack benchmark
    out_mu = ctypes.c_double(0.0)
    out_sig = ctypes.c_double(0.0)
    nibbles = np.empty((u.size + 1) // 2, dtype=np.uint8)
    t0 = time.perf_counter()
    for _ in range(100):
        rc = _HELENA_AVX2.helena_prokv_pack_4bit(
            u.ctypes.data_as(ctypes.POINTER(ctypes.c_double)),
            u.size,
            ctypes.byref(out_mu),
            ctypes.byref(out_sig),
            nibbles.ctypes.data_as(ctypes.POINTER(ctypes.c_uint8)),
        )
    t_prokv_us = ((time.perf_counter() - t0) / 100.0) * 1e6
    assert rc == 0

    # Rust AVX2 ScaleShift pack + unpack roundtrip & parity
    bs = 16
    n_blk = (u.size + bs - 1) // bs
    bmin = np.empty(n_blk, dtype=np.float32)
    bmax = np.empty(n_blk, dtype=np.float32)
    ss_nib = np.empty((u.size + 1) // 2, dtype=np.uint8)
    ss_out = np.empty(u.size, dtype=np.float64)
    t0 = time.perf_counter()
    for _ in range(100):
        rc_p = _HELENA_AVX2.helena_scaleshift_pack_4bit(
            u.ctypes.data_as(ctypes.POINTER(ctypes.c_double)),
            u.size, bs, ctypes.byref(out_mu),
            bmin.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
            bmax.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
            ss_nib.ctypes.data_as(ctypes.POINTER(ctypes.c_uint8)),
        )
        rc_u = _HELENA_AVX2.helena_scaleshift_unpack_4bit(
            ss_nib.ctypes.data_as(ctypes.POINTER(ctypes.c_uint8)),
            u.size, bs, out_mu.value,
            bmin.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
            bmax.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
            ss_out.ctypes.data_as(ctypes.POINTER(ctypes.c_double)),
        )
    t_ss_rt_us = ((time.perf_counter() - t0) / 100.0) * 1e6
    assert rc_p == 0 and rc_u == 0
    cos_rust = cosine_sim(u, ss_out)
    err_rust = abs(neumaier_norm_fp64(ss_out) - 1.0)
    assert cos_rust >= 0.997 and err_rust <= 1e-15

    # Parity vs Python ScaleShift
    _, py_out = HelenaCarrier.parse_carrier_block(HelenaCarrier.pack_4bit_scaleshift(u, block_size=16))
    max_diff = float(np.max(np.abs(ss_out - py_out)))
    assert max_diff <= 1e-6, f"Rust vs Python ScaleShift parity mismatch: {max_diff}"

    # 1M norm speed in Rust AVX2
    v1m = np.ascontiguousarray(rng.normal(size=1_000_000), dtype=np.float64)
    t0 = time.perf_counter()
    n1m = neumaier_norm_fp64(v1m)
    t_norm_1m_ms = (time.perf_counter() - t0) * 1000.0
    assert n1m > 0.0
    print(
        f"[PASS] RUST AVX2 DLL: prokv_4k={t_prokv_us:.1f}us | scaleshift_rt_4k={t_ss_rt_us:.1f}us "
        f"(cos={cos_rust:.6f}, parity_max_diff={max_diff:.2e}, err={err_rust:.2e}) | norm_1M={t_norm_1m_ms:.2f}ms"
    )


def test_p2_1_latent_cartridge_stiefel():
    rng = np.random.default_rng(2026)
    # Low-rank structured long context (L=512, D=256, effective rank 16 + small noise)
    factors = rng.normal(size=(512, 16))
    loadings = rng.normal(size=(16, 256))
    X = factors @ loadings + rng.normal(scale=0.05, size=(512, 256))

    cart = LatentCartridgeCompressor.build_cartridge(X, rank_k=16, cartridge_id="whisper_ctx_16")
    assert cart.stiefel_defect <= 1e-14
    assert cart.explained_energy_ratio >= 0.99
    assert cart.compression_ratio == 32.0
    print(
        f"[PASS] P2.1 LatentCartridge: compression={cart.compression_ratio:.1f}x | "
        f"energy={cart.explained_energy_ratio:.6f} | stiefel_defect={cart.stiefel_defect:.2e}"
    )


if __name__ == "__main__":
    test_p1_1_prokv_beats_standard_4bit_on_biased_kv()
    test_p2_2_scaleshift_handles_outlier_kv()
    test_p1_2_readonly_adapter_zero_contamination()
    test_p1_3_slab_poisoning_redteam_hound()
    test_p1_4_qem_pauli_propagation_and_twirling()
    test_p1_5_clifford_cl3_and_cl4_polar_decomposition()
    test_p2_1_latent_cartridge_stiefel()
    test_redteam_asymptotic_1m_and_hostile_edge_cases()
    test_rust_avx2_dll_parity_and_speed()
    print("ALL_9_ALADIN_SOTA_KAIZEN_RUST_AVX2_TESTS_PASSED")
