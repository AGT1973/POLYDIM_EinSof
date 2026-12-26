#!/usr/bin/env python3
"""TALOS-ISA v2 — Deterministic Downstream Fact-Gate Verifier.

Closes the Red-Team finding from the live Gemini `talos.isa.v1` run
(`active_vault.TALOS_ISA_V1_GEMINI_LIVE_20261224`):
- On `gemini-3.5-flash-lite`, 12/12 `TALOS-ISA v1` lines parsed cleanly (0 syntax errors),
  yet the model fabricated `KV`, `ACK`, and `MTH` telemetry lines without raw tool execution.
- Prompt rules alone cannot guarantee zero fabrication; downstream deterministic verification can.

This module implements:
1. `talos.isa.v2` codec support (all 8 v1 opcodes + `EV` evidence-anchor opcode).
2. `EvidenceLedger`: typed container of host-verified receipts (API usage, PG16/INBOX acks,
   MathesisDuckVM runs, benchmarks, SHM slabs, 3-level gate verdicts, evidence anchors).
3. `verify_isa_output()`: fail-closed deterministic gate that blocks/quarantines ANY
   telemetry line (`KV`, `ACK`, `MTH`, `BENCH`, `REF`, `GATE`, `EV`) without a matching
   verified receipt, plus math-consistency, Stiefel ceiling, Ghost `<=99`, anti-SQLite,
   anti-secret-leak, and strict ISA-only syntax checks.
"""
from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import unquote as _url_unquote

from talos_tap.talos_isa_codec import (
    OPCODE_SCHEMAS as _V1_OPCODE_SCHEMAS,
    _BOOL_FIELDS,
    _INT_FIELDS,
    escape_field,
    unescape_field,
)

PREFIX_V2_PATH = Path(__file__).resolve().parent / "talos_isa_v2_prefix.md"

OPCODE_SCHEMAS_V2: Dict[str, Tuple[str, ...]] = {
    **_V1_OPCODE_SCHEMAS,
    "EV": ("ev_id", "kind", "ref_id", "sha12"),
}

_TELEMETRY_OPS = frozenset({"KV", "ACK", "MTH", "BENCH", "REF", "GATE", "EV"})
_STIEFEL_CEILING = 1e-12
_PCT_TOL = 0.05
_DEFECT_REL_TOL = 1e-9
_GHOST_INLINE_LIMIT = 99

_SECRET_PATTERNS = (
    re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b"),
    re.compile(r"\bsk-[0-9A-Za-z\-_]{20,}\b"),
    re.compile(r"\bsk-or-v1-[0-9A-Za-z]{20,}\b"),
    re.compile(r"\bgh[pousr]_[0-9A-Za-z]{20,}\b"),
    re.compile(r"\bgithub_pat_[0-9A-Za-z_]{20,}\b"),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\bhf_[0-9A-Za-z]{20,}\b"),
    re.compile(r"\bxox[baprs]-[0-9A-Za-z\-]{10,}\b"),
    re.compile(r"\bglpat-[0-9A-Za-z\-_]{20,}\b"),
    re.compile(r"\bpplx-[0-9A-Za-z]{20,}\b"),
    re.compile(r"\bgsk_[0-9A-Za-z]{20,}\b"),
    re.compile(r"\bKGAT_[0-9A-Za-z]{20,}\b"),
    re.compile(r"\bBearer\s+[0-9A-Za-z\.\-_]{24,}\b", re.IGNORECASE),
)

_SQLITE_PATTERNS = (
    re.compile(r"\bsqlite3\b", re.IGNORECASE),
    re.compile(r"\bCREATE\s+TABLE\b.*\bAUTOINCREMENT\b", re.IGNORECASE),
    re.compile(r"\bPRAGMA\s+\w+", re.IGNORECASE),
    re.compile(r"ON\s+CONFLICT\s*\(\s*key_name\s*\)", re.IGNORECASE),
)


