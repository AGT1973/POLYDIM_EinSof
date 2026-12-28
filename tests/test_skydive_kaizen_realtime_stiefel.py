"""
Bulldog Red-Team & Silicon Verification Suite for Skydive-Inspired Sovereign Kaizen Upgrades:
1. Atomic SHM Preemption & Mid-Flight Steering (PMTP_PREEMPT_ABORT_BIT / PMTP_STEER_DELTA_BIT)
   in PmtpShmBus + MathesisDuckVM (<1 ms brake, MAC64 invariant preserved).
2. Differential Stiefel Tangent Stream ("H.264 on Stiefel", I/P-Frames with 0.0 ULP drift,
   >85-95% bandwidth reduction, asymptotic D=1,048,576 >= 10^6, tamper/drop fail-closed).
3. Speculative Parallel Safety Gate (Gates 1-3 + high-risk human confirmation gate)
   + Local $0 USD 64x64 Macroblock Differential Desktop Stream & Physical Brake Monitor.
"""
from __future__ import annotations
import pytest
pytestmark = pytest.mark.slow

import math
import time
import numpy as np
import pytest

from einsof_mvm_lab.mathesis_duck_vm import DuckVmPreemptedError, DuckVmRuntimeError, MathesisDuckVM
from pmtp.pmtp_realtime_loop import (
    ActionRiskClass,
    LocalDeltaScreenTileStream,
    LocalPhysicalBrakeMonitor,
    SafetyCommitBlockedError,
    SpeculativeSafetyGate,
)
from pmtp.pmtp_shm_bus import PmtpShmBus
from pmtp.pmtp_tangent_stream import (
    FRAME_I_FULL,
    FRAME_P_SPARSE,
    StiefelTangentStreamDecoder,
    StiefelTangentStreamEncoder,
    TangentStreamError,
    polar_retract_order4_fp64,
)


def test_hound1_shm_atomic_preempt_and_midflight_steer_preserves_mac64():
    bus = PmtpShmBus(auth_key=b"0123456789abcdef", max_slabs=0)
    slab_id = 0x7701
    try:
        bus.allocate_tensor_slab(slab_id=slab_id, num_elements=64, dtype=np.float64)
        v_init = np.linspace(1.0, 64.0, 64, dtype=np.float64)
        assert bus.publish_snapshot_atomic(slab_id, v_init)

        # Acquire a reader lease on active slot while toggling control signals
        slot, _ = bus.acquire_reader_lease(slab_id)
        t0 = time.perf_counter()
        bus.signal_steer_delta(slab_id)
        p_flag, s_flag, d_flag = bus.poll_control_signals(slab_id)
        dt_us = (time.perf_counter() - t0) * 1e6
        assert not p_flag and s_flag and not d_flag
        assert dt_us < 1000.0  # < 1 ms atomic SHM signal + poll

        # Releasing reader lease MUST NOT clobber STEER_DELTA_BIT, and MAC64 MUST stay valid!
        bus.release_reader_lease(slab_id, slot)
        _, s_after, _ = bus.poll_control_signals(slab_id)
        assert s_after is True
        snap, _ = bus.read_snapshot_private_verified(slab_id, verify_mac=True)
        assert np.array_equal(snap, v_init)

        # Mid-flight steering inside MathesisDuckVM
        vm = MathesisDuckVM()
        prog = (
            "RETRACT_STIEFEL DEST=0x0 D=16 K=2\n"
            "SYMPLECTIC_COVARIANT_UK DEST=0x0 A=0x0 D=16 K=2 THETA=0.05\n"
            "SYMPLECTIC_COVARIANT_UK DEST=0x0 A=0x0 D=16 K=2 THETA=0.05\n"
            "HALT_EQUILIBRIUM\n"
        )
        steered_target = np.eye(16, 2, dtype=np.float64)[:, ::-1]  # swap columns mid-flight
        steer_calls = []

        def _on_steer(step_idx, regs_snapshot):
            steer_calls.append(step_idx)
            return {"0x0": steered_target.tolist()}

        out_regs, receipt = vm.eval_mth(
            prog,
            initial_slabs={"0x0": np.eye(16, 2, dtype=np.float64).tolist()},
            default_d=16,
            default_k=2,
            control_bus=bus,
            control_slab_id=slab_id,
            steer_callback=_on_steer,
        )
        assert receipt.status == "PASS" and "0x0" in out_regs
        assert len(steer_calls) == 1
        assert any(t["op"] == "STEER_DELTA" for t in receipt.trace)
        _, s_cleared, _ = bus.poll_control_signals(slab_id)
        assert s_cleared is False

        # Physical brake monitor trips PREEMPT_ABORT_BIT on mouse movement > deadzone -> DuckVmPreemptedError
        cursor_state = {"pos": (100, 100), "esc": False}
        brake = LocalPhysicalBrakeMonitor(
            bus, slab_id, mouse_deadzone_px=12.0, sensor_fn=lambda: (cursor_state["pos"], cursor_state["esc"])
        )
        assert not brake.check_and_preempt()
        cursor_state["pos"] = (125, 100)  # 25px > 12px deadzone
        assert brake.check_and_preempt()
        assert "PHYSICAL_MOUSE_OVERRIDE" in brake.trip_reason

        with pytest.raises(DuckVmPreemptedError) as exc_info:
            vm.eval_mth(prog, default_d=16, default_k=2, control_bus=bus, control_slab_id=slab_id)
        assert exc_info.value.details["code"] == "PREEMPT_ABORT"
    finally:
        bus.release_all()


