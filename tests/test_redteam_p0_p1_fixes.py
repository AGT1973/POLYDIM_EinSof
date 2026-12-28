import gc
import time
import tomllib
import uuid
from pathlib import Path

import numpy as np
import pytest

from pmtp.pmtp_admissibility import PmtpAdmissibilityGate
from pmtp.pmtp_shm_bus import PmtpShmBus

_HAS_DLPACK_1_0 = tuple(int(x) for x in np.__version__.split(".")[:2]) >= (2, 1)


def _unique_prefix() -> str:
    return "rtfix_" + uuid.uuid4().hex[:8]


def _slot_readers(hdr, slot: int) -> int:
    if slot == 0:
        return hdr.state_and_readers & 0xFFFFFFFF
    return (hdr.state_and_readers >> 32) & 0x7FFFFFFF


def test_rt12_double_buffer_rotation_during_lease_and_tamper_detection():
    bus = PmtpShmBus(prefix=_unique_prefix(), lease_ttl_seconds=30.0)
    try:
        sid = 1
        v1 = np.arange(16, dtype=np.float64) + 1.0
        v2 = np.arange(16, dtype=np.float64) + 100.0
        bus.allocate_tensor_slab(sid, 16, np.float64)
        assert bus.publish_snapshot_atomic(sid, v1) is True

        with bus.get_zero_copy_dlpack_tensor(sid) as arr:
            leased_slot = arr._leased_slot
            leased_gen = arr._generation
            np.testing.assert_allclose(arr, v1)

            # Writer legitimately swaps active_slot to the inactive slot while reader holds lease
            assert bus.publish_snapshot_atomic(sid, v2) is True
            hdr_now = bus.read_header(sid)
            assert hdr_now.active_slot == 1 - leased_slot
            assert hdr_now.generation == leased_gen + 1

        # Fresh read gets v2 cleanly
        snap, gen2 = bus.read_snapshot_private_verified(sid)
        assert gen2 == leased_gen + 1
        np.testing.assert_allclose(snap, v2)

        # Actual payload tampering inside the leased slot MUST still fail MAC verification on exit
        with pytest.raises(PermissionError, match="PMTP MAC authentication failure"):
            with bus.get_zero_copy_dlpack_tensor(sid) as arr_tamper:
                shm = bus.slabs[sid]["shm"]
                off = arr_tamper._slot_offset
                shm.buf[off : off + 8] = b"\xff" * 8
    finally:
        bus.release_all()


@pytest.mark.skipif(not _HAS_DLPACK_1_0, reason="DLPack 1.0 zero-copy read-only export requires NumPy >= 2.1")
def test_rt13_dlpack_consumer_retains_lease_until_garbage_collected():
    bus = PmtpShmBus(prefix=_unique_prefix(), lease_ttl_seconds=30.0)
    try:
        sid = 2
        v1 = np.full(16, 7.0, dtype=np.float64)
        bus.allocate_tensor_slab(sid, 16, np.float64)
        assert bus.publish_snapshot_atomic(sid, v1) is True

        with bus.get_zero_copy_dlpack_tensor(sid) as arr:
            leased_slot = arr._leased_slot
            ext_view = np.from_dlpack(arr)
            assert np.shares_memory(arr, ext_view)
            assert _slot_readers(bus.read_header(sid), leased_slot) == 1

        # Lease MUST remain pinned while ext_view is alive outside `with`
        assert _slot_readers(bus.read_header(sid), leased_slot) == 1
        assert float(ext_view[0]) == 7.0

        del ext_view
        gc.collect()

        # Once consumer tensor is collected, reader count drops back to 0
        assert _slot_readers(bus.read_header(sid), leased_slot) == 0
    finally:
        bus.release_all()


def test_rt05_watchdog_quarantines_corrupt_header_without_destroying_shm():
    bus = PmtpShmBus(prefix=_unique_prefix(), lease_ttl_seconds=0.05)
    bus.stop_watchdog()
    try:
        sid = 3
        bus.allocate_tensor_slab(sid, 16, np.float64)
        assert bus.publish_snapshot_atomic(sid, np.ones(16, dtype=np.float64)) is True

        # Corrupt magic bytes in SHM header and age slab past TTL
        shm = bus.slabs[sid]["shm"]
        shm.buf[0:4] = b"\x00\x00\x00\x00"
        bus.slabs[sid]["acquired_at"] = time.monotonic() - 10.0
        bus.slabs[sid]["last_activity_at"] = time.monotonic() - 10.0
        bus.slabs[sid]["last_activity_ns"] = time.time_ns() - 60_000_000_000

        bus._watchdog_gc()
        info = bus.slabs[sid]
        assert info.get("quarantined") is True
        assert info.get("released", False) is False
        # Payload in slot 1 was NOT zeroized
        payload_off = 64 + info["payload_bytes"]
        assert bytes(shm.buf[payload_off : payload_off + 8]) != b"\x00" * 8

        # reap_expired_leases must also skip quarantined slabs without destroying
        assert bus.reap_expired_leases() == 0
        assert info.get("quarantined") is True
    finally:
        bus.release_all()