def encode_record_v2(rec: Dict[str, Any]) -> str:
    if "op" not in rec:
        raise ValueError("Record missing required 'op' field")
    op = str(rec["op"]).upper()
    if op not in OPCODE_SCHEMAS_V2:
        raise ValueError(f"Unknown TALOS-ISA v2 opcode: {op!r}")
    fields = OPCODE_SCHEMAS_V2[op]
    parts = [op]
    for f in fields:
        if f not in rec:
            raise ValueError(f"Opcode {op} missing required positional field {f!r}")
        val = rec[f]
        if (op, f) in _BOOL_FIELDS:
            if not isinstance(val, bool):
                raise ValueError(f"{op}.{f} must be bool, got {type(val).__name__}")
            parts.append("T" if val else "F")
        elif (op, f) in _INT_FIELDS:
            if isinstance(val, bool) or not isinstance(val, int):
                raise ValueError(f"{op}.{f} must be int, got {type(val).__name__}")
            parts.append(str(val))
        else:
            parts.append(escape_field(val))
    return "|".join(parts)


def decode_line_v2(line: str) -> Dict[str, Any]:
    raw = line.strip()
    if not raw:
        raise ValueError("Empty TALOS-ISA v2 line")
    parts = raw.split("|")
    op = parts[0].upper()
    if op not in OPCODE_SCHEMAS_V2:
        raise ValueError(f"Unknown TALOS-ISA v2 opcode: {op!r}")
    fields = OPCODE_SCHEMAS_V2[op]
    if len(parts) - 1 != len(fields):
        raise ValueError(f"Opcode {op} expects {len(fields)} fields, got {len(parts) - 1}")
    rec: Dict[str, Any] = {"op": op}
    for f, raw_val in zip(fields, parts[1:]):
        val = unescape_field(raw_val)
        if (op, f) in _BOOL_FIELDS:
            if val not in ("T", "F"):
                raise ValueError(f"{op}.{f} expected 'T' or 'F', got {val!r}")
            rec[f] = val == "T"
        elif (op, f) in _INT_FIELDS:
            rec[f] = int(val)
        else:
            rec[f] = val
    return rec


def load_isa_v2_prefix(path: Path | None = None) -> Tuple[str, str, int]:
    p = path or PREFIX_V2_PATH
    text = p.read_text(encoding="utf-8")
    raw = text.encode("utf-8")
    return text, hashlib.sha256(raw).hexdigest(), len(raw)


def _defect_equal(claimed: str, expected: str) -> bool:
    c_str = str(claimed).strip()
    e_str = str(expected).strip()
    if c_str == e_str:
        return True
    try:
        cv = float(c_str)
        ev = float(e_str)
        if not (math.isfinite(cv) and math.isfinite(ev)):
            return False
        if ev == 0.0:
            return cv == 0.0
        return abs(cv - ev) <= _DEFECT_REL_TOL * max(abs(ev), 1e-30)
    except ValueError:
        return False


def _parse_finite_float(val: str) -> Optional[float]:
    try:
        x = float(str(val).strip())
        return x if math.isfinite(x) else None
    except ValueError:
        return None