def test_hound2_stiefel_tangent_stream_zero_drift_compression_and_adversarial_D1M():
    key16 = b"skydive_stiefel!"
    enc = StiefelTangentStreamEncoder(key16, gop_size=16, top_k_fraction=0.03, max_approx_frob_err=0.05)
    dec = StiefelTangentStreamDecoder(key16)

    rng = np.random.default_rng(20261214)
    D, k = 4096, 8
    X, _ = polar_retract_order4_fp64(rng.standard_normal((D, k)))

    total_wire = 0
    total_dense = 0
    p_frames = 0
    for step in range(16):
        # Localized sparse latent perturbation (realistic active-subspace step)
        if step > 0:
            idx = rng.choice(D, size=32, replace=False)
            X_next = X.copy()
            X_next[idx, :] += 0.015 * rng.standard_normal((32, k))
            X, _ = polar_retract_order4_fp64(X_next)

        pkt = enc.encode(X)
        out = dec.decode(pkt)
        total_wire += out.wire_nbytes
        total_dense += out.dense_nbytes
        if out.frame_kind == FRAME_P_SPARSE:
            p_frames += 1

        # ZERO-DRIFT INVARIANT: Decoder state MUST equal Encoder reference state to 0.0 ULP!
        assert np.array_equal(out.tensor, enc.reference_state), f"Drift detected at step {step}"
        assert out.stiefel_defect <= 1e-14

    assert p_frames == 15
    savings_pct = (1.0 - (total_wire / total_dense)) * 100.0
    assert savings_pct >= 85.0, f"Expected >=85% bandwidth reduction, got {savings_pct:.2f}%"

    # Adversarial 1-bit tamper & packet-drop rejection
    idx = rng.choice(D, size=16, replace=False)
    X_t = X.copy()
    X_t[idx, :] += 0.01
    pkt_valid = enc.encode(X_t)
    bad_pkt = bytearray(pkt_valid)
    bad_pkt[-1] ^= 0x01
    with pytest.raises(TangentStreamError):
        dec.decode(bytes(bad_pkt))

    # Out-of-order / dropped packet rejection (encoder advanced to next seq, decoder did not)
    pkt_next = enc.encode(X_t)
    with pytest.raises(TangentStreamError):
        dec.decode(pkt_next)

    # Asymptotic D = 1,048,576 (>= 10^6) on S^{D-1} + NaN/Inf fail-closed
    D_1m = 1_048_576
    enc_1m = StiefelTangentStreamEncoder(key16, gop_size=8, top_k_fraction=0.001, max_approx_frob_err=0.05)
    dec_1m = StiefelTangentStreamDecoder(key16)
    v0 = np.full((D_1m, 1), 1.0 / math.sqrt(D_1m), dtype=np.float64)
    f0 = dec_1m.decode(enc_1m.encode(v0))
    assert f0.frame_kind == FRAME_I_FULL and f0.stiefel_defect <= 1e-15

    v1 = v0.copy()
    v1[:64, 0] += 1e-4
    v1, _ = polar_retract_order4_fp64(v1)
    f1 = dec_1m.decode(enc_1m.encode(v1))
    assert f1.frame_kind == FRAME_P_SPARSE
    assert f1.compression_ratio >= 500.0
    assert np.array_equal(f1.tensor, enc_1m.reference_state)

    v_nan = v0.copy()
    v_nan[0, 0] = float("nan")
    with pytest.raises(TangentStreamError):
        enc_1m.encode(v_nan)


