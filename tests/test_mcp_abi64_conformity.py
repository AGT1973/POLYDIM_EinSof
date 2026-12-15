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


def test_duckvm_assert_stiefel_enforces_unnormalized_frobenius_norm():
    vm = MathesisDuckVM()
    # 4 columns perturbed by 9e-13 => raw ||X^T X - I_4||_F ~= 3.6e-12 > 1e-12 (whereas /4 would be 9e-13 <= 1e-12)
    X_sneaky = np.zeros((8, 4), dtype=np.float64)
    for j in range(4):
        X_sneaky[j, j] = 1.0 + 9.0e-13
    with pytest.raises(Exception):
        vm.execute("DEF R0\nASSERT_STIEFEL R0 1e-12\nOUTPUT R0\nHALT_EQUILIBRIUM", {"R0": X_sneaky.tolist()})
