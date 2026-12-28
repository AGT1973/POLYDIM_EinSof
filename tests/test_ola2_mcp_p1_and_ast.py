#!/usr/bin/env python3
"""
Tests de regresion P1 para Ola 2 (M-04, M-05, M-06, M-07):
- M-04: JSON-RPC 2.0 `isinstance(req, dict)` + cota `MAX_RPC_LINE_BYTES` en los 6 servidores MCP.
- M-05: Escaneo AST global sobre Piezas 1-8 detectando `os.system` (con alias), `os.popen`,
  `subprocess.Popen(..., shell=True)` y evasion `getattr(os, 'system')` / `getattr(builtins, 'eval')`.
- M-06: Cotas pre-reserva `D * k` y `num_anchors` en `polydim_einsof_mcp`, `everyday_mvm_mcp`, `polydim_mcp_unified`.
- M-07: `suite_bridge_mcp` SHM unico con `try/finally` y framing JSON-RPC limpio sin `print()` suelto.
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

SUITE_ROOT = Path(__file__).resolve().parents[1]
if str(SUITE_ROOT) not in sys.path:
    sys.path.insert(0, str(SUITE_ROOT))

import audit_zero_trust_ast as ast_auditor
from mcp_servers import everyday_mvm_mcp as mvm_mcp
from mcp_servers import mathesis_mcp_server as mathesis_mcp
from mcp_servers import mcp_carousel_server as carousel_mcp
from mcp_servers import polydim_einsof_mcp as einsof_mcp
from mcp_servers import polydim_mcp_unified as unified_mcp
from mcp_servers import suite_bridge_mcp as bridge_mcp


def test_m04_jsonrpc_non_dict_and_max_rpc_bytes_all_servers(monkeypatch):
    # 1. All 6 servers define 1 MiB MAX_RPC_LINE_BYTES
    for mod in (mathesis_mcp, mvm_mcp, carousel_mcp, einsof_mcp, unified_mcp, bridge_mcp):
        assert getattr(mod, "MAX_RPC_LINE_BYTES", 0) == 1024 * 1024

    # 2. unified_mcp.handle_request(["not_a_dict"]) used to raise AttributeError; now returns -32600
    buf = io.StringIO()
    monkeypatch.setattr(mvm_mcp, "_REAL_STDOUT", buf)
    unified_mcp.handle_request(["not_a_dict"])  # type: ignore[arg-type]
    resp = json.loads(buf.getvalue().strip())
    assert resp["error"]["code"] == -32600

    # 3. Oversized line (> 1 MiB without newline) in unified_mcp.main() returns -32600 and recovers next line
    buf2 = io.StringIO()
    monkeypatch.setattr(mvm_mcp, "_REAL_STDOUT", buf2)
    oversized = ("A" * (unified_mcp.MAX_RPC_LINE_BYTES + 128)) + "\n"
    valid_ping = json.dumps({"jsonrpc": "2.0", "id": 99, "method": "ping"}) + "\n"
    monkeypatch.setattr(sys, "stdin", io.StringIO(oversized + valid_ping))
    unified_mcp.main()
    lines = [json.loads(x) for x in buf2.getvalue().strip().splitlines()]
    assert len(lines) == 2
    assert lines[0]["error"]["code"] == -32600
    assert lines[1]["id"] == 99 and lines[1]["result"] == {}


def test_m05_ast_scanner_catches_aliases_popen_and_getattr():
    samples = [
        ("import os as _o\n_o.system('whoami')\n", "os_system"),
        ("import os\nos.popen('id')\n", "os_popen"),
        ("import subprocess as sp\nsp.Popen(['cmd'], shell=True)\n", "shell=True"),
        ("import os\ngetattr(os, 'system')('id')\n", "getattr_evasion:system"),
        ("import builtins\ngetattr(builtins, 'eval')('1+1')\n", "getattr_evasion:eval"),
        ("import subprocess\nflag = True\nsubprocess.run(['git'], shell=flag)\n", "non_constant_shell_kwarg"),
    ]
    for bad_code, expected_tag in samples:
        viols = ast_auditor.scan_python_tree_zero_trust(bad_code, "synthetic.py", enforce_pinned_importlib=True)
        assert any(expected_tag in v for v in viols), f"Expected {expected_tag} in {viols}"

    # Safe platform.system() and subprocess.Popen(..., shell=False) must NOT false-positive
    safe_code = (
        "import platform, subprocess\n"
        "s = platform.system()\n"
        "p = subprocess.Popen(['git', '--version'], shell=False)\n"
    )
    assert ast_auditor.scan_python_tree_zero_trust(safe_code, "safe.py", enforce_pinned_importlib=True) == []


def test_m06_pre_allocation_bounds_prevent_oom(monkeypatch):
    # 1. everyday_mvm_mcp huge D / k rejected before VM allocation
    r_mvm = mvm_mcp.tool_mvm_duck_eval_mth({"source_code": "HALT_EQUILIBRIUM", "default_d": 100000, "default_k": 64})
    assert r_mvm["status"] == "ERROR" and r_mvm["exit_code"] == 1

    # 2. polydim_mcp_unified huge dim_d rejected cleanly
    r_uni = unified_mcp.tool_mathesis_duck_eval({"mth_source": "HALT_EQUILIBRIUM", "dim_d": 50000, "rank_k": 8})
    assert r_uni["ok"] is False and r_uni["error"]["code"] == "INVALID_DIMENSIONS"

    # 3. polydim_einsof_mcp procrustes_anchor_align huge num_anchors rejected before standard_normal
    buf = io.StringIO()
    monkeypatch.setattr(einsof_mcp, "_REAL_STDOUT", buf)
    einsof_mcp.handle_json_rpc(
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 42,
                "method": "tools/call",
                "params": {
                    "name": "procrustes_anchor_align",
                    "arguments": {"dim_d": 1024, "dim_k": 16, "num_anchors": 500000},
                },
            }
        )
    )
    rpc_out = json.loads(buf.getvalue().strip())
    assert rpc_out["result"]["isError"] is True
    inner = json.loads(rpc_out["result"]["content"][0]["text"])
    assert inner["status"] == "ERROR" and inner["exit_code"] == 1


def test_m07_suite_bridge_shm_cleanup_and_stdio_rpc(monkeypatch):
    shm_res = bridge_mcp._probe_shm_support()
    assert shm_res["shared_memory_ok"] is True

    out_buf = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out_buf)
    bridge_mcp.handle_request(["bad_batch_or_non_dict"])
    bridge_mcp.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "check_shm_support", "arguments": {}},
        }
    )
    resps = [json.loads(x) for x in out_buf.getvalue().strip().splitlines()]
    assert resps[0]["error"]["code"] == -32600
    assert json.loads(resps[1]["result"]["content"][0]["text"])["shared_memory_ok"] is True