def test_rt11_admissibility_accepts_identity_anchor_and_rejects_rank_deficient():
    gate = PmtpAdmissibilityGate()

    ok_id, metrics_id, reason_id = gate.validate_anchor_spectrum(np.eye(4))
    assert ok_id is True
    assert reason_id == "ANCHOR_SPECTRUM_OK"
    assert metrics_id["cond"] == pytest.approx(1.0)

    # Opt-in strict singular-value separation remains available
    ok_strict, _, _ = gate.validate_anchor_spectrum(np.eye(4), require_distinct_sv=True)
    assert ok_strict is False

    # Rank-deficient operator still rejected
    ok_rank, _, reason_rank = gate.validate_anchor_spectrum(np.diag([1.0, 0.0, 1.0, 1.0]))
    assert ok_rank is False
    assert "RANK_DEFICIENT" in reason_rank

    U = np.eye(6, 3)
    verdict = gate.evaluate(U, reference=U, anchor_operator=np.eye(3), mode="basis_fixed")
    assert verdict.admitted is True
    assert verdict.gate3_semantic_aligned is True


def test_rt16_pyproject_includes_polydim_package():
    root = Path(__file__).resolve().parents[1]
    data = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    includes = data["tool"]["setuptools"]["packages"]["find"]["include"]
    assert "polydim*" in includes

    setuptools = pytest.importorskip("setuptools")
    pkgs = setuptools.find_packages(where=str(root), include=includes)
    assert "polydim" in pkgs
    assert "pmtp" in pkgs


def test_rt14_header_64b_discriminator_and_transcode_to_pmtp_bus():
    from pmtp.pmtp_types import (
        HEADER_COMPACT_SIZE,
        PMTP_ABI_KIND_ATELIER,
        PMTP_ABI_KIND_COMPACT,
        derive_pmtp_key16,
        inspect_header_64b,
        pack_atelier_slab,
        transcode_atelier_slab_to_pmtp_bus,
    )

    key16 = derive_pmtp_key16(b"rt14_test_secret_material_2026_32b")
    # Edge case D=1, k=8 mimics PmtpCompactHeader version=1, dtype_id=0, active_slot=1
    mat = np.arange(8, dtype=np.float64).reshape(1, 8)
    atelier_blob = pack_atelier_slab(mat.tobytes(), D=1, k=8, auth_key16=key16, isometry_error=1e-16)

    kind_a, hdr_a = inspect_header_64b(atelier_blob)
    assert kind_a == PMTP_ABI_KIND_ATELIER
    assert hdr_a.D == 1 and hdr_a.k == 8

    # With finite non-tiny isometry_error, uint64 bit-pattern exceeds PMTP_MAX_ELEMENTS so even 64B resolves
    kind_hdr_only, _ = inspect_header_64b(atelier_blob[:HEADER_COMPACT_SIZE])
    assert kind_hdr_only == PMTP_ABI_KIND_ATELIER

    # Synthetic 64B header whose bytes [16..24) decode as both valid num_elements=8 and finite double MUST fail-closed
    import struct
    ambiguous_iso = struct.unpack("<d", struct.pack("<Q", 8))[0]
    ambiguous_64b = pack_atelier_slab(mat.tobytes(), D=1, k=8, auth_key16=key16, isometry_error=ambiguous_iso)[:HEADER_COMPACT_SIZE]
    with pytest.raises(ValueError, match="Ambiguous 64B PMTP header"):
        inspect_header_64b(ambiguous_64b)

    bus = PmtpShmBus(prefix=_unique_prefix(), max_slabs=4, max_dim=64, auth_key=b"rt14_bus_secret")
    try:
        hdr_bridge, uri = transcode_atelier_slab_to_pmtp_bus(atelier_blob, bus, slab_id=1, auth_key16=key16)
        assert hdr_bridge.D == 1 and uri.startswith("pmtp_shm://")
        snap, _ = bus.read_snapshot_private_verified(1)
        np.testing.assert_allclose(snap.reshape(1, 8), mat)

        shm_buf = bus.slabs[1]["shm"].buf
        shm_bytes = bytes(shm_buf[: HEADER_COMPACT_SIZE + 2 * 8 * 8])
        kind_c, hdr_c = inspect_header_64b(shm_bytes)
        assert kind_c == PMTP_ABI_KIND_COMPACT
        assert hdr_c.slab_id == 1

        tampered = bytearray(atelier_blob)
        tampered[-1] ^= 0x01
        with pytest.raises(PermissionError):
            transcode_atelier_slab_to_pmtp_bus(bytes(tampered), bus, slab_id=2, auth_key16=key16)
    finally:
        bus.release_all()


