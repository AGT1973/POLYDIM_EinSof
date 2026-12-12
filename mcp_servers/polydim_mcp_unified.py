#!/usr/bin/env python3
"""
polydim_mcp_unified.py — Zero-Config Unified Standard stdio JSON-RPC 2.0 MCP Server
====================================================================================
Unifies:
  - everyday_mvm_mcp tools (`mvm_ingest_md`, `mvm_ingest_json`, `mvm_relay_slab`, `mvm_list_specs`)
  - `mathesis_duck_eval` (real-time MathesisDuckVM evaluation + structured JSON repair_hint)
  - `pmtp_admissibility_check` (3-Level Stiefel + Grassmann Gr(k,D) / Procrustes spectrum gate)

Zero global config modifications (~/.gemini untouched). Pure stdio JSON-RPC 2.0.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from einsof_mvm_lab.mathesis_duck_vm import DuckVmRuntimeError, DuckVmTypeError, MathesisDuckVM
from mcp_servers import everyday_mvm_mcp as mvm_srv
from pmtp.pmtp_admissibility import PmtpAdmissibilityGate


def tool_mathesis_duck_eval(args: Dict[str, Any]) -> Dict[str, Any]:
    source = str(args.get("mth_source", ""))
    default_d = int(args.get("dim_d", 32))
    default_k = int(args.get("rank_k", 2))
    req_reg = args.get("required_output_reg")
    vm = MathesisDuckVM()
    try:
        regs, receipt = vm.eval_mth(
            source,
            default_d=default_d,
            default_k=default_k,
            required_output_reg=req_reg,
        )
        summary_sha = hashlib.sha256(f"{receipt.neumaier_checksum:.16e}:{sorted(regs.keys())}".encode()).hexdigest()[:16]
        return {
            "ok": True,
            "status": receipt.status,
            "opcodes_executed": receipt.opcodes_executed,
            "halt_reached": receipt.halt_reached,
            "max_stiefel_defect": receipt.max_stiefel_defect,
            "neumaier_checksum": receipt.neumaier_checksum,
            "registers": sorted(regs.keys()),
            "sha256_prefix": summary_sha,
            "latency_ms": receipt.latency_ms,
        }
    except (DuckVmRuntimeError, DuckVmTypeError) as exc:
        err_obj = json.loads(exc.to_json()) if hasattr(exc, "to_json") else {"code": "DUCKVM_ERROR", "message": str(exc)}
        return {"ok": False, "error": err_obj}


def tool_pmtp_admissibility_check(args: Dict[str, Any]) -> Dict[str, Any]:
    X = np.asarray(args.get("matrix"), dtype=np.float64)
    ref_raw = args.get("reference")
    ref = np.asarray(ref_raw, dtype=np.float64) if ref_raw is not None else None
    anc_raw = args.get("anchor_operator")
    anc = np.asarray(anc_raw, dtype=np.float64) if anc_raw is not None else None
    mode = str(args.get("mode", "grassmann_quotient"))
    gate = PmtpAdmissibilityGate(
        stiefel_tol=float(args.get("stiefel_tol", 1e-12)),
        grassmann_tol=float(args.get("grassmann_tol", 1e-6)),
        min_sv_gap=float(args.get("min_sv_gap", 1e-4)),
        max_cond=float(args.get("max_cond", 1e6)),
    )
    verdict = gate.evaluate(X, reference=ref, mode=mode, anchor_operator=anc)
    return {
        "admitted": verdict.admitted,
        "gate1_compilable": verdict.gate1_compilable,
        "gate2_stiefel_valid": verdict.gate2_stiefel_valid,
        "gate3_semantic_aligned": verdict.gate3_semantic_aligned,
        "stiefel_defect": verdict.stiefel_defect,
        "grassmann_distance": verdict.grassmann_distance,
        "basis_cosine": verdict.basis_cosine,
        "mode": verdict.mode,
        "reason": verdict.reason,
    }


UNIFIED_TOOLS = list(mvm_srv.MCP_TOOLS) + [
    {
        "name": "mathesis_duck_eval",
        "description": "Execute Mathesis (.mth) in MathesisDuckVM returning Stiefel metrics or structured repair_hint JSON.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mth_source": {"type": "string"},
                "dim_d": {"type": "integer", "default": 32},
                "rank_k": {"type": "integer", "default": 2},
                "required_output_reg": {"type": "string"},
            },
            "required": ["mth_source"],
        },
    },
    {
        "name": "pmtp_admissibility_check",
        "description": "Evaluate 3-Level PMTP Admissibility Gate (Stiefel, Grassmann Gr(k,D), Procrustes anchor spectrum).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "matrix": {"type": "array"},
                "reference": {"type": "array"},
                "anchor_operator": {"type": "array"},
                "mode": {"type": "string", "enum": ["grassmann_quotient", "basis_fixed"], "default": "grassmann_quotient"},
            },
            "required": ["matrix"],
        },
    },
]

_HANDLERS = {
    "mvm_ingest_md": mvm_srv.tool_mvm_ingest_md,
    "mvm_ingest_json": mvm_srv.tool_mvm_ingest_json,
    "mvm_duck_eval_mth": mvm_srv.tool_mvm_duck_eval_mth,
    "mvm_relay_slab": mvm_srv.tool_mvm_relay_slab,
    "mvm_list_specs": mvm_srv.tool_mvm_list_specs,
    "mathesis_duck_eval": tool_mathesis_duck_eval,
    "pmtp_admissibility_check": tool_pmtp_admissibility_check,
}


def _send(req_id: Any, result: Any = None, error: Any = None) -> None:
    msg: Dict[str, Any] = {"jsonrpc": "2.0", "id": req_id}
    if error is not None:
        msg["error"] = error
    else:
        msg["result"] = result
    mvm_srv._REAL_STDOUT.write(json.dumps(msg, ensure_ascii=False) + "\n")
    mvm_srv._REAL_STDOUT.flush()


def handle_request(req: Dict[str, Any]) -> None:
    method = req.get("method", "")
    req_id = req.get("id")
    params = req.get("params") or {}
    if method == "initialize":
        _send(req_id, {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "polydim-mcp", "version": "1.0.0"},
        })
    elif method == "notifications/initialized":
        return
    elif method == "tools/list":
        _send(req_id, {"tools": UNIFIED_TOOLS})
    elif method == "tools/call":
        name = params.get("name", "")
        args = params.get("arguments") or {}
        fn = _HANDLERS.get(name)
        if fn is None:
            _send(req_id, error={"code": -32601, "message": f"Unknown tool: {name}"})
            return
        try:
            out = fn(args)
            _send(req_id, {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]})
        except Exception as exc:
            _send(req_id, {"isError": True, "content": [{"type": "text", "text": str(exc)}]})
    else:
        if req_id is not None:
            _send(req_id, error={"code": -32601, "message": f"Method not found: {method}"})


def main() -> None:
    for line in sys.stdin:
        raw = line.strip()
        if not raw:
            continue
        try:
            req = json.loads(raw)
        except json.JSONDecodeError as exc:
            _send(None, error={"code": -32700, "message": f"Parse error: {exc}"})
            continue
        handle_request(req)


if __name__ == "__main__":
    main()
