"""End-to-end stdio JSON-RPC 2.0 test for talos_tap_mcp.py (including real MathesisDuckVM)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

SERVER = Path(__file__).resolve().parent / "talos_tap_mcp.py"


def _rpc_batch(requests):
    payload = "\n".join(json.dumps(r) for r in requests) + "\n"
    proc = subprocess.run(
        [sys.executable, str(SERVER)],
        input=payload,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Server exited {proc.returncode}: stderr={proc.stderr}")
    return [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]


def _parse_tool(resp):
    txt = resp["result"]["content"][0]["text"]
    return json.loads(txt), resp["result"]["isError"]


def main() -> int:
    reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "talos_in",
                "arguments": {
                    "raw_utf8": "Documento TALOS 1929 Gosforth Park",
                    "slab_id": "mcp_slab_01",
                    "dim_d": 128,
                    "rank_k": 16,
                    "exact_literals": ["1929", "Gosforth Park"],
                    "model_key": "qwen2.5-0.5b",
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "talos_attach_adapter",
                "arguments": {"slab_id": "mcp_slab_01", "backend": "native_kv", "model_key": "qwen2.5-0.5b"},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "talos_attach_adapter",
                "arguments": {"slab_id": "mcp_slab_01", "backend": "native_kv", "model_key": "smollm2-360m"},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {
                "name": "talos_attach_adapter",
                "arguments": {
                    "slab_id": "mcp_slab_01",
                    "backend": "api_bridge",
                    "provider": "gemini",
                    "include_helena_png": True,
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {
                "name": "talos_attach_adapter",
                "arguments": {
                    "slab_id": "mcp_slab_01",
                    "backend": "mcp_compact",
                    "output_reg": [0.1] * 150,
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 8,
            "method": "tools/call",
            "params": {
                "name": "talos_list_slabs",
                "arguments": {},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 9,
            "method": "tools/call",
            "params": {
                "name": "talos_eval_mth",
                "arguments": {
                    "mth_source": "invalid_opcode_for_redteam",
                    "dim_d": 32,
                    "rank_k": 2,
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 10,
            "method": "tools/call",
            "params": {
                "name": "talos_eval_mth",
                "arguments": {
                    "mth_source": "SECTION_VECTOR {\n  RETRACT_STIEFEL DEST=0x0 D=32 K=2 INIT=1\n  ASSERT_STIEFEL SRC=0x0\n  HALT_EQUILIBRIUM\n}",
                    "dim_d": 32,
                    "rank_k": 2,
                },
            },
        },
    ]

    resps = _rpc_batch(reqs)
    by_id = {r["id"]: r for r in resps}
    assert by_id[1]["result"]["serverInfo"]["name"] == "talos-tap-mcp"
    tool_names = [t["name"] for t in by_id[2]["result"]["tools"]]
    assert tool_names == [
        "talos_in",
        "talos_attach_adapter",
        "talos_eval_mth",
        "talos_list_slabs",
        "talos_persona_chat",
        "talos_gemini_cached_ask",
        "talos_einsof2_vector_roundtrip",
    ]
    print(f"PASS [MCP_INIT_LIST]: tools={tool_names}")

    r3, e3 = _parse_tool(by_id[3])
    assert not e3 and r3["ok"] and r3["stiefel_defect"] <= 1e-12
    print(f"PASS [MCP_TALOS_IN]: ir={r3['ir_id']} defect={r3['stiefel_defect']:.3e}")

    r4, e4 = _parse_tool(by_id[4])
    assert not e4 and r4["payload"]["kv_shape_per_layer"] == [1, 2, 16, 64]
    print(f"PASS [MCP_NATIVE_KV]: kv_shape={r4['payload']['kv_shape_per_layer']}")

    r5, e5 = _parse_tool(by_id[5])
    assert e5 and not r5["ok"] and "mismatch" in r5["error"].lower()
    print(f"PASS_REJECT [MCP_CROSS_MODEL]: {r5['error'][:85]}")

    r6, e6 = _parse_tool(by_id[6])
    assert not e6 and r6["helena_png"]["png_bytes"] > 100 and r6["payload"]["raw_kv_accessible"] is False
    print(f"PASS [MCP_GEMINI_BRIDGE]: png_bytes={r6['helena_png']['png_bytes']} prefix_sha={r6['static_prefix_sha256'][:12]}")

    r7, e7 = _parse_tool(by_id[7])
    assert e7 and not r7["ok"] and "Ghost Protocol" in r7["error"]
    print(f"PASS_REJECT [MCP_GHOST_1D]: {r7['error'][:85]}")

    r8, e8 = _parse_tool(by_id[8])
    assert not e8 and r8["count"] == 1
    print(f"PASS [MCP_LIST_SLABS]: count={r8['count']}")

    r9, e9 = _parse_tool(by_id[9])
    assert not r9["ok"]
    print(f"PASS_REJECT [MCP_DUCKVM_BAD_MTH]: {str(r9.get('error'))[:90]}")

    r10, e10 = _parse_tool(by_id[10])
    assert not e10 and r10["ok"] and r10["halt_reached"] is True and r10["max_stiefel_defect"] <= 1e-12
    print(f"PASS [MCP_DUCKVM_REAL]: status={r10['status']} ops={r10['opcodes_executed']} defect={r10['max_stiefel_defect']:.3e} sha={r10['sha256_prefix']}")

    print("ALL_MCP_STDIO_CHECKS_PASSED EXIT_CODE=0")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
