"""Deep Council 2026-12-21 Phase 1 verification tests (ABI v2 128B, Persistent Anti-Replay, Native Loader TOCTOU/Trust-Root)."""
from __future__ import annotations

import hashlib
import json
import os
import struct
import sys
from pathlib import Path

import pytest

from pmtp.native_loader import load_verified_cdll, verify_native_sha256
from pmtp.pmtp_types import (
    ATELIER_HEADER_128B_SIZE,
    PMTP_ABI_V2_VERSION,
    PMTP_MAGIC_ATELIER_V2,
    AtelierSlabHeaderV2,
    PersistentPmtpReplayWindow,
    pack_atelier_slab,
    pack_atelier_slab_v2,
    verify_atelier_slab_v2_anti_replay,
    verify_atelier_slab_v2_mac64,
)


def test_abi_v2_128b_size_magic_and_mac_separation() -> None:
    key16 = b"0123456789abcdef"
    D, k = 8, 2
    payload = struct.pack(f"<{D * k}d", *[float(i) * 0.25 for i in range(D * k)])

    slab = pack_atelier_slab_v2(
        payload, D, k, key16,
        isometry_error=1.5e-16,
        latency_us=12.5,
        heartbeat_ns=1_700_000_000_000_000_000,
        boot_id_nonce=0xCAFEBABE12345678,
        sequence_auth=7,
    )
    assert len(slab) == ATELIER_HEADER_128B_SIZE + len(payload)
    ok, hdr = verify_atelier_slab_v2_mac64(slab, key16)
    assert ok is True
    assert hdr.magic == PMTP_MAGIC_ATELIER_V2
    assert hdr.version == PMTP_ABI_V2_VERSION
    assert hdr.sequence_auth == 7

    # Mutating cache line 1 [64..128) (seqlock/readers/flags) MUST preserve MAC64 validity
    mutated_line1 = bytearray(slab)
    struct.pack_into("<QQQ", mutated_line1, 64, 99, 4, 0xABCD)
    ok_mut, hdr_mut = verify_atelier_slab_v2_mac64(bytes(mutated_line1), key16)
    assert ok_mut is True
    assert hdr_mut.seqlock == 99
    assert hdr_mut.active_readers == 4
    assert hdr_mut.flags == 0xABCD

    # Mutating ANY immutable field in [0..56) or payload MUST fail closed
    for offset in (0, 4, 8, 12, 16, 24, 32, 40, 48, 128):
        tampered = bytearray(slab)
        tampered[offset] ^= 0x01
        ok_bad, _ = verify_atelier_slab_v2_mac64(bytes(tampered), key16)
        assert ok_bad is False, f"Tamper at byte {offset} was not rejected"

    # Mixed v1 header MUST fail closed under v2 verifier
    v1_slab = pack_atelier_slab(payload, D, k, key16, sequence=7)
    ok_v1, _ = verify_atelier_slab_v2_mac64(v1_slab, key16)
    assert ok_v1 is False


def test_persistent_anti_replay_survives_restart_and_clock_rollback(tmp_path: Path) -> None:
    key16 = b"fedcba9876543210"
    payload = struct.pack("<4d", 1.0, 0.0, 0.0, 1.0)
    state_file = tmp_path / "replay_state.json"

    w1 = PersistentPmtpReplayWindow(str(state_file))
    s1 = pack_atelier_slab_v2(
        payload, 4, 1, key16, heartbeat_ns=2000, boot_id_nonce=0x1111, sequence_auth=1
    )
    ok, _, reason = verify_atelier_slab_v2_anti_replay(s1, key16, w1, channel_id="ch0")
    assert ok is True, reason

    # Simulate verifier restart (fresh window object loading persisted JSON)
    w2 = PersistentPmtpReplayWindow(str(state_file))
    ok_dup, _, reason_dup = verify_atelier_slab_v2_anti_replay(s1, key16, w2, channel_id="ch0")
    assert ok_dup is False and "REPLAY" in reason_dup

    # Advance sequence within same epoch
    s2 = pack_atelier_slab_v2(
        payload, 4, 1, key16, heartbeat_ns=2000, boot_id_nonce=0x1111, sequence_auth=2
    )
    ok2, _, _ = verify_atelier_slab_v2_anti_replay(s2, key16, w2, channel_id="ch0")
    assert ok2 is True

    # Clock rollback / new boot_id retires previous epoch
    s3 = pack_atelier_slab_v2(
        payload, 4, 1, key16, heartbeat_ns=1500, boot_id_nonce=0x2222, sequence_auth=1
    )
    ok3, _, _ = verify_atelier_slab_v2_anti_replay(s3, key16, w2, channel_id="ch0")
    assert ok3 is True

    # Re-opening retired epoch after restart MUST fail closed
    w3 = PersistentPmtpReplayWindow(str(state_file))
    s_old = pack_atelier_slab_v2(
        payload, 4, 1, key16, heartbeat_ns=2000, boot_id_nonce=0x1111, sequence_auth=99
    )
    ok_old, _, _ = verify_atelier_slab_v2_anti_replay(s_old, key16, w3, channel_id="ch0")
    assert ok_old is False

    # Boot ID mismatch pin MUST fail closed
    ok_pin, _, reason_pin = verify_atelier_slab_v2_anti_replay(
        s3, key16, w3, channel_id="ch1", expected_boot_id_nonce=0x9999
    )
    assert ok_pin is False and "BOOT_ID_MISMATCH" in reason_pin


def test_native_loader_detached_manifest_and_fail_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dll = tmp_path / "sample.bin"
    raw = b"MZ-dummy-payload-not-a-real-dll"
    fake_dll.write_bytes(raw)
    digest = hashlib.sha256(raw).hexdigest()

    detached_dir = tmp_path / "trusted_root"
    detached_dir.mkdir()
    manifest = detached_dir / "manifest.json"
    manifest.write_text(json.dumps({fake_dll.name: digest}), encoding="utf-8")

    # Detached manifest via env var
    monkeypatch.setenv("PMTP_NATIVE_MANIFEST_PATH", str(manifest))
    ok, resolved, reason = verify_native_sha256(fake_dll, strict=True)
    assert ok is True and reason == "OK" and resolved == fake_dll.resolve()

    # CDLL(None) excluded
    with pytest.raises(ValueError):
        verify_native_sha256(None)  # type: ignore[arg-type]

    # Tampered file rejected
    fake_dll.write_bytes(raw + b"!")
    with pytest.raises(PermissionError):
        load_verified_cdll(fake_dll, strict=True)

    # Restore valid bytes, verify Authenticode opt-in fails closed on unsigned dummy file on Windows
    fake_dll.write_bytes(raw)
    if sys.platform == "win32":
        with pytest.raises(PermissionError, match="Authenticode"):
            verify_native_sha256(fake_dll, strict=True, require_authenticode=True)


def test_shm_bus_cross_process_lock_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    import pmtp.pmtp_shm_bus as shm_mod
    from pmtp.pmtp_shm_bus import PmtpShmBus

    bus = PmtpShmBus(max_slabs=2, max_dim=16)
    try:
        slab_id = 999999
        bus.slabs[slab_id] = {"lock_fd": 999}
        monkeypatch.setattr(shm_mod, "fcntl", None)
        monkeypatch.setattr(shm_mod, "msvcrt", None)
        with pytest.raises(RuntimeError, match="Fail-closed: sin backend de lock"):
            with bus._slab_guard(slab_id):
                pass
    finally:
        bus.slabs.pop(999999, None)
        bus.release_all()
