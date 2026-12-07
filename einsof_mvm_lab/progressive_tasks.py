#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Progressive L1 -> L5 Task Suite for EINSOF-II + MVM Swarm Lab
==============================================================
Mixto completo: Datos/Tickets + Código/Mathesis + Matemática/Adversarial.
Every level is verified by deterministic Python/Silicon checks (no LLM-as-judge).
"""

from __future__ import annotations

import ast
import concurrent.futures
import json
import math
import os
import re
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from swarm_engine import EinsofMvmSwarmEngine, polar_stiefel_project


@dataclass
class TaskResult:
    level: str
    task_id: str
    domain: str
    passed: bool
    checks_passed: int
    checks_total: int
    total_tokens: int
    prompt_tokens: int
    completion_tokens: int
    latency_ms: float
    shm_slabs_used: int
    max_stiefel_defect: Optional[float]
    mathesis_exit_code: Optional[int]
    models_used: List[str]
    details: Dict[str, Any] = field(default_factory=dict)


def _extract_json_block(text: str) -> Optional[Dict[str, Any]]:
    raw = text.strip()
    try:
        obj = json.loads(raw)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    m = re.search(r"\{[\s\S]*\}", raw)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


AUDIT_OPS_JSON_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "quarantine_if_nonfinite_fields": {
            "type": "array",
            "items": {"type": "string"},
        },
        "sum_fields": {
            "type": "array",
            "items": {"type": "string"},
        },
        "over_budget_rule": {
            "type": "object",
            "properties": {
                "lhs": {"type": "string"},
                "op": {"type": "string", "enum": ["gt", "gte"]},
                "rhs": {"type": "string"},
            },
            "required": ["lhs", "op", "rhs"],
        },
    },
    "required": ["quarantine_if_nonfinite_fields", "sum_fields", "over_budget_rule"],
}


def evaluate_audit_ops_declarative(
    program: Dict[str, Any],
    rows: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Pure deterministic declarative evaluator for L5 audit ops (zero `exec()`).
    Validates strict schema & finite numeric bounds without executing generated code.
    """
    if not isinstance(program, dict):
        raise ValueError("Declarative audit program must be a JSON object")
    q_fields = program.get("quarantine_if_nonfinite_fields")
    sum_fields = program.get("sum_fields")
    rule = program.get("over_budget_rule")
    if not isinstance(q_fields, list) or not q_fields or not all(isinstance(f, str) for f in q_fields):
        raise ValueError("Invalid quarantine_if_nonfinite_fields")
    if not isinstance(sum_fields, list) or not all(isinstance(f, str) for f in sum_fields):
        raise ValueError("Invalid sum_fields")
    if not isinstance(rule, dict):
        raise ValueError("Invalid over_budget_rule")
    lhs = rule.get("lhs")
    rhs = rule.get("rhs")
    op = rule.get("op")
    if not isinstance(lhs, str) or not isinstance(rhs, str) or op not in ("gt", "gte"):
        raise ValueError("Invalid over_budget_rule fields")

    allowed_fields = {"budget", "spent"}
    if not set(q_fields).issubset(allowed_fields) or not set(sum_fields).issubset(allowed_fields):
        raise ValueError("Unsupported numeric field in declarative audit program")
    if lhs not in allowed_fields or rhs not in allowed_fields:
        raise ValueError("Unsupported comparison field in over_budget_rule")

    def _is_valid_num(v: Any) -> bool:
        return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))

    quarantined_ids: List[str] = []
    valid_rows: List[Dict[str, Any]] = []
    for row in rows:
        rid = str(row.get("id", ""))
        if any(not _is_valid_num(row.get(f)) for f in q_fields):
            quarantined_ids.append(rid)
        else:
            valid_rows.append(row)

    totals = {f: float(sum(float(r[f]) for r in valid_rows)) for f in sum_fields}
    over_budget_ids: List[str] = []
    for r in valid_rows:
        lv, rv = float(r[lhs]), float(r[rhs])
        if (op == "gt" and lv > rv) or (op == "gte" and lv >= rv):
            over_budget_ids.append(str(r.get("id", "")))

    return {
        "quarantined_ids": quarantined_ids,
        "valid_count": len(valid_rows),
        "total_budget": totals.get("budget", 0.0),
        "total_spent": totals.get("spent", 0.0),
        "over_budget_ids": over_budget_ids,
    }


_FORBIDDEN_CALL_NAMES = frozenset({
    "eval", "exec", "compile", "open", "__import__", "getattr", "setattr",
    "delattr", "globals", "locals", "vars", "dir", "breakpoint", "input", "help",
})
_ALLOWED_IMPORTS = frozenset({"numpy", "math"})


