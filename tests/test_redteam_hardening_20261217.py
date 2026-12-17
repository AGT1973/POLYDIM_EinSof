#!/usr/bin/env python3
"""
tests/test_redteam_hardening_20261217.py — Regresión Red-Team Externa (2026-12-17)
===================================================================================
Valida en silicio los 6 endurecimientos práctico-teóricos integrados tras la auditoría
externa (E:\\Polydim_2027_core\\2026_12_17):
  1. Gate 3 (`basis_fixed`) rechaza flip antipodal en 1 columna para k >= 201.
  2. `pmtp.pmtp_stiefel` fail-closed en NaN/Inf/overflow y `inject_sequence_residual`.
  3. `PmtpRiemannianStiefel._polar_retract_order4_exact` converge ante E con ||E||_2 > 1
     y `qr_retraction` falla cerrado con `LinAlgError` ante overflow.
  4. `PmtpChannel` rechaza normas manipuladas (`<=0`, `NaN`, `Inf`) y pre-escala sin overflow.
  5. `HelenaCarrier` bloquea bombas zlib antes de asignar/expandir memoria completa.
  6. `PmtpShmBus` impide sobrescritura de `slab_id` activo y marca `DESTROYING_BIT` en `release_slab`.
"""

import base64
import math
import sys
import zlib
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def test_gate3_basis_fixed_blocks_k201_single_column_sign_flip():
    from pmtp.pmtp_admissibility import PmtpAdmissibilityGate

    gate = PmtpAdmissibilityGate()
    rng = np.random.default_rng(7)
    q_ref, _ = np.linalg.qr(rng.standard_normal((256, 201)))
    q_flip = q_ref.copy()
    q_flip[:, -1] *= -1.0

    verdict = gate.evaluate(q_flip, reference=q_ref, mode="basis_fixed")
    assert verdict.gate1_compilable and verdict.gate2_stiefel_valid
    assert not verdict.gate3_semantic_aligned
    assert not verdict.admitted
    assert verdict.basis_cosine < -0.99


def test_pmtp_stiefel_package_fail_closed_and_sequence_guard():
    from pmtp.pmtp_stiefel import PmtpStiefelAdapter

    rng = np.random.default_rng(2026)
    ad = PmtpStiefelAdapter(256, 64)

    for bad in (np.full(256, np.nan), np.full(256, np.inf), np.full(256, 1.5e308)):
        with pytest.raises(ValueError):
            ad.project_to_spherical(bad)

    for huge_val in (1e155, 1e307):
        u_big, rho_big = ad.project_to_spherical(np.full(256, huge_val))
        assert np.all(np.isfinite(u_big)) and math.isfinite(rho_big)
        assert abs(float(np.linalg.norm(u_big)) - 1.0) < 1e-12

    h = rng.standard_normal(256) * 1e100
    u, rho = ad.project_to_spherical(h)
    z = h @ ad.W
    assert float(np.linalg.norm(u * rho - z) / np.linalg.norm(z)) < 1e-14

    H = rng.standard_normal((1, 5, 256))
    with pytest.raises(FloatingPointError):
        ad.inject_sequence_residual(H, np.full(64, np.nan), 1.0, np.zeros(64), 0.0, beta=1.0)


def test_riemannian_polar_order4_spectral_guard_and_qr_overflow():
    from pmtp.pmtp_riemannian_stiefel import PmtpRiemannianStiefel as RS

    rng = np.random.default_rng(2026)
    for r in (8, 16, 32):
        G = 0.6 * np.eye(r) + 0.4 * np.ones((r, r))
        Gsqrt = np.linalg.cholesky(G)
        Qo, _ = np.linalg.qr(rng.standard_normal((2 * r, r)))
        X = Qo @ Gsqrt.T
        out = RS._polar_retract_order4_exact(X, iters=4)
        assert np.all(np.isfinite(out))
        assert RS.measure_defect(out) < 1e-13

    W, _ = np.linalg.qr(rng.standard_normal((32, 4)))
    Delta = np.linalg.qr(rng.standard_normal((32, 4)))[0] * 10.0
    with pytest.raises(np.linalg.LinAlgError):
        RS.qr_retraction(W, Delta, alpha=1.5e308)