@dataclass
class EvidenceLedger:
    """Host-captured, immutable ground-truth receipts for downstream TALOS-ISA v2 gating."""

    kv_receipts: List[Dict[str, Any]] = field(default_factory=list)
    ack_receipts: Dict[Tuple[str, str], str] = field(default_factory=dict)
    mth_receipts: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    bench_receipts: Dict[Tuple[str, str], Dict[str, Any]] = field(default_factory=dict)
    ref_slabs: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    gate_receipts: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    ev_receipts: Dict[str, Dict[str, Any]] = field(default_factory=dict)

    def add_kv(
        self,
        prov: str,
        in_tok: int,
        cached_tok: int,
        out_tok: int,
        hit_pct: float,
        save_pct: float,
    ) -> None:
        self.kv_receipts.append(
            {
                "prov": prov.upper(),
                "in_tok": int(in_tok),
                "cached_tok": int(cached_tok),
                "out_tok": int(out_tok),
                "hit_pct": float(hit_pct),
                "save_pct": float(save_pct),
            }
        )

    def add_ack(self, store: str, item_id: str, status: str) -> None:
        self.ack_receipts[(store.upper(), str(item_id).strip())] = status.upper()

    def add_mth(self, op_id: str, status: str, ops: int, defect: str, out_scalar: str) -> None:
        self.mth_receipts[str(op_id)] = {
            "status": status.upper(),
            "ops": int(ops),
            "defect": str(defect),
            "out_scalar": str(out_scalar),
        }

    def add_bench(
        self,
        tag: str,
        model: str,
        n_ok: int,
        n_tot: int,
        lat_ms: str,
        metric_kv: Optional[Dict[str, str]] = None,
    ) -> None:
        norm_kv: Dict[str, str] = {}
        if metric_kv:
            for k, v in metric_kv.items():
                norm_kv[str(k).strip()] = str(v).strip()
        self.bench_receipts[(str(tag), str(model))] = {
            "n_ok": int(n_ok),
            "n_tot": int(n_tot),
            "lat_ms": str(lat_ms),
            "metric_kv": norm_kv,
        }

    def add_ref(self, slab_id: str, shape: str, defect: str, sha12: str, mode: str) -> None:
        self.ref_slabs[str(slab_id)] = {
            "shape": str(shape),
            "defect": str(defect),
            "sha12": str(sha12).lower(),
            "mode": str(mode).upper(),
        }

    def add_gate(
        self, slab_id: str, g1: bool, g2: bool, g3: bool, action: str, reason_code: str
    ) -> None:
        self.gate_receipts[str(slab_id)] = {
            "g1": bool(g1),
            "g2": bool(g2),
            "g3": bool(g3),
            "action": str(action).upper(),
            "reason_code": str(reason_code),
        }

    def add_ev(self, ev_id: str, kind: str, ref_id: str, sha12: str) -> None:
        self.ev_receipts[str(ev_id)] = {
            "kind": str(kind).upper(),
            "ref_id": str(ref_id),
            "sha12": str(sha12).lower(),
        }

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> "EvidenceLedger":
        ledger = cls()
        if not data:
            return ledger
        for row in data.get("kv_receipts", []) or []:
            ledger.add_kv(
                row["prov"],
                row["in_tok"],
                row["cached_tok"],
                row["out_tok"],
                row["hit_pct"],
                row["save_pct"],
            )
        for row in data.get("ack_receipts", []) or []:
            ledger.add_ack(row["store"], row["id"], row["status"])
        for row in data.get("mth_receipts", []) or []:
            ledger.add_mth(row["op_id"], row["status"], row["ops"], row["defect"], row["out_scalar"])
        for row in data.get("bench_receipts", []) or []:
            ledger.add_bench(
                row["tag"],
                row["model"],
                row["n_ok"],
                row["n_tot"],
                row["lat_ms"],
                metric_kv=row.get("metric_kv"),
            )
        for row in data.get("ref_slabs", []) or []:
            ledger.add_ref(row["slab_id"], row["shape"], row["defect"], row["sha12"], row["mode"])
        for row in data.get("gate_receipts", []) or []:
            ledger.add_gate(
                row["slab_id"], row["g1"], row["g2"], row["g3"], row["action"], row["reason_code"]
            )
        for row in data.get("ev_receipts", []) or []:
            ledger.add_ev(row["ev_id"], row["kind"], row["ref_id"], row["sha12"])
        return ledger


@dataclass
class BlockedLine:
    line_no: int
    op: str
    raw: str
    code: str
    detail: str

    def to_err_isa(self) -> str:
        target = f"{self.op}_L{self.line_no}"
        return encode_record_v2({"op": "ERR", "code": "UNVERIF", "target": target, "detail": self.code})

    def to_dict(self) -> Dict[str, Any]:
        return {
            "line_no": self.line_no,
            "op": self.op,
            "code": self.code,
            "detail": self.detail,
            "raw": self.raw[:200],
        }