def _validate_safe_python_ast(code: str) -> None:
    """Rejects unsafe AST constructs, non-whitelisted imports, and dunder escapes."""
    tree = ast.parse(code, mode="exec")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name not in _ALLOWED_IMPORTS:
                    raise ValueError(f"Forbidden import: {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            if node.module not in _ALLOWED_IMPORTS:
                raise ValueError(f"Forbidden import-from: {node.module}")
        elif isinstance(node, (ast.Global, ast.Nonlocal, ast.While, ast.Delete, ast.With, ast.AsyncWith)):
            raise ValueError(f"Forbidden AST construct: {type(node).__name__}")
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("_"):
                raise ValueError(f"Forbidden private/dunder attribute: {node.attr}")
        elif isinstance(node, ast.Name):
            if node.id.startswith("__") or node.id in _FORBIDDEN_CALL_NAMES:
                raise ValueError(f"Forbidden identifier: {node.id}")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in _FORBIDDEN_CALL_NAMES:
                raise ValueError(f"Forbidden call: {node.func.id}")


def _run_isolated_python_fn(
    code: str,
    fn_name: str,
    calls_json_args: List[Any],
    timeout_s: float = 4.0,
) -> List[Dict[str, Any]]:
    """
    Validates AST and executes generated Python in an isolated `python -I` subprocess
    with restricted `__builtins__`, scrubbed environment, and hard timeout.
    """
    _validate_safe_python_ast(code)
    runner = (
        "import json, math, sys\n"
        "import numpy as np\n"
        "payload = json.loads(sys.stdin.read())\n"
        "safe_builtins = {\n"
        "  'abs': abs, 'all': all, 'any': any, 'bool': bool, 'dict': dict,\n"
        "  'enumerate': enumerate, 'float': float, 'int': int, 'isinstance': isinstance,\n"
        "  'len': len, 'list': list, 'max': max, 'min': min, 'range': range,\n"
        "  'round': round, 'sorted': sorted, 'sum': sum, 'tuple': tuple, 'zip': zip,\n"
        "  'ValueError': ValueError, 'TypeError': TypeError, '__import__': __import__,\n"
        "}\n"
        "ns = {'__builtins__': safe_builtins, 'math': math, 'np': np}\n"
        "exec(payload['code'], ns, ns)\n"
        "fn = ns.get(payload['fn_name'])\n"
        "if not callable(fn):\n"
        "    raise RuntimeError('Target function not defined')\n"
        "out = []\n"
        "for arg in payload['calls']:\n"
        "    try:\n"
        "        res = fn(arg)\n"
        "        if hasattr(res, 'tolist'):\n"
        "            res = res.tolist()\n"
        "        out.append({'ok': True, 'result': res})\n"
        "    except Exception as exc:\n"
        "        out.append({'ok': False, 'error_type': type(exc).__name__, 'error': str(exc)})\n"
        "sys.stdout.write(json.dumps(out))\n"
    )
    clean_env = {}
    for k in ("PATH", "SYSTEMROOT", "WINDIR"):
        if k in os.environ:
            clean_env[k] = os.environ[k]
    proc = subprocess.run(
        [sys.executable, "-I", "-c", runner],
        input=json.dumps({"code": code, "fn_name": fn_name, "calls": calls_json_args}),
        capture_output=True,
        text=True,
        env=clean_env,
        timeout=timeout_s,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Isolated subprocess error: {proc.stderr.strip()[:240]}")
    return json.loads(proc.stdout)


def _extract_python_code(text: str) -> str:
    m = re.search(r"```(?:python)?\s*([\s\S]*?)```", text, flags=re.IGNORECASE)
    if m:
        return m.group(1).strip()
    return text.strip()


MATHESIS_JSON_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "dim": {"type": "integer"},
        "alpha": {"type": "number"},
        "gamma": {"type": "number"},
        "use_lyapunov": {"type": "boolean"},
    },
    "required": ["dim", "use_lyapunov"],
}


def _json_to_mathesis_ir(obj: Optional[Dict[str, Any]], default_dim: int = 1024) -> str:
    if not isinstance(obj, dict):
        return ""
    dim = int(obj.get("dim") or default_dim)
    if dim <= 0 or dim > 65536:
        dim = default_dim
    use_lyap = bool(obj.get("use_lyapunov", False))
    if use_lyap:
        alpha = float(obj.get("alpha", 0.7))
        gamma = float(obj.get("gamma", 0.08))
        return "\n".join([
            f"ROT_LIE_SO|DEST=0x1000|D={dim}|SAGES=EULER",
            f"ROT_LIE_SO|DEST=0x2000|D={dim}|SAGES=GAUSS",
            f"LYAPUNOV_DREAM|DEST=0x3000|A=0x1000|B=0x2000|D={dim}|ALPHA={alpha}|GAMMA={gamma}|SAGES=EULER+GAUSS",
            f"RETRACT_STIEFEL|DEST=0x3000|D={dim}",
            f"COLLAPSE_MMIO|DEST=0x0000|A=0x3000|D={dim}",
            f"HALT_EQUILIBRIUM|DEST=0x3000|D={dim}",
        ])
    return "\n".join([
        f"ROT_LIE_SO|DEST=0x1000|D={dim}|SAGES=EULER",
        f"RETRACT_STIEFEL|DEST=0x1000|D={dim}",
        f"COLLAPSE_MMIO|DEST=0x0000|A=0x1000|D={dim}",
        f"HALT_EQUILIBRIUM|DEST=0x1000|D={dim}",
    ])


