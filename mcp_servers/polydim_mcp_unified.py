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


def tool_mathesis_grammar_and_examples(_args: Dict[str, Any]) -> Dict[str, Any]:
    """Zero-prompt on-demand Mathesis (.mth) guide for non-QLoRA/LoRA AIs."""
    return {
        "purpose": "Enables any standard MCP AI (without QLoRA <|mathesis|> weights) to author, validate, and execute Mathesis (.mth) on MathesisDuckVM.",
        "rules": [
            "Wrap executable statements inside: SECTION_VECTOR { ... HALT_EQUILIBRIUM }.",
            "Use KEY=VALUE register operands (e.g. DEST=0x0 D=32 K=2 INIT=1, THETA=0.4).",
            "Use canonical opcodes only (no invented ALL_CAPS names).",
            "Always end SECTION_VECTOR with HALT_EQUILIBRIUM.",
            "Never emit NaN, Infinity, booleans, null, ragged arrays, or integers |n| > 2^53-1.",
            "For human Markdown/JSON inputs, prefer mathesis_auto_transduce_and_eval or mvm_ingest_md / mvm_ingest_json.",
        ],
        "canonical_opcodes": [
            "RETRACT_STIEFEL", "RETRACT_STIEFEL_MAT", "PROJECT_GRASSMANN", "ROT_LIE_SO",
            "ROT_SYMPLECTIC_UK", "SYMPLECTIC_COVARIANT_UK", "CLIFFORD_MULT",
            "DIALECTIC_LYAPUNOV", "PMTP_TELEPATHY", "ASSERT_STIEFEL", "NEUMAIER_REDUCE",
            "EXP_SE3", "LOG_SE3", "SYMPLECTIC_STEP", "HALT_EQUILIBRIUM",
        ],
        "examples": {
            "minimal_verify": (
                "SECTION_VECTOR {\n"
                "  RETRACT_STIEFEL_MAT DEST=0x0 D=32 K=2 INIT=1\n"
                "  ROT_SYMPLECTIC_UK DEST=0x1 A=0x0 D=32 K=2 THETA=0.4\n"
                "  ASSERT_STIEFEL DEST=0x1 D=32 K=2\n"
                "  HALT_EQUILIBRIUM\n}"
            ),
            "grassmann_check": "Use pmtp_admissibility_check with mode='grassmann_quotient' when O(k) gauge invariance is allowed, or mode='basis_fixed' for exact frame alignment.",
        },
        "self_correction_contract": "On ok=False, inspect error.repair_hint and resubmit fixed .mth to mathesis_duck_eval or mathesis_auto_transduce_and_eval.",
    }


def tool_mathesis_auto_transduce_and_eval(args: Dict[str, Any]) -> Dict[str, Any]:
    """Accepts plain Markdown, JSON, or draft .mth from non-LoRA AIs, transduces to canonical .mth, and executes in MathesisDuckVM."""
    payload = args.get("input")
    fmt = str(args.get("format", "auto")).lower()
    dim_d = int(args.get("dim_d", 32))
    rank_k = int(args.get("rank_k", 2))
    if payload is None:
        return {"ok": False, "error": {"code": "MISSING_INPUT", "repair_hint": "Pass 'input' as .mth string, Markdown string, or JSON object/string."}}

    if fmt == "auto":
        if isinstance(payload, dict) or (isinstance(payload, str) and payload.lstrip().startswith("{")):
            fmt = "json"
        elif isinstance(payload, str) and ("HALT_EQUILIBRIUM" in payload or "MANIFOLD St(" in payload):
            fmt = "mth"
        else:
            fmt = "md"

    if fmt == "json":
        json_payload = payload
        if isinstance(payload, str):
            try:
                json_payload = json.loads(payload)
            except json.JSONDecodeError as exc:
                return {"ok": False, "transduced_from": "json", "error": f"Invalid JSON: {exc}"}
        res = mvm_srv.tool_mvm_ingest_json({"json_payload": json_payload})
        ok = (res.get("ok") is True) or (res.get("status") == "OK" and res.get("exit_code", 0) == 0)
        return {"ok": ok, "transduced_from": "json", "mvm_result": res}
    if fmt == "md":
        res = mvm_srv.tool_mvm_ingest_md({"markdown_text": str(payload)})
        ok = (res.get("ok") is True) or (res.get("status") == "OK" and res.get("exit_code", 0) == 0)
        return {"ok": ok, "transduced_from": "markdown", "mvm_result": res}

    # Draft .mth: auto-wrap missing SECTION_VECTOR / HALT_EQUILIBRIUM when explicitly requested
    src = str(payload).strip()
    auto_wrapped = False
    if args.get("auto_wrap", False) and "SECTION_VECTOR" not in src:
        body = src
        if "HALT_EQUILIBRIUM" not in body:
            body = body + "\n  HALT_EQUILIBRIUM"
        src = f"SECTION_VECTOR {{\n  {body}\n}}"
        auto_wrapped = True
    eval_res = tool_mathesis_duck_eval({"mth_source": src, "dim_d": dim_d, "rank_k": rank_k})
    eval_res["transduced_from"] = "mth"
    eval_res["auto_wrapped"] = auto_wrapped
    return eval_res


UNIFIED_TOOLS = list(mvm_srv.MCP_TOOLS) + [
    {
        "name": "mathesis_grammar_and_examples",
        "description": "On-demand compact Mathesis (.mth) grammar, allowed opcodes, and worked examples for non-QLoRA/LoRA AIs.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "mathesis_auto_transduce_and_eval",
        "description": "Universal entry point for non-LoRA AIs: accepts Markdown, JSON, or draft .mth, transduces to canonical MVM/Mathesis, executes in MathesisDuckVM, and returns verified metrics or repair_hint.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "input": {"description": "Raw .mth string, Markdown text, or JSON object/string"},
                "format": {"type": "string", "enum": ["auto", "mth", "md", "json"], "default": "auto"},
                "dim_d": {"type": "integer", "default": 32},
                "rank_k": {"type": "integer", "default": 2},
                "auto_wrap": {"type": "boolean", "default": False},
            },
            "required": ["input"],
        },
    },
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
    "mathesis_grammar_and_examples": tool_mathesis_grammar_and_examples,
    "mathesis_auto_transduce_and_eval": tool_mathesis_auto_transduce_and_eval,
    "mathesis_duck_eval": tool_mathesis_duck_eval,
    "pmtp_admissibility_check": tool_pmtp_admissibility_check,
}
if hasattr(mvm_srv, "tool_mvm_sgtp_safety_relay"):
    _HANDLERS["mvm_sgtp_safety_relay"] = mvm_srv.tool_mvm_sgtp_safety_relay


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