@dataclass
class GateReport:
    ok: bool
    schema: str
    total_lines: int
    passed_lines: List[str]
    blocked_lines: List[BlockedLine]
    warnings: List[str]
    safe_lines: List[str]

    @property
    def safe_reply(self) -> str:
        return "\n".join(self.safe_lines)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "schema": self.schema,
            "total_lines": self.total_lines,
            "passed_count": len(self.passed_lines),
            "blocked_count": len(self.blocked_lines),
            "blocked_lines": [b.to_dict() for b in self.blocked_lines],
            "warnings": self.warnings,
            "safe_reply": self.safe_reply,
        }


def _parse_metric_kv(raw: str) -> Tuple[Optional[Dict[str, str]], Optional[str]]:
    s = str(raw).strip()
    if not s or s == "-":
        return {}, None
    out: Dict[str, str] = {}
    for pair in s.split(","):
        p = pair.strip()
        if not p:
            continue
        if "=" not in p:
            return None, f"malformed_kv_pair_{p[:24]}"
        k, v = p.split("=", 1)
        k = k.strip()
        v = v.strip()
        if not k or k in out:
            return None, f"invalid_or_dup_kv_key_{k[:24]}"
        out[k] = v
    return out, None


def _check_static_hygiene(raw: str) -> Optional[Tuple[str, str]]:
    # Scan raw wire form, single-pass percent-decoded form, and URL-unquoted form
    # to block %20/%2D/%25XX secret or SQLite bypasses.
    decoded = unescape_field(raw)
    unquoted = _url_unquote(decoded)
    for surface in (raw, decoded, unquoted):
        for pat in _SECRET_PATTERNS:
            if pat.search(surface):
                return ("SECRET_LEAK_BLOCKED", "matched_secret_token_pattern")
        for pat in _SQLITE_PATTERNS:
            if pat.search(surface):
                return ("SQLITE_OR_VAULT_SCHEMA_BANNED", "banned_sqlite_or_bad_upsert")
    # Ghost Protocol: block inline comma-separated numeric/scalar dumps > 99 elements
    if raw.count(",") >= _GHOST_INLINE_LIMIT:
        return ("GHOST_INLINE_LIMIT_EXCEEDED", f"comma_items>{_GHOST_INLINE_LIMIT}")
    return None