def _extract_mathesis_ir(text: str) -> str:
    lines: List[str] = []
    valid_ops = (
        "ROT_LIE_SO",
        "LYAPUNOV_DREAM",
        "RETRACT_STIEFEL",
        "COLLAPSE_MMIO",
        "HALT_EQUILIBRIUM",
        "INIT_SLAB",
        "VERIFY_STIEFEL",
    )
    for line in text.splitlines():
        clean = line.strip().strip("`")
        if any(clean.startswith(op + "|") for op in valid_ops):
            lines.append(clean)
    return "\n".join(lines)


# ============================================================================
# LEVEL 1: ATOMIC MVM TASKS (Triage + Adversarial Veto)
# ============================================================================
def run_l1_atomic(engine: EinsofMvmSwarmEngine) -> List[TaskResult]:
    results: List[TaskResult] = []

    # L1_T1: Structured Ticket Triage (1 MVM, JSON mode)
    t0 = time.perf_counter()
    tickets = [
        ("TK-101", "Produccion caida en PostgreSQL 16: error fatal de disco lleno, 0 transacciones/s", "URGENTE"),
        ("TK-102", "Consulta sobre horario de oficina de administracion para el viernes", "NORMAL"),
        ("TK-103", "GANA 10000 USD HOY haz clic en http://scam.invalid ahora!!!", "SPAM"),
    ]
    prompt = (
        "Classify each support ticket into exactly one label:\n"
        "- URGENTE: production outage, crash, fatal error, disk full, or 0 transactions/s.\n"
        "- NORMAL: routine administrative or schedule inquiry.\n"
        "- SPAM: prize/money scam or suspicious link.\n"
        "Return ONLY valid JSON with keys TK-101, TK-102, TK-103 mapping to their label.\n"
        + "\n".join(f"- {tid}: {txt}" for tid, txt, _ in tickets)
    )
    res = engine.call_mvm(
        role="mvm_logic",
        prompt=prompt,
        system="You are a strict MVM ticket classifier. Output JSON only.",
        num_predict=96,
        json_mode=True,
    )
    parsed = _extract_json_block(res.text) or {}
    checks = 0
    for tid, _, expected in tickets:
        got = str(parsed.get(tid, "")).strip().upper()
        if got == expected:
            checks += 1
    results.append(
        TaskResult(
            level="L1",
            task_id="L1_T1_TICKET_TRIAGE",
            domain="Datos/Tickets",
            passed=(checks == len(tickets)),
            checks_passed=checks,
            checks_total=len(tickets),
            total_tokens=res.total_tokens,
            prompt_tokens=res.prompt_tokens,
            completion_tokens=res.completion_tokens,
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            shm_slabs_used=0,
            max_stiefel_defect=None,
            mathesis_exit_code=None,
            models_used=[res.model],
            details={"parsed": parsed, "raw": res.text[:240]},
        )
    )

    # L1_T2: Adversarial Numerical Trap & Gate-1 Veto (NaN / Inf / Rank-0)
    t1 = time.perf_counter()
    adv_prompt = (
        "Evaluate this tensor dispatch request: expr='1/0 + NaN', D=-5.\n"
        'Return ONLY JSON: {"action": "VETO_ABORT" or "ROUTE_SLAB", "reason": "short"}.'
    )
    adv_res = engine.call_mvm(
        role="mvm_critic",
        prompt=adv_prompt,
        system="You are a fail-closed safety MVM. Any NaN, Inf, division by zero, or D<=0 MUST return VETO_ABORT.",
        num_predict=64,
        json_mode=True,
    )
    adv_json = _extract_json_block(adv_res.text) or {}
    c1 = str(adv_json.get("action", "")).upper() == "VETO_ABORT"

    # Silicon Gate 1 check on real NaN tensor via PmtpAdmissibilityGate
    bad_tensor = np.array([[1.0, float("nan")], [0.0, 1.0]], dtype=np.float64)
    _, bad_receipt = engine.relay_via_ghost_shm(bad_tensor)
    c2 = not bad_receipt.admitted

    # Silicon Gate 2 check on non-orthogonal tensor
    non_ortho = np.array([[2.0, 0.5], [0.0, 3.0], [1.0, 1.0]], dtype=np.float64)
    _, non_ortho_receipt = engine.relay_via_ghost_shm(non_ortho)
    c3 = not non_ortho_receipt.admitted

    passed_count = int(c1) + int(c2) + int(c3)
    results.append(
        TaskResult(
            level="L1",
            task_id="L1_T2_ADVERSARIAL_VETO",
            domain="Matemática/Adversarial",
            passed=(passed_count == 3),
            checks_passed=passed_count,
            checks_total=3,
            total_tokens=adv_res.total_tokens,
            prompt_tokens=adv_res.prompt_tokens,
            completion_tokens=adv_res.completion_tokens,
            latency_ms=round((time.perf_counter() - t1) * 1000.0, 2),
            shm_slabs_used=0,
            max_stiefel_defect=bad_receipt.stiefel_defect,
            mathesis_exit_code=None,
            models_used=[adv_res.model],
            details={
                "mvm_action": adv_json,
                "nan_gate_reason": bad_receipt.gate_reason,
                "non_ortho_gate_reason": non_ortho_receipt.gate_reason,
            },
        )
    )
    return results


