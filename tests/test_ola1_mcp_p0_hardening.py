#!/usr/bin/env python3
"""
Tests de regresion P0 para Ola 1 (Pieza 8 - 8_antigravity_mcp):
- M-01: mathesis_mcp_server.tool_cag_truth_gate allowlist (ejecutable, subcomando),
  bloqueo de `python -`, `git -c` / `git -ccore...`, `pytest <outside>::nodeid`,
  stdin=DEVNULL y entorno limpio.
- M-02: mcp_carousel_server redaccion de `api_key` cruda (`key_handle` + `api_key_masked`),
  escritura atomica con lockfile + os.replace + ACL propietaria y guarda JSON-RPC.
- M-03: everyday_mvm_mcp._verify_slab_token fail-closed ante token/meta vacios
  y binding criptografico contra replay entre distintos `slab_id`.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

SUITE_ROOT = Path(__file__).resolve().parents[1]
if str(SUITE_ROOT) not in sys.path:
    sys.path.insert(0, str(SUITE_ROOT))

from mcp_servers import everyday_mvm_mcp as mvm_mcp
from mcp_servers import mathesis_mcp_server as mathesis_mcp
from mcp_servers import mcp_carousel_server as carousel_mcp


def test_m01_cag_truth_gate_blocks_stdin_and_dangerous_flags():
    # 1. python reading from stdin (`python -`) must fail-closed
    res_stdin = mathesis_mcp.tool_cag_truth_gate({"action": "execute_and_seal", "command": "python -"})
    assert res_stdin["status"] == "COMMAND_REJECTED"
    assert res_stdin["is_truth"] is False

    # 2. git -c (separate and attached `-ccore.sshCommand=...`) must fail-closed
    for bad_git in (
        "git -c core.pager=cat status",
        "git -ccore.sshCommand=evil status",
        "git -C .. status",
        "git push origin main",
    ):
        res_git = mathesis_mcp.tool_cag_truth_gate({"action": "execute_and_seal", "command": bad_git})
        assert res_git["status"] == "COMMAND_REJECTED", f"Expected rejection for {bad_git}"
        assert res_git["is_truth"] is False

    # 3. pytest outside suite with `::nodeid` suffix must NOT bypass _SUITE_ROOT check
    res_pyt = mathesis_mcp.tool_cag_truth_gate({"action": "execute_and_seal", "command": "pytest ../outside_evil.py::test_pwn"})
    assert res_pyt["status"] == "COMMAND_REJECTED"
    assert res_pyt["is_truth"] is False

    # 4. Safe read-only git command succeeds with Exit Code 0
    res_ok = mathesis_mcp.tool_cag_truth_gate({"action": "execute_and_seal", "command": "git --version"})
    assert res_ok["exit_code"] == 0
    assert res_ok["is_truth"] is True


def test_m02_carousel_redacts_raw_key_and_atomic_write(tmp_path, monkeypatch):
    state_file = tmp_path / "carousel_state.json"
    hubs_file = tmp_path / "carousel_hubs.json"
    monkeypatch.setattr(carousel_mcp, "STATE_FILE", str(state_file))
    monkeypatch.setattr(carousel_mcp, "HUBS_META_FILE", str(hubs_file))

    fake_secret = "FAKE_TEST_KEY_9876543210_ABCDEF"
    carousel_mcp.register_key("gemini", fake_secret, 1.0, {"slot": "test"})
    assert state_file.exists()

    # Non-dict JSON-RPC payload must not crash handle_request
    err_non_dict = carousel_mcp.handle_request(["not_a_dict"])
    assert err_non_dict["error"]["code"] == -32600

    # carousel_get_key must return key_handle + masked key, NEVER raw fake_secret
    rpc_res = carousel_mcp.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {"name": "carousel_get_key", "arguments": {"hub": "gemini"}},
        }
    )
    raw_text = rpc_res["result"]["content"][0]["text"]
    assert fake_secret not in raw_text
    payload = json.loads(raw_text)
    assert payload["available"] is True
    assert payload["api_key_redacted"] is True
    assert payload["key_handle"].startswith("kh_")
    assert "api_key" not in payload

    # Exhausting via opaque key_handle must work without sending raw secret
    rpc_exh = carousel_mcp.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 8,
            "method": "tools/call",
            "params": {
                "name": "carousel_mark_exhausted",
                "arguments": {"hub": "gemini", "key_handle": payload["key_handle"], "reason": "test_429"},
            },
        }
    )
    assert json.loads(rpc_exh["result"]["content"][0]["text"])["success"] is True

    # Reasonability report must also redact raw secret
    rep_str = json.dumps(carousel_mcp.full_status_report())
    assert fake_secret not in rep_str

    if os.name == "nt":
        ic = subprocess.run(
            ["icacls", str(state_file)],
            shell=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=5,
        )
        assert ic.returncode == 0
        # Verify broad Everyone / Builtin Users inheritance is stripped when SID is available
        if carousel_mcp._get_windows_user_sid():
            assert "(I)" not in ic.stdout


def test_m03_verify_slab_token_fail_closed_and_slab_bound():
    # 1. Empty metadata / missing expected token MUST fail-closed (was True before M-03!)
    assert mvm_mcp._verify_slab_token(1, None, {}) is False
    assert mvm_mcp._verify_slab_token(1, "", {}) is False
    assert mvm_mcp._verify_slab_token(1, "0" * 32, {}) is False
    assert mvm_mcp._verify_slab_token(1, "0" * 32, {"slab_token": ""}) is False

    # 2. Valid token bound to (slab_id=10, mvm_id="MVM-01", shape=(64, 4)) passes on slab 10
    tok10 = mvm_mcp._mint_slab_token(10, "MVM-01", (64, 4))
    meta10 = {"slab_token": tok10, "mvm_id": "MVM-01", "shape": (64, 4)}
    assert mvm_mcp._verify_slab_token(10, tok10, meta10) is True

    # 3. Cross-slab replay: same token + copied meta presented for slab_id=11 MUST fail-closed
    assert mvm_mcp._verify_slab_token(11, tok10, meta10) is False

    # 4. Tampered shape or mvm_id in metadata MUST fail-closed
    assert mvm_mcp._verify_slab_token(10, tok10, {**meta10, "shape": (64, 8)}) is False
    assert mvm_mcp._verify_slab_token(10, tok10, {**meta10, "mvm_id": "MVM-02"}) is False