def test_hound3_speculative_parallel_safety_gate_and_local_1080p_delta_tiles():
    gate = SpeculativeSafetyGate()
    try:
        X_ref = np.eye(64, 4, dtype=np.float64)
        # Safe compute commits without human prompt
        t_safe = gate.submit_speculative("retract_latent_tensor", X_ref, reference_subspace=X_ref)
        res_safe = gate.await_commit(t_safe)
        assert res_safe.risk_class == ActionRiskClass.SAFE_COMPUTE
        assert not res_safe.requires_human_approval

        # Destructive / external action MUST block fail-closed without human_approved=True
        t_risk = gate.submit_speculative("delete_production_archive", X_ref, reference_subspace=X_ref)
        with pytest.raises(SafetyCommitBlockedError):
            gate.await_commit(t_risk, human_approved=False)
        res_approved = gate.await_commit(t_risk, human_approved=True)
        assert res_approved.risk_class == ActionRiskClass.FILE_DELETE

        # Rank-deficient / inadmissible tensor MUST block even if human_approved=True
        X_bad = np.zeros((64, 4), dtype=np.float64)
        t_bad = gate.submit_speculative("safe_op", X_bad)
        with pytest.raises(SafetyCommitBlockedError):
            gate.await_commit(t_bad, human_approved=True)
    finally:
        gate.close()

    # Local 1080p (1080x1920x3 = 6.22 MB) differential 64x64 tile codec in local RAM
    stream = LocalDeltaScreenTileStream(b"local_gui_key_16", tile_size=64)
    frame0 = np.zeros((1080, 1920, 3), dtype=np.uint8)
    frame0[100:300, 200:500, :] = 180
    pkt0 = stream.encode_frame(frame0)
    rec0, dirty0 = stream.decode_frame(pkt0)
    assert np.array_equal(rec0, frame0) and dirty0 > 0

    # Cursor/button update in a single 30x30 region -> <= 4 dirty tiles (< 1% of 6.22 MB raw frame!)
    frame1 = frame0.copy()
    frame1[520:540, 840:860, :] = 255
    pkt1 = stream.encode_frame(frame1)
    rec1, dirty1 = stream.decode_frame(pkt1)
    assert np.array_equal(rec1, frame1)
    assert 1 <= dirty1 <= 4
    assert len(pkt1) < 0.015 * frame1.nbytes

    # 1-bit tamper on tile payload rejected fail-closed by SipHash-2-4 MAC64
    tampered = bytearray(pkt1)
    tampered[-1] ^= 0xFF
    with pytest.raises(RuntimeError):
        stream.decode_frame(bytes(tampered))