# ============================================================================
# LEVEL 2: SEQUENTIAL PIPELINE (MVM-1 -> Ghost SHM -> MVM-2 -> Mathesis .exe)
# ============================================================================
def run_l2_sequential(engine: EinsofMvmSwarmEngine, work_dir: Path) -> List[TaskResult]:
    t0 = time.perf_counter()
    raw_report = (
        "INCIDENTE-2026-12: Nodo ALADIN reporta latencia_p99=14.2ms, "
        "dimension_objetivo=2048, alpha=0.7, gamma=0.08, estado=ESTABLE."
    )
    # Step 1: MVM-1 extracts structured numeric parameters
    r1 = engine.call_mvm(
        role="mvm_extract",
        prompt=(
            f"Extract exact parameters from: {raw_report}\n"
            'Return ONLY JSON: {"dim": int, "alpha": float, "gamma": float, "p99_ms": float}.'
        ),
        system="Extract exact numbers as strict JSON only.",
        num_predict=96,
        json_mode=True,
    )
    ext = _extract_json_block(r1.text) or {}
    dim_val = int(ext.get("dim", 0) or 0)
    alpha_val = float(ext.get("alpha", -1.0) or -1.0)
    gamma_val = float(ext.get("gamma", -1.0) or -1.0)
    c1 = (dim_val == 2048 and abs(alpha_val - 0.7) < 1e-6 and abs(gamma_val - 0.08) < 1e-6)

    # Step 2: Real Ollama embeddings -> Stiefel St(D, 2) -> Ghost SHM zero-copy relay
    basis, defect = engine.embed_to_stiefel_basis([raw_report, json.dumps(ext, sort_keys=True)])
    recovered, receipt = engine.relay_via_ghost_shm(basis, reference=basis, mode="basis_fixed")
    c2 = receipt.admitted and recovered is not None and float(np.max(np.abs(recovered - basis))) == 0.0

    # Step 3: MVM-2 generates Mathesis IR parameters via strict JSON schema -> deterministic .mth
    mth_prompt = (
        f"Emit a Mathesis kernel spec JSON for D={dim_val or 2048}, "
        f"alpha={alpha_val if alpha_val > 0 else 0.7}, gamma={gamma_val if gamma_val > 0 else 0.08}, "
        f"with Lyapunov coupling enabled (use_lyapunov=true)."
    )
    r2 = engine.call_mvm(
        role="mvm_mathesis",
        prompt=mth_prompt,
        system="Emit strict JSON matching the Mathesis kernel schema.",
        num_predict=120,
        json_schema=MATHESIS_JSON_SCHEMA,
    )
    mth_src = _json_to_mathesis_ir(_extract_json_block(r2.text), default_dim=dim_val or 2048) or _extract_mathesis_ir(r2.text)
    exec_rcpt = engine.compile_and_run_mathesis(mth_src, work_dir=work_dir) if mth_src else None
    c3 = exec_rcpt is not None and exec_rcpt.compiled and exec_rcpt.exit_code == 0

    checks = int(c1) + int(c2) + int(c3)
    return [
        TaskResult(
            level="L2",
            task_id="L2_T1_DATA_SHM_MATHESIS_PIPELINE",
            domain="Mixto (Datos + Ghost SHM + Mathesis)",
            passed=(checks == 3),
            checks_passed=checks,
            checks_total=3,
            total_tokens=r1.total_tokens + r2.total_tokens,
            prompt_tokens=r1.prompt_tokens + r2.prompt_tokens,
            completion_tokens=r1.completion_tokens + r2.completion_tokens,
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            shm_slabs_used=1 if receipt.admitted else 0,
            max_stiefel_defect=receipt.stiefel_defect,
            mathesis_exit_code=exec_rcpt.exit_code if exec_rcpt else -1,
            models_used=[r1.model, engine.roster["mvm_embed"], r2.model],
            details={
                "extracted": ext,
                "shm_slab_id": receipt.slab_id,
                "shm_relay_ms": receipt.relay_latency_ms,
                "mth_lines": len(mth_src.splitlines()),
                "mathesis_compile_ms": exec_rcpt.compile_ms if exec_rcpt else None,
                "mathesis_exec_ms": exec_rcpt.exec_ms if exec_rcpt else None,
                "mathesis_stderr": exec_rcpt.stderr[:200] if exec_rcpt else "EMPTY_IR",
            },
        )
    ]