def test_pmtp_channel_rejects_manipulated_norm_and_scales_safely():
    from pmtp.pmtp_channel import PmtpChannel
    from pmtp.pmtp_shm_bus import PmtpShmBus

    bus = PmtpShmBus(prefix="rt_ch", max_dim=64, max_slabs=4)
    ch = PmtpChannel(bus=bus, emit_warn_logs=False)
    try:
        vec = np.array([3.0, 4.0, 0.0, 0.0], dtype=np.float64)
        msg = ch.send("ok", vec)
        assert msg["pmtp"] is not None

        for bad_norm in (0.0, -1.0, float("nan"), float("inf")):
            tampered = {"text": msg["text"], "pmtp": {**msg["pmtp"], "norm": bad_norm}}
            txt, out = ch.receive(tampered, supports_pmtp=True)
            assert txt == "ok" and out is None and ch.fallback_active
    finally:
        bus.release_all()


def test_helena_carrier_blocks_zlib_bomb_before_full_expansion():
    from polydim.transport.helena_carrier import HelenaCarrier

    bomb_b64 = base64.b64encode(zlib.compress(b"\x00" * (1024 * 1024), level=9)).decode("ascii")
    with pytest.raises(ValueError, match="zlib bomb|exceeds"):
        HelenaCarrier.unpack_exact_fp64(bomb_b64, dim=8)


def test_shm_bus_blocks_active_slab_overwrite_and_sets_destroying_bit():
    from pmtp.pmtp_shm_bus import PmtpShmBus

    bus = PmtpShmBus(prefix="rt_shm", max_dim=64, max_slabs=4)
    try:
        bus.allocate_tensor_slab(slab_id=1, num_elements=8, dtype=np.float64)
        with pytest.raises(ValueError, match="ya se encuentra activo"):
            bus.allocate_tensor_slab(slab_id=1, num_elements=8, dtype=np.float64)

        desc = bus.publish_tensor(np.array([1.0] + [0.0] * 7, dtype=np.float64))
        sid = int(desc.split("_")[2])
        bus.release_slab(desc)
        # Re-read raw state_and_readers bit 63 (DESTROYING_BIT)
        shm = bus.slabs[sid]["shm"]
        import struct
        sr = struct.unpack_from("<Q", shm.buf, bus.STATE_AND_READERS_OFFSET)[0]
        assert bool(sr & (1 << 63))
    finally:
        bus.release_all()


def test_gate3_basis_fixed_blocks_k201_householder_reflection():
    from pmtp.pmtp_admissibility import PmtpAdmissibilityGate

    gate = PmtpAdmissibilityGate()
    rng = np.random.default_rng(17)
    q_ref, _ = np.linalg.qr(rng.standard_normal((256, 201)))
    v = np.ones((201, 1), dtype=np.float64) / math.sqrt(201.0)
    H_ref = np.eye(201, dtype=np.float64) - 2.0 * (v @ v.T)
    q_house = q_ref @ H_ref

    v_basis = gate.evaluate(q_house, reference=q_ref, mode="basis_fixed")
    assert v_basis.gate1_compilable and v_basis.gate2_stiefel_valid
    assert not v_basis.gate3_semantic_aligned
    assert not v_basis.admitted
    assert "frob=" in v_basis.reason

    v_grass = gate.evaluate(q_house, reference=q_ref, mode="grassmann_quotient")
    assert v_grass.admitted

    v_id = gate.evaluate(q_ref, reference=q_ref, mode="basis_fixed")
    assert v_id.admitted