def test_rt15_polydim_bus_common_transport_inprocess_and_pmtp_shm():
    from polydim.bus import Bus, InProcessTransport, PmtpShmTransport, TensorTransport
    from polydim.tensor import Tensor

    assert isinstance(InProcessTransport(), TensorTransport)
    assert Bus.transport_kind() == "in_process"

    shm_transport = Bus.use_shm_backend(prefix=_unique_prefix(), max_slabs=8, max_dim=128)
    try:
        assert isinstance(shm_transport, TensorTransport)
        assert Bus.transport_kind() == "pmtp_shm"
        mat = np.eye(4, dtype=np.float64)
        msg = Bus.publish("rt15_eye", Tensor(mat))
        assert msg.sequence >= 1
        assert "rt15_eye" in Bus.list_slabs()
        got = Bus.get("rt15_eye")
        assert got is not None
        np.testing.assert_allclose(got.numpy(), mat)
    finally:
        Bus.use_inprocess_backend()
        assert Bus.transport_kind() == "in_process"


def test_redteam_audit_mcp_fail_closed_hardening():
    import mathesis_mcp_server as m_mcp
    from mcp_servers import everyday_mvm_mcp as e_mcp

    # 1. Missing/None/forged slab_token MUST be rejected; HMAC-bound minted token passes
    assert e_mcp._verify_slab_token(1, None, {"slab_token": "deadbeef" * 4}) is False
    assert e_mcp._verify_slab_token(1, "", {"slab_token": "deadbeef" * 4}) is False
    assert e_mcp._verify_slab_token(1, "deadbeef" * 4, {"slab_token": "deadbeef" * 4}) is False
    minted_rt = e_mcp._mint_slab_token(1, "MVM-RT", (64, 4))
    meta_rt = {"slab_token": minted_rt, "mvm_id": "MVM-RT", "shape": (64, 4)}
    assert e_mcp._verify_slab_token(1, minted_rt, meta_rt) is True
    assert e_mcp._verify_slab_token(2, minted_rt, meta_rt) is False

    # 2. Ollama embed URL anti-SSRF validation
    assert e_mcp._is_allowed_embed_url("http://192.168.100.21:11434/api/embeddings") is True
    assert e_mcp._is_allowed_embed_url("http://127.0.0.1:11434/api/embeddings") is True
    assert e_mcp._is_allowed_embed_url("https://embed.example.org/api/embeddings") is True
    assert e_mcp._is_allowed_embed_url("http://8.8.8.8:8080/leak") is False
    assert e_mcp._is_allowed_embed_url("http://169.254.169.254/latest/meta-data/") is False
    assert e_mcp._is_allowed_embed_url("file:///etc/passwd") is False

    # 3. mathesis_mcp_server peer_host allowlist + source size cap
    res_bad_peer = m_mcp.tool_pmtp_mcp_bridge({
        "action": "write",
        "slab_id": "rt_audit_peer",
        "vector": [1.0, 0.0, 0.0],
        "peer_host": "8.8.8.8",
        "peer_port": 9999,
    })
    assert res_bad_peer["status"] == "ERROR" and res_bad_peer["exit_code"] == 1

    res_meta_peer = m_mcp.tool_pmtp_mcp_bridge({
        "action": "write",
        "slab_id": "rt_audit_meta",
        "vector": [1.0, 0.0, 0.0],
        "peer_host": "169.254.169.254",
        "peer_port": 80,
    })
    assert res_meta_peer["status"] == "ERROR" and res_meta_peer["exit_code"] == 1

    res_big_mth = m_mcp.tool_compile_mathesis({
        "source_code": "A" * (m_mcp.MAX_MTH_SOURCE_BYTES + 16),
    })
    assert res_big_mth["status"] == "ERROR" and res_big_mth["exit_code"] == 1