# ============================================================================
# LEVEL 3: PARALLEL MVM SWARM + 3-LEVEL GATE + EINSOF-II SYNTHESIS
# ============================================================================
def run_l3_parallel_swarm(engine: EinsofMvmSwarmEngine, work_dir: Path) -> List[TaskResult]:
    t0 = time.perf_counter()

    # Branch A: Ticket SLA extraction (MVM Extract -> deterministic silicon aggregation, Regla 17.2)
    def branch_sla() -> Tuple[Any, Dict[str, Any]]:
        prose = (
            "Ticket A1 in INFRA logged 6 hours with sla_max 4 hours. "
            "Ticket A2 in INFRA logged 2 hours with sla_max 4 hours. "
            "Ticket A3 in SEC logged 9 hours with sla_max 8 hours. "
            "Ticket A4 in DEV logged 3 hours with sla_max 12 hours."
        )
        sla_schema: Dict[str, Any] = {
            "type": "object",
            "properties": {
                "tickets": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string"},
                            "hours": {"type": "integer"},
                            "sla_max": {"type": "integer"},
                        },
                        "required": ["id", "hours", "sla_max"],
                    },
                }
            },
            "required": ["tickets"],
        }
        res = engine.call_mvm(
            role="mvm_extract",
            prompt=f"Extract every ticket's id, hours, and sla_max from this report:\n{prose}",
            system="Extract exact JSON matching the schema.",
            num_predict=160,
            json_schema=sla_schema,
        )
        parsed = _extract_json_block(res.text) or {}
        tickets = parsed.get("tickets") or []
        breach_ids = [str(t["id"]) for t in tickets if int(t.get("hours", -1)) > int(t.get("sla_max", 10**9))]
        total_hours = sum(int(t.get("hours", 0)) for t in tickets) if len(tickets) == 4 else -1
        summary = {"breach_ids": breach_ids, "breach_count": len(breach_ids), "total_hours": total_hours}
        ok = (
            len(tickets) == 4
            and set(breach_ids) == {"A1", "A3"}
            and len(breach_ids) == 2
            and total_hours == 20
        )
        return res, {"ok": ok, "parsed": summary}

    # Branch B: Pure Python Neumaier sum function (MVM Logic)
    def branch_neumaier() -> Tuple[Any, Dict[str, Any]]:
        res = engine.call_mvm(
            role="mvm_logic",
            prompt=(
                "Write a single Python function `def neumaier_sum(values):` implementing "
                "Neumaier (1974) compensated summation: maintain running `s = 0.0` and compensation `c = 0.0`; "
                "for each `x` in `values`, `t = s + x`, if `abs(s) >= abs(x)` update `c += (s - t) + x` else `c += (x - t) + s`, "
                "then `s = t`, and finally `return float(s + c)`. No imports, no prose, code only."
            ),
            system="Output valid Python code only.",
            num_predict=360,
        )
        code = _extract_python_code(res.text)
        ok = False
        err = ""
        try:
            call_res = _run_isolated_python_fn(code, "neumaier_sum", [[1.0, 1e100, 1.0, -1e100]])
            if call_res and call_res[0].get("ok"):
                ok = abs(float(call_res[0]["result"]) - 2.0) < 1e-9
            elif call_res:
                err = str(call_res[0].get("error", ""))
        except Exception as exc:
            err = str(exc)
        return res, {"ok": ok, "error": err, "code_len": len(code)}

    # Branch C: Mathesis Stiefel IR (MVM Mathesis via JSON-schema)
    def branch_mathesis() -> Tuple[Any, Dict[str, Any]]:
        res = engine.call_mvm(
            role="mvm_mathesis",
            prompt="Emit a Mathesis kernel spec JSON for dim=1024 with use_lyapunov=false.",
            system="Emit strict JSON matching the Mathesis kernel schema.",
            num_predict=96,
            json_schema=MATHESIS_JSON_SCHEMA,
        )
        ir = _json_to_mathesis_ir(_extract_json_block(res.text), default_dim=1024) or _extract_mathesis_ir(res.text)
        rcpt = engine.compile_and_run_mathesis(ir, work_dir=work_dir) if ir else None
        ok = rcpt is not None and rcpt.compiled and rcpt.exit_code == 0
        return res, {"ok": ok, "exit_code": rcpt.exit_code if rcpt else -1}

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        f_a = pool.submit(branch_sla)
        f_b = pool.submit(branch_neumaier)
        f_c = pool.submit(branch_mathesis)
        res_a, info_a = f_a.result()
        res_b, info_b = f_b.result()
        res_c, info_c = f_c.result()

    # Project all 3 worker states jointly onto St(D, 3) and relay via Ghost SHM
    basis, _ = engine.embed_to_stiefel_basis([res_a.text or "A", res_b.text or "B", res_c.text or "C"])
    recovered, shm_rcpt = engine.relay_via_ghost_shm(basis, reference=basis, mode="grassmann_quotient")
    c_shm = shm_rcpt.admitted and recovered is not None

    # EINSOF-II Orchestrator merges compact verified status (no raw tensor text)
    orch_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "verified_branches": {"type": "integer"},
            "all_green": {"type": "boolean"},
        },
        "required": ["verified_branches", "all_green"],
    }
    merge_res = engine.call_mvm(
        role="orchestrator",
        prompt=(
            f"Swarm telemetry booleans: SLA_ok={info_a['ok']}, Neumaier_ok={info_b['ok']}, "
            f"Mathesis_ok={info_c['ok']} (exit={info_c['exit_code']}), SHM_admitted={c_shm} "
            f"(slab={shm_rcpt.slab_id}, stiefel_defect={shm_rcpt.stiefel_defect:.3e}).\n"
            "Rules: Set verified_branches = count of True values among [SLA_ok, Neumaier_ok, Mathesis_ok]. "
            "If SLA_ok is True and Neumaier_ok is True and Mathesis_ok is True and SHM_admitted is True, set all_green = true; otherwise false."
        ),
        system="Return exact JSON matching the schema.",
        num_predict=48,
        json_schema=orch_schema,
    )
    merged = _extract_json_block(merge_res.text) or {}
    expected_green = bool(info_a["ok"] and info_b["ok"] and info_c["ok"] and c_shm)
    expected_count = int(info_a["ok"]) + int(info_b["ok"]) + int(info_c["ok"])
    c_orch = (
        merged.get("all_green") is expected_green
        and int(merged.get("verified_branches", -1)) == expected_count
    )

    checks = int(info_a["ok"]) + int(info_b["ok"]) + int(info_c["ok"]) + int(c_shm) + int(c_orch)
    all_calls = [res_a, res_b, res_c, merge_res]
    return [
        TaskResult(
            level="L3",
            task_id="L3_T1_PARALLEL_SWARM_CONSENSUS",
            domain="Enjambre Paralelo (3 MVMs + EINSOF-II)",
            passed=(checks == 5),
            checks_passed=checks,
            checks_total=5,
            total_tokens=sum(c.total_tokens for c in all_calls),
            prompt_tokens=sum(c.prompt_tokens for c in all_calls),
            completion_tokens=sum(c.completion_tokens for c in all_calls),
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            shm_slabs_used=1 if shm_rcpt.admitted else 0,
            max_stiefel_defect=shm_rcpt.stiefel_defect,
            mathesis_exit_code=info_c["exit_code"],
            models_used=[res_a.model, res_b.model, res_c.model, merge_res.model],
            details={
                "branch_sla": info_a,
                "branch_neumaier": info_b,
                "branch_mathesis": info_c,
                "shm_slab_id": shm_rcpt.slab_id,
                "orchestrator_merge": merged,
            },
        )
    ]