def test_helena_carrier_rejects_trailing_unused_data_and_truncated_png():
    from polydim.transport.helena_carrier import HelenaCarrier

    raw = np.ones(8, dtype=np.float64).tobytes()
    smuggled_b64 = base64.b64encode(zlib.compress(raw) + b"\x00\x01\x02\x03").decode("ascii")
    with pytest.raises(ValueError, match="Trailing"):
        HelenaCarrier.unpack_exact_fp64(smuggled_b64, dim=8)

    oversized_b64 = "A" * 50000
    with pytest.raises(ValueError, match="exceeds bound"):
        HelenaCarrier.unpack_exact_fp64(oversized_b64, dim=8)

    vec = np.linspace(-1.0, 1.0, 32, dtype=np.float64)
    png_ok = HelenaCarrier.pack_png_rgba_bytes(vec)
    assert np.allclose(HelenaCarrier.unpack_png_rgba_bytes(png_ok), vec, atol=0.0)

    with pytest.raises(ValueError, match="Truncated"):
        HelenaCarrier.unpack_png_rgba_bytes(png_ok[:25])

    bad_crc = bytearray(png_ok)
    bad_crc[30] ^= 0xFF
    with pytest.raises(ValueError, match="CRC32"):
        HelenaCarrier.unpack_png_rgba_bytes(bytes(bad_crc))

    with pytest.raises(ValueError, match="trailing-data"):
        HelenaCarrier.unpack_png_rgba_bytes(png_ok + b"\x00\x01")


def test_shm_bus_release_slab_fail_closed_quarantine_and_aba_gen():
    from pmtp.pmtp_shm_bus import PmtpShmBus

    bus = PmtpShmBus(prefix="rt_fq", max_dim=64, max_slabs=4)
    try:
        desc1 = bus.publish_tensor(np.array([1.0] + [0.0] * 7, dtype=np.float64))
        sid = int(desc1.split("_")[2])
        # Update same slab to generation=2
        bus.publish_snapshot_atomic(sid, np.array([0.0, 1.0] + [0.0] * 6, dtype=np.float64))
        with pytest.raises(RuntimeError, match="ABA generation mismatch"):
            bus.release_slab(desc1)
        assert not bus.slabs[sid].get("released", False)

        # Corrupt magic in header -> release_slab must quarantine (fail-closed) rather than mark released
        shm = bus.slabs[sid]["shm"]
        shm.buf[:4] = b"\x00\x00\x00\x00"
        with pytest.raises(RuntimeError, match="QUARANTINED"):
            bus.release_slab(f"SLAB_ID_{sid}_2")
        assert bus.slabs[sid].get("quarantined", False) is True
        assert bus.slabs[sid].get("released", False) is False
    finally:
        bus.release_all()


def test_pmtp_channel_mac_binds_positive_norm_and_stiefel_narrowing_guard():
    from pmtp.pmtp_channel import PmtpChannel
    from pmtp.pmtp_shm_bus import PmtpShmBus
    from pmtp.pmtp_stiefel import PmtpStiefelAdapter

    bus = PmtpShmBus(prefix="rt_mac", max_dim=64, max_slabs=4)
    ch = PmtpChannel(bus=bus, emit_warn_logs=False)
    try:
        vec = np.array([3.0, 4.0, 0.0, 0.0], dtype=np.float64)
        msg = ch.send("ok", vec)
        assert msg["pmtp"] is not None and "mac" in msg["pmtp"]

        # Positive finite spoofed norm must fail MAC check
        tampered = {"text": msg["text"], "pmtp": {**msg["pmtp"], "norm": 999.0}}
        txt, out = ch.receive(tampered, supports_pmtp=True)
        assert txt == "ok" and out is None and ch.fallback_active is True
    finally:
        bus.release_all()

    ad = PmtpStiefelAdapter(16, 4)
    H_fp16 = np.zeros((1, 3, 16), dtype=np.float16)
    u_ok = np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float64)
    with pytest.raises(FloatingPointError):
        ad.inject_sequence_residual(H_fp16, u_ok, 1e6, np.zeros(4), 0.0, beta=1.0)