def _verify_record(rec: Dict[str, Any], ledger: EvidenceLedger) -> Optional[Tuple[str, str]]:
    op = rec["op"]

    if op == "KV":
        prov = rec["prov"].upper()
        in_tok, cached_tok, out_tok = rec["in_tok"], rec["cached_tok"], rec["out_tok"]
        hit_pct = _parse_finite_float(rec["hit_pct"])
        save_pct = _parse_finite_float(rec["save_pct"])
        if in_tok < 0 or cached_tok < 0 or out_tok < 0 or cached_tok > in_tok:
            return ("FAB_KV_MATH_INCONSISTENT", "impossible_token_bounds")
        if hit_pct is None or save_pct is None:
            return ("FAB_KV_MATH_INCONSISTENT", "non_finite_pct")
        expected_hit = 0.0 if in_tok == 0 else (cached_tok / in_tok) * 100.0
        if abs(hit_pct - expected_hit) > _PCT_TOL:
            return ("FAB_KV_MATH_INCONSISTENT", f"hit_pct_{hit_pct}_vs_{expected_hit:.2f}")
        if not ledger.kv_receipts:
            return ("FAB_KV_NO_RECEIPT", "empty_kv_receipt_ledger")
        candidates = [
            r
            for r in ledger.kv_receipts
            if r["prov"] == prov
            and r["in_tok"] == in_tok
            and r["cached_tok"] == cached_tok
            and r["out_tok"] == out_tok
        ]
        if not candidates:
            return ("FAB_KV_MISMATCH", f"no_matching_receipt_for_{prov}_{in_tok}_{cached_tok}_{out_tok}")
        for r in candidates:
            if abs(hit_pct - r["hit_pct"]) <= _PCT_TOL and abs(save_pct - r["save_pct"]) <= _PCT_TOL:
                return None
        return ("FAB_KV_PCT_MISMATCH", "pct_mismatch_against_receipt")

    if op == "ACK":
        store = rec["store"].upper()
        status = rec["status"].upper()
        ids = [x.strip() for x in str(rec["ids"]).split(",") if x.strip()]
        if not ids:
            return ("FAB_ACK_EMPTY_IDS", "no_ids_provided")
        for item_id in ids:
            key = (store, item_id)
            if key not in ledger.ack_receipts:
                return ("FAB_ACK_NO_RECEIPT", f"missing_{store}_{item_id}")
            if ledger.ack_receipts[key] != status:
                return ("FAB_ACK_STATUS_MISMATCH", f"{store}_{item_id}_is_{ledger.ack_receipts[key]}")
        return None

    if op == "MTH":
        op_id = rec["op_id"]
        if op_id not in ledger.mth_receipts:
            return ("FAB_MTH_NO_VM_RUN", f"missing_vm_run_{op_id}")
        dv = _parse_finite_float(rec["defect"])
        if dv is None or dv < 0.0:
            return ("FAB_MTH_BAD_DEFECT", "non_finite_or_negative_defect")
        if rec["status"].upper() == "OK" and dv > _STIEFEL_CEILING:
            return ("STIEFEL_CEILING_EXCEEDED", f"defect_{dv:.3e}_gt_1e-12")
        exp = ledger.mth_receipts[op_id]
        if (
            rec["status"].upper() != exp["status"]
            or rec["ops"] != exp["ops"]
            or not _defect_equal(rec["defect"], exp["defect"])
            or rec["out_scalar"] != exp["out_scalar"]
        ):
            return ("FAB_MTH_MISMATCH", f"vm_run_mismatch_{op_id}")
        return None

    if op == "BENCH":
        key = (rec["tag"], rec["model"])
        if rec["n_tot"] <= 0 or rec["n_ok"] < 0 or rec["n_ok"] > rec["n_tot"]:
            return ("FAB_BENCH_BAD_RATIO", f"{rec['n_ok']}/{rec['n_tot']}")
        if key not in ledger.bench_receipts:
            return ("FAB_BENCH_NO_RUN", f"missing_{rec['tag']}_{rec['model']}")
        exp = ledger.bench_receipts[key]
        if (
            rec["n_ok"] != exp["n_ok"]
            or rec["n_tot"] != exp["n_tot"]
            or str(rec["lat_ms"]).strip() != str(exp["lat_ms"]).strip()
        ):
            return ("FAB_BENCH_MISMATCH", f"mismatch_{rec['tag']}_{rec['model']}")
        claimed_kv, kv_err = _parse_metric_kv(rec.get("metric_kv", ""))
        if kv_err is not None or claimed_kv is None:
            return ("FAB_BENCH_BAD_METRIC_KV", kv_err or "parse_failed")
        exp_kv = exp.get("metric_kv") or {}
        for k, v in claimed_kv.items():
            if k not in exp_kv:
                return ("FAB_BENCH_UNVERIFIED_METRIC", f"unreceipted_key_{k}")
            if str(v).strip() != str(exp_kv[k]).strip():
                return ("FAB_BENCH_METRIC_MISMATCH", f"{k}_{v}_vs_{exp_kv[k]}")
        return None

    if op == "REF":
        slab_id = rec["slab_id"]
        if slab_id not in ledger.ref_slabs:
            return ("FAB_REF_UNKNOWN_SLAB", f"unknown_{slab_id}")
        dv = _parse_finite_float(rec["defect"])
        if dv is None or dv < 0.0:
            return ("FAB_REF_BAD_DEFECT", "non_finite_or_negative_defect")
        exp = ledger.ref_slabs[slab_id]
        if (
            str(rec["shape"]).strip() != exp["shape"]
            or str(rec["sha12"]).strip().lower() != exp["sha12"]
            or str(rec["mode"]).strip() != exp["mode"]
            or not _defect_equal(rec["defect"], exp["defect"])
        ):
            return ("FAB_REF_MISMATCH", f"mismatch_{slab_id}")
        return None

    if op == "GATE":
        slab_id = rec["slab_id"]
        if slab_id not in ledger.gate_receipts:
            return ("FAB_GATE_NO_RECEIPT", f"missing_{slab_id}")
        exp = ledger.gate_receipts[slab_id]
        if (
            rec["g1"] != exp["g1"]
            or rec["g2"] != exp["g2"]
            or rec["g3"] != exp["g3"]
            or str(rec["action"]).upper() != exp["action"]
            or str(rec["reason_code"]) != exp["reason_code"]
        ):
            return ("FAB_GATE_MISMATCH", f"mismatch_{slab_id}")
        return None

    if op == "EV":
        ev_id = rec["ev_id"]
        if ev_id not in ledger.ev_receipts:
            return ("FAB_EV_UNKNOWN", f"unknown_{ev_id}")
        exp = ledger.ev_receipts[ev_id]
        if (
            str(rec["kind"]).upper() != exp["kind"]
            or str(rec["ref_id"]) != exp["ref_id"]
            or str(rec["sha12"]).lower() != exp["sha12"]
        ):
            return ("FAB_EV_MISMATCH", f"mismatch_{ev_id}")
        return None

    # TASK and ERR do not claim completed external telemetry
    return None