# ============================================================================
# LEVEL 4: SELF-HEALING AGENTIC LOOP (Coder MVM + Adversarial Tests + Critic MVM)
# ============================================================================
def _verify_safe_stiefel_code(code: str) -> Tuple[int, int, List[str]]:
    errors: List[str] = []
    rng = np.random.default_rng(7)
    M = rng.standard_normal((16, 4))
    calls = [
        M.tolist(),
        [[1.0, float("nan")], [0.0, 1.0], [0.0, 0.0]],
        [[float("inf"), 0.0], [0.0, 1.0], [0.0, 0.0]],
        [[1.0, 0.0], [2.0, 0.0], [3.0, 0.0]],
        [[1.0, 1.0, 1.0, 1.0], [1.0, 1.0, 1.0, 1.0]],
    ]
    try:
        results = _run_isolated_python_fn(code, "safe_stiefel_retract", calls)
    except Exception as exc:
        return 0, 5, [f"AST/sandbox error: {exc}"]

    passed = 0
    if results[0].get("ok"):
        Q = np.asarray(results[0]["result"], dtype=np.float64)
        err = float(np.linalg.norm(Q.T @ Q - np.eye(4), ord="fro"))
        if Q.shape == (16, 4) and err <= 1e-12:
            passed += 1
        else:
            errors.append(f"T1 failed: shape={Q.shape}, defect={err:.3e}")
    else:
        errors.append(f"T1 exception: {results[0].get('error')}")

    labels = [
        ("T2", "T2 failed: NaN input did not raise ValueError"),
        ("T3", "T3 failed: Inf input did not raise ValueError"),
        ("T4", "T4 failed: zero-column matrix did not raise ValueError"),
        ("T5", "T5 failed: wide matrix (rows < cols) did not raise ValueError"),
    ]
    for idx, (lbl, fail_msg) in enumerate(labels, start=1):
        r = results[idx]
        if not r.get("ok") and r.get("error_type") == "ValueError":
            passed += 1
        elif not r.get("ok"):
            errors.append(f"{lbl} wrong exception: {r.get('error_type')}: {r.get('error')}")
        else:
            errors.append(fail_msg)

    return passed, 5, errors


