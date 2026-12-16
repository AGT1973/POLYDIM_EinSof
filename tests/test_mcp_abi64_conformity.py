"""Permanent CI regression suite for Deep Council 2026-12-14 P1/P2 audit gates:
1. Cross-module 64B AtelierSlabHeader ABI + SipHash-2-4 MAC64 producer->consumer parity (root & mcp_servers MCPs).
2. Fail-closed tool_compile_mathesis when compiler is unavailable (non-zero exit_code, no fake STAGED success).
3. Unnormalized Frobenius norm ||X^T X - I_k||_F in MathesisDuckVM ASSERT_STIEFEL (no hidden /k relaxation).
"""
import os
import pathlib
import numpy as np
import pytest

import mathesis_mcp_server as mcp_root
from mcp_servers import mathesis_mcp_server as mcp_sub
from pmtp.pmtp_types import inspect_header_64b, verify_atelier_slab_mac64
from einsof_mvm_lab.mathesis_duck_vm import MathesisDuckVM


def _as_ok(res) -> bool:
    return res[0] if isinstance(res, tuple) else bool(res)


@pytest.mark.parametrize("label,mod", [("root", mcp_root), ("mcp_servers", mcp_sub)])
def test_cross_module_abi64_producer_consumer_and_tamper_rejection(label: str, mod):
    slab_id = f"ci_abi64_{label}"
    res_w = mod.tool_pmtp_mcp_bridge({"action": "write", "slab_id": slab_id, "vector": [1.0, 0.0, 0.0, 0.0]})
    assert res_w.get("exit_code") == 0 and res_w.get("slab_path"), f"{label} write failed: {res_w}"
    spath = pathlib.Path(res_w["slab_path"])
    try:
        raw = spath.read_bytes()
        assert len(raw) == 64 + 32
        assert _as_ok(inspect_header_64b(raw[:64]))
        key16 = mod.get_mcp_auth_key16()
        assert _as_ok(verify_atelier_slab_mac64(raw, key16))

        res_r = mod.tool_pmtp_mcp_bridge({"action": "read", "slab_id": slab_id})
        assert res_r.get("exit_code") == 0
        assert res_r.get("integrity") == "SIPHASH24_MAC64_VERIFIED"

        tampered = bytearray(raw)
        tampered[64] ^= 0x01
        assert not _as_ok(verify_atelier_slab_mac64(bytes(tampered), key16))
    finally:
        if spath.exists():
            spath.unlink()


@pytest.mark.parametrize("label,mod", [("root", mcp_root), ("mcp_servers", mcp_sub)])
def test_compile_mathesis_fail_closed_when_compiler_missing(monkeypatch, label: str, mod):
    orig_exists = os.path.exists
    monkeypatch.setattr(os.path, "exists", lambda p: False if "mthc.py" in str(p) else orig_exists(p))
    res = mod.tool_compile_mathesis({"mth_code": "MODULE test {}", "module_name": "test_mod"})
    assert res["exit_code"] != 0
    assert "STAGED" not in str(res.get("status", ""))


@pytest.mark.parametrize("label,mod", [("root", mcp_root), ("mcp_servers", mcp_sub)])
def test_stiefel_project_rejects_oversized_bytes_before_allocation(label: str, mod):
    """H-01: D=16384, k=16384 cabe en MAX_DIM_D pero supera MAX_SLAB_BYTES (2.14 GB); debe fallar antes de asignar RAM."""
    res = mod.tool_stiefel_project({"D": 16384, "k": 16384})
    assert res["exit_code"] != 0
    assert res["status"] == "ERROR"


def test_native_siphash_manifest_rejects_tampered_binary(tmp_path, monkeypatch):
    """H-05: Un binario nativo alterado o ausente en el manifesto SHA-256 debe ser rechazado antes de ctypes.CDLL."""
    import pmtp.pmtp_types as pt

    fake_dll = tmp_path / "atelier_siphash.dll"
    fake_dll.write_bytes(b"TAMPERED_BINARY_PAYLOAD")
    (tmp_path / "atelier_siphash_manifest.json").write_text(
        '{"atelier_siphash.dll": "' + ("0" * 64) + '"}', encoding="utf-8"
    )
    assert pt._verify_native_manifest_sha256(str(fake_dll), "atelier_siphash.dll", str(tmp_path)) is False