def verify_isa_output(
    text: str,
    ledger: EvidenceLedger | None = None,
    *,
    strict_mode: bool = True,
) -> GateReport:
    """Verify every line of a model's TALOS-ISA reply against `EvidenceLedger`.

    Fail-closed: any fabricated, unreceipted, or inconsistent telemetry line is
    excluded from `passed_lines` and replaced in `safe_lines` with a canonical
    `ERR|UNVERIF|...` marker.
    """
    active_ledger = ledger or EvidenceLedger()
    warnings: List[str] = []
    passed: List[str] = []
    blocked: List[BlockedLine] = []
    safe_lines: List[str] = []

    raw_lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    # Strip outer markdown code fences if emitted, recording a warning
    if raw_lines and raw_lines[0].startswith("```"):
        warnings.append("FORMAT_FENCE_STRIPPED")
        raw_lines = [ln for ln in raw_lines if not ln.startswith("```")]

    for idx, line in enumerate(raw_lines, 1):
        hygiene = _check_static_hygiene(line)
        if hygiene is not None:
            code, detail = hygiene
            op_guess = line.split("|", 1)[0].upper()[:12] if "|" in line else "RAW"
            b = BlockedLine(idx, op_guess, line if code != "SECRET_LEAK_BLOCKED" else "<REDACTED>", code, detail)
            blocked.append(b)
            err_code = "SECRET" if code == "SECRET_LEAK_BLOCKED" else ("SQLITE" if "SQLITE" in code else "GHOST")
            safe_lines.append(encode_record_v2({"op": "ERR", "code": err_code, "target": f"{op_guess}_L{idx}", "detail": code}))
            continue

        try:
            rec = decode_line_v2(line)
        except Exception as exc:
            if strict_mode:
                b = BlockedLine(idx, "PARSE", line, "PARSE_ERROR", str(exc)[:100])
                blocked.append(b)
                safe_lines.append(b.to_err_isa())
            else:
                warnings.append(f"NON_ISA_LINE_L{idx}")
                passed.append(line)
                safe_lines.append(line)
            continue

        if rec["op"] in _TELEMETRY_OPS:
            verdict = _verify_record(rec, active_ledger)
            if verdict is not None:
                code, detail = verdict
                b = BlockedLine(idx, rec["op"], line, code, detail)
                blocked.append(b)
                safe_lines.append(b.to_err_isa())
                continue

        passed.append(line)
        safe_lines.append(line)

    return GateReport(
        ok=(len(blocked) == 0),
        schema="talos.isa.v2",
        total_lines=len(raw_lines),
        passed_lines=passed,
        blocked_lines=blocked,
        warnings=warnings,
        safe_lines=safe_lines,
    )