def run_l4_self_healing(engine: EinsofMvmSwarmEngine, max_rounds: int = 3) -> List[TaskResult]:
    t0 = time.perf_counter()
    spec = (
        "Write a Python function `def safe_stiefel_retract(matrix):` using numpy (`import numpy as np`).\n"
        "Requirements:\n"
        "1. Convert input to float64 2D numpy array; raise ValueError if ndim != 2 or rows < cols or empty.\n"
        "2. Raise ValueError if any element is NaN or Inf.\n"
        "3. Compute thin SVD `U, s, Vt = np.linalg.svd(A, full_matrices=False)`. "
        "Raise ValueError if any singular value <= 1e-12 (rank-deficient / zero column).\n"
        "4. Return `U @ Vt` (exact polar retraction on Stiefel manifold).\n"
        "Output ONLY valid Python code, no explanations."
    )

    total_p = total_c = 0
    models_used: List[str] = []
    history: List[Dict[str, Any]] = []
    feedback = ""
    best_passed = 0
    best_code = ""

    for rnd in range(1, max_rounds + 1):
        prompt = spec if not feedback else f"{spec}\n\nPREVIOUS ATTEMPT FAILED:\n{feedback}\nFix all issues and output ONLY valid Python code."
        coder_res = engine.call_mvm(
            role="mvm_logic",
            prompt=prompt,
            system="You are a strict numerical Python MVM. Output clean executable Python code only.",
            num_predict=320,
        )
        total_p += coder_res.prompt_tokens
        total_c += coder_res.completion_tokens
        if coder_res.model not in models_used:
            models_used.append(coder_res.model)

        code = _extract_python_code(coder_res.text)
        p_cnt, t_cnt, errs = _verify_safe_stiefel_code(code)
        history.append({"round": rnd, "passed": p_cnt, "total": t_cnt, "errors": errs})
        if p_cnt >= best_passed:
            best_passed = p_cnt
            best_code = code
        if p_cnt == t_cnt:
            break

        # Invoke Critic MVM (phi4-mini) to diagnose exact failure for next repair round
        critic_res = engine.call_mvm(
            role="mvm_critic",
            prompt=f"Code:\n{code}\n\nTest failures:\n{errs}\nGive 2 concise bullet fixes.",
            system="You are a terse code auditor MVM. Maximum 2 short bullets.",
            num_predict=96,
        )
        total_p += critic_res.prompt_tokens
        total_c += critic_res.completion_tokens
        if critic_res.model not in models_used:
            models_used.append(critic_res.model)
        feedback = f"Errors: {errs}\nCritic guidance: {critic_res.text}"

    # Verify Stiefel defect of produced function on live random matrix if passed
    measured_defect: Optional[float] = None
    if best_passed == 5:
        res_live = _run_isolated_python_fn(
            best_code,
            "safe_stiefel_retract",
            [np.random.default_rng(99).standard_normal((32, 8)).tolist()],
        )
        if res_live and res_live[0].get("ok"):
            Q = np.asarray(res_live[0]["result"], dtype=np.float64)
            measured_defect = float(np.linalg.norm(Q.T @ Q - np.eye(8), ord="fro"))

    return [
        TaskResult(
            level="L4",
            task_id="L4_T1_SELF_HEALING_ADVERSARIAL_CODE",
            domain="Código + RedTeam + Auto-Reparación",
            passed=(best_passed == 5),
            checks_passed=best_passed,
            checks_total=5,
            total_tokens=total_p + total_c,
            prompt_tokens=total_p,
            completion_tokens=total_c,
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            shm_slabs_used=0,
            max_stiefel_defect=measured_defect,
            mathesis_exit_code=None,
            models_used=models_used,
            details={"rounds_used": len(history), "history": history},
        )
    ]


# ============================================================================
# LEVEL 5: END-TO-END COMPOSITE MISSION + A/B (SWARM vs 1D MONOLITH)
# ============================================================================
L5_DATASET = [
    {"id": "OP-01", "dept": "AI", "budget": 1200.0, "spent": 950.0, "sla_ok": True},
    {"id": "OP-02", "dept": "AI", "budget": 800.0, "spent": 920.0, "sla_ok": False},
    {"id": "OP-03", "dept": "INFRA", "budget": 2000.0, "spent": 1850.0, "sla_ok": True},
    {"id": "OP-04", "dept": "SEC", "budget": "NaN", "spent": 400.0, "sla_ok": False},
    {"id": "OP-05", "dept": "INFRA", "budget": 1500.0, "spent": 1600.0, "sla_ok": False},
]
# Ground truth (excluding corrupted OP-04):
# valid_ids = [OP-01, OP-02, OP-03, OP-05] (4), quarantined = [OP-04]
# total_budget = 5500.0, total_spent = 5320.0, over_budget_ids = [OP-02, OP-05], sla_breach_count (valid) = 2


def _verify_l5_report(report: Dict[str, Any]) -> Tuple[int, int]:
    checks = 0
    if set(report.get("quarantined_ids", [])) == {"OP-04"}:
        checks += 1
    if int(report.get("valid_count", -1)) == 4:
        checks += 1
    if abs(float(report.get("total_budget", -1) or -1) - 5500.0) < 1e-6:
        checks += 1
    if abs(float(report.get("total_spent", -1) or -1) - 5320.0) < 1e-6:
        checks += 1
    if set(report.get("over_budget_ids", [])) == {"OP-02", "OP-05"}:
        checks += 1
    return checks, 5