def test_symplectic_polar_retract_unitary_and_j_antilinear_rejection():
    """Verifica U(n,k) Frobenius defects y rechazo fail-closed cuando U0=V0=0."""
    from pmtp.pmtp_stiefel import PmtpStiefelAdapter

    rng = np.random.default_rng(7)
    X_ok = rng.standard_normal((16, 8))
    res = PmtpStiefelAdapter.symplectic_polar_retract(X_ok)
    assert res["status"] == "CERTIFIED_SYMPLECTIC_STIEFEL"
    assert res["stiefel_defect"] <= 1e-14
    assert res["symplectic_defect"] <= 1e-14
    assert res["closed_form_inverse_defect"] <= 1e-14

    # Entrada puramente J-antilineal (D=-A, B=C) => U0=V0=0 => rechazo fail-closed
    X_anti = np.block([[np.eye(4), np.zeros((4, 4))], [np.zeros((4, 4)), -np.eye(4)]])
    with pytest.raises(ValueError, match="Proyección simpléctica singular"):
        PmtpStiefelAdapter.symplectic_polar_retract(X_anti)


def test_duckvm_assert_stiefel_enforces_unnormalized_frobenius_norm():
    vm = MathesisDuckVM()
    # 4 columns perturbed by 9e-13 => raw ||X^T X - I_4||_F ~= 3.6e-12 > 1e-12 (whereas /4 would be 9e-13 <= 1e-12)
    X_sneaky = np.zeros((8, 4), dtype=np.float64)
    for j in range(4):
        X_sneaky[j, j] = 1.0 + 9.0e-13
    with pytest.raises(Exception):
        vm.execute("DEF R0\nASSERT_STIEFEL R0 1e-12\nOUTPUT R0\nHALT_EQUILIBRIUM", {"R0": X_sneaky.tolist()})


def test_mcp_root_shim_reexports_legacy_symbols():
    """Council regression test: root mathesis_mcp_server.py shim must expose canonical hardened symbols."""
    import mathesis_mcp_server as root_mod
    required = [
        "sanitize_slab_id",
        "get_safe_slab_path",
        "atomic_write_bytes",
        "_validate_peer_endpoint",
        "get_mcp_auth_key16",
        "pack_pmtp_slab",
        "stiefel_polar_retraction_order4",
        "SLAB_DIR",
        "MAX_SLAB_BYTES",
    ]
    for sym in required:
        assert hasattr(root_mod, sym), f"Missing re-exported symbol in root shim: {sym}"


def test_mcp_validate_peer_endpoint_rejects_unspecified_ips():
    """Council security regression: 0.0.0.0 and :: must be rejected despite ip.is_private==True in Python."""
    import mathesis_mcp_server as m
    ok0, _ = m._validate_peer_endpoint("0.0.0.0", 9999)
    ok6, _ = m._validate_peer_endpoint("::", 9999)
    ok_loop, _ = m._validate_peer_endpoint("127.0.0.1", 9999)
    assert not ok0
    assert not ok6
    assert ok_loop


def test_mcp_auth_key16_atomic_no_toctou_race(tmp_path, monkeypatch):
    """Council concurrency regression: simultaneous get_mcp_auth_key16() calls must converge to one 16B key."""
    import concurrent.futures
    import mathesis_mcp_server as m

    monkeypatch.delenv("PMTP_SHM_KEY", raising=False)
    monkeypatch.delenv("PMTP_AUTH_KEY", raising=False)
    monkeypatch.setattr(m, "SLAB_DIR", tmp_path)
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        keys = list(ex.map(lambda _: m.get_mcp_auth_key16(), range(16)))
    assert len(set(keys)) == 1
    assert len(keys[0]) == 16