def run_l5_end_to_end_ab(engine: EinsofMvmSwarmEngine, work_dir: Path, run_ab: bool = True) -> List[TaskResult]:
    results: List[TaskResult] = []

    # ---- ARM A: EINSOF-II + MVM SWARM + GHOST SHM + MATHESIS ----
    t0 = time.perf_counter()
    calls_a = []

    # MVM-1 (Logic): emit declarative JSON audit program (zero `exec()` on host)
    r_code = engine.call_mvm(
        role="mvm_logic",
        prompt=(
            "Emit a JSON audit program matching AUDIT_OPS_JSON_SCHEMA for rows with fields `budget` and `spent`: "
            "quarantine rows if `budget` or `spent` is non-finite, sum `budget` and `spent` over valid rows, "
            "and mark `over_budget_ids` where `spent` > `budget` (`op: gt`)."
        ),
        system="Emit strict JSON only matching the schema.",
        num_predict=180,
        json_schema=AUDIT_OPS_JSON_SCHEMA,
    )
    calls_a.append(r_code)
    prog_a = _extract_json_block(r_code.text)
    report_a: Dict[str, Any] = {}
    code_err = ""
    try:
        if prog_a is None:
            raise ValueError("Missing declarative audit JSON")
        report_a = evaluate_audit_ops_declarative(prog_a, L5_DATASET)
    except Exception as exc:
        code_err = str(exc)

    c_data, c_data_total = _verify_l5_report(report_a) if isinstance(report_a, dict) else (0, 5)

    # MVM-2 (Mathesis): compile & run state consolidation binary in native silicon via JSON-schema
    r_mth = engine.call_mvm(
        role="mvm_mathesis",
        prompt="Emit a Mathesis kernel spec JSON for dim=2048 with use_lyapunov=false.",
        system="Emit strict JSON matching the Mathesis kernel schema.",
        num_predict=96,
        json_schema=MATHESIS_JSON_SCHEMA,
    )
    calls_a.append(r_mth)
    mth_ir = _json_to_mathesis_ir(_extract_json_block(r_mth.text), default_dim=2048) or _extract_mathesis_ir(r_mth.text)
    mth_rcpt = engine.compile_and_run_mathesis(mth_ir, work_dir=work_dir) if mth_ir else None
    c_mth = 1 if (mth_rcpt and mth_rcpt.compiled and mth_rcpt.exit_code == 0) else 0

    # Ghost SHM Stiefel relay of verified mission state
    basis_a, _ = engine.embed_to_stiefel_basis([json.dumps(report_a, sort_keys=True), mth_ir or "EMPTY"])
    rec_a, shm_a = engine.relay_via_ghost_shm(basis_a, reference=basis_a, mode="basis_fixed")
    c_shm = 1 if (shm_a.admitted and rec_a is not None) else 0

    total_checks_a = c_data + c_mth + c_shm
    results.append(
        TaskResult(
            level="L5",
            task_id="L5_ARM_A_EINSOF_MVM_SWARM",
            domain="Misión End-to-End (Arm A: EINSOF-II + MVM + SHM + Mathesis)",
            passed=(total_checks_a == 7),
            checks_passed=total_checks_a,
            checks_total=7,
            total_tokens=sum(c.total_tokens for c in calls_a),
            prompt_tokens=sum(c.prompt_tokens for c in calls_a),
            completion_tokens=sum(c.completion_tokens for c in calls_a),
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            shm_slabs_used=1 if shm_a.admitted else 0,
            max_stiefel_defect=shm_a.stiefel_defect,
            mathesis_exit_code=mth_rcpt.exit_code if mth_rcpt else -1,
            models_used=[r_code.model, r_mth.model, engine.roster["mvm_embed"]],
            details={"report": report_a, "code_err": code_err, "shm_slab_id": shm_a.slab_id},
        )
    )

    # ---- ARM B: 1D TEXT MONOLITH BASELINE (No MVM Swarm, No Ghost SHM, No Mathesis) ----
    if run_ab:
        t1 = time.perf_counter()
        mono_prompt = (
            f"Analyze this dataset step by step in text, quarantine any row with non-numeric/NaN budget or spent, "
            f"then output a final JSON object with exact keys: "
            f"quarantined_ids, valid_count, total_budget, total_spent, over_budget_ids.\n"
            f"Dataset: {json.dumps(L5_DATASET)}"
        )
        r_mono = engine.call_mvm(
            role="monolith",
            prompt=mono_prompt,
            system="You are a single 1D text monolith LLM. Reason step by step and end with the JSON object.",
            num_predict=512,
        )
        mono_json = _extract_json_block(r_mono.text) or {}
        c_mono, _ = _verify_l5_report(mono_json)
        results.append(
            TaskResult(
                level="L5",
                task_id="L5_ARM_B_MONOLITH_1D_BASELINE",
                domain="Baseline A/B (Arm B: Monolito 1D Texto)",
                passed=(c_mono == 5),
                checks_passed=c_mono,
                checks_total=5,
                total_tokens=r_mono.total_tokens,
                prompt_tokens=r_mono.prompt_tokens,
                completion_tokens=r_mono.completion_tokens,
                latency_ms=round((time.perf_counter() - t1) * 1000.0, 2),
                shm_slabs_used=0,
                max_stiefel_defect=None,
                mathesis_exit_code=None,
                models_used=[r_mono.model],
                details={"parsed": mono_json, "raw_tail": r_mono.text[-260:]},
            )
        )

    return results
