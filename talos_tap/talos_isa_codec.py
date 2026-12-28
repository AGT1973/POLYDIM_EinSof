#!/usr/bin/env python3
"""TALOS-ISA v1 — Lossless positional opcode codec + multi-tokenizer benchmark.

Why this exists:
- Closed frontier APIs (Gemini, Claude, OpenAI) do NOT expose raw KV tensors.
- They DO cache a byte-identical static prefix (`>= 4,096` tokens) as GPU-resident KV.
- Sending dynamic payloads as verbose Markdown or repeated-key JSON wastes uncached tokens.
- `TALOS-ISA v1` replaces repeated JSON keys with 1-token uppercase ASCII opcodes + `|`
  delimiters, strictly avoiding Base64/Unicode glyphs that BPE tokenizers fragment.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Tuple

PREFIX_PATH = Path(__file__).resolve().parent / "talos_isa_prefix.md"

OPCODE_SCHEMAS: Dict[str, Tuple[str, ...]] = {
    "REF": ("slab_id", "shape", "defect", "sha12", "mode"),
    "MTH": ("op_id", "status", "ops", "defect", "out_scalar"),
    "GATE": ("slab_id", "g1", "g2", "g3", "action", "reason_code"),
    "BENCH": ("tag", "model", "n_ok", "n_tot", "lat_ms", "metric_kv"),
    "KV": ("prov", "in_tok", "cached_tok", "out_tok", "hit_pct", "save_pct"),
    "TASK": ("verb", "target", "constraint", "reply_fmt"),
    "ERR": ("code", "target", "detail"),
    "ACK": ("store", "ids", "status"),
}

_INT_FIELDS = {
    ("MTH", "ops"),
    ("BENCH", "n_ok"),
    ("BENCH", "n_tot"),
    ("KV", "in_tok"),
    ("KV", "cached_tok"),
    ("KV", "out_tok"),
}
_BOOL_FIELDS = {("GATE", "g1"), ("GATE", "g2"), ("GATE", "g3")}


def escape_field(value: Any) -> str:
    s = str(value)
    return (
        s.replace("%", "%25")
        .replace("|", "%7C")
        .replace(";", "%3B")
        .replace("\r", "%0D")
        .replace("\n", "%0A")
    )


def unescape_field(value: str) -> str:
    # Single-pass percent decoder to prevent double-unescaping bugs
    out: List[str] = []
    i = 0
    n = len(value)
    mapping = {"25": "%", "7C": "|", "3B": ";", "0D": "\r", "0A": "\n"}
    while i < n:
        ch = value[i]
        if ch == "%" and i + 2 < n:
            code = value[i + 1 : i + 3].upper()
            if code in mapping:
                out.append(mapping[code])
                i += 3
                continue
        out.append(ch)
        i += 1
    return "".join(out)


def encode_record(rec: Dict[str, Any]) -> str:
    if "op" not in rec:
        raise ValueError("Record missing required 'op' field")
    op = str(rec["op"]).upper()
    if op not in OPCODE_SCHEMAS:
        raise ValueError(f"Unknown TALOS-ISA opcode: {op!r}")
    fields = OPCODE_SCHEMAS[op]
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


def decode_line(line: str) -> Dict[str, Any]:
    raw = line.strip()
    if not raw:
        raise ValueError("Empty TALOS-ISA line")
    parts = raw.split("|")
    op = parts[0].upper()
    if op not in OPCODE_SCHEMAS:
        raise ValueError(f"Unknown TALOS-ISA opcode: {op!r}")
    fields = OPCODE_SCHEMAS[op]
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


def encode_batch(records: List[Dict[str, Any]]) -> str:
    return "\n".join(encode_record(r) for r in records)


def decode_batch(payload: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for line in payload.splitlines():
        if line.strip():
            out.append(decode_line(line))
    return out


def load_isa_prefix(path: Path | None = None) -> Tuple[str, str, int]:
    p = path or PREFIX_PATH
    text = p.read_text(encoding="utf-8")
    raw = text.encode("utf-8")
    return text, hashlib.sha256(raw).hexdigest(), len(raw)


def render_json_equivalent(records: List[Dict[str, Any]]) -> str:
    return json.dumps(records, separators=(",", ":"), ensure_ascii=True)


def render_markdown_equivalent(records: List[Dict[str, Any]]) -> str:
    lines: List[str] = []
    for r in records:
        op = r["op"]
        if op == "REF":
            lines.append(
                f"- **Slab Reference `{r['slab_id']}`**: matrix shape `{r['shape']}`, "
                f"unnormalized Frobenius Stiefel defect `{r['defect']}`, sideband SHA-256 prefix `{r['sha12']}`, mode `{r['mode']}`."
            )
        elif op == "GATE":
            lines.append(
                f"- **Admissibility Gate `{r['slab_id']}`**: Gate1=`{r['g1']}`, Gate2=`{r['g2']}`, "
                f"Gate3=`{r['g3']}`, action=`{r['action']}`, reason=`{r['reason_code']}`."
            )
        elif op == "MTH":
            lines.append(
                f"- **MathesisDuckVM `{r['op_id']}`**: status `{r['status']}`, executed `{r['ops']}` ops, "
                f"defect `{r['defect']}`, output register `{r['out_scalar']}`."
            )
        elif op == "BENCH":
            lines.append(
                f"- **Benchmark `{r['tag']}` (`{r['model']}`)**: passed `{r['n_ok']}/{r['n_tot']}`, "
                f"latency `{r['lat_ms']}` ms, extra metrics `{r['metric_kv']}`."
            )
        elif op == "KV":
            lines.append(
                f"- **KV Telemetry (`{r['prov']}`)**: input `{r['in_tok']}` tok, cached `{r['cached_tok']}` tok, "
                f"output `{r['out_tok']}` tok, hit `{r['hit_pct']}%`, savings `{r['save_pct']}%`."
            )
        elif op == "TASK":
            lines.append(
                f"- **Task (`{r['verb']}`)**: target `{r['target']}`, constraints `{r['constraint']}`, format `{r['reply_fmt']}`."
            )
        elif op == "ERR":
            lines.append(
                f"- **Error (`{r['code']}`)**: target `{r['target']}`, detail `{r['detail']}`."
            )
        elif op == "ACK":
            lines.append(
                f"- **Ack (`{r['store']}`)**: ids `{r['ids']}`, status `{r['status']}`."
            )
    return "\n".join(lines)


def sample_workload() -> List[Dict[str, Any]]:
    """Representative 12-statement multi-subsystem TALOS turn."""
    return [
        {"op": "REF", "slab_id": "slab_42", "shape": "128x16", "defect": "8.18e-16", "sha12": "abcd1234ef56", "mode": "BF"},
        {"op": "GATE", "slab_id": "slab_42", "g1": True, "g2": True, "g3": False, "action": "DROP", "reason_code": "REJ_G3_ROT"},
        {"op": "REF", "slab_id": "slab_43", "shape": "768x64", "defect": "4.93e-16", "sha12": "98fe76dc54ba", "mode": "GQ"},
        {"op": "GATE", "slab_id": "slab_43", "g1": True, "g2": True, "g3": True, "action": "ACC", "reason_code": "OK_GQ"},
        {"op": "MTH", "op_id": "stiefel_y", "status": "OK", "ops": 3, "defect": "3.15e-16", "out_scalar": "HALT_EQ"},
        {"op": "BENCH", "tag": "v7_ood64", "model": "qwen3-1.7b", "n_ok": 19, "n_tot": 64, "lat_ms": "-", "metric_kv": "eval=0.6888,def=9.39e-16"},
        {"op": "BENCH", "tag": "v7_ood64", "model": "granite-4-micro", "n_ok": 21, "n_tot": 64, "lat_ms": "-", "metric_kv": "eval=0.2043,def=1.13e-15"},
        {"op": "BENCH", "tag": "v7_ood64", "model": "gemma4-31b", "n_ok": 35, "n_tot": 64, "lat_ms": "2526280", "metric_kv": "eval=0.1602,def=1.18e-15,vok=63,sq=0"},
        {"op": "KV", "prov": "GEM", "in_tok": 60200, "cached_tok": 58100, "out_tok": 128, "hit_pct": "96.51", "save_pct": "91.68"},
        {"op": "ERR", "code": "UNVERIF", "target": "aladin_job_9", "detail": "no_raw_log"},
        {"op": "ACK", "store": "INBOX", "ids": "25055,25057", "status": "OK"},
        {"op": "TASK", "verb": "EVAL", "target": "v8_grounding", "constraint": "RC0,PG16", "reply_fmt": "ISA"},
    ]


def benchmark_tokenizers(records: List[Dict[str, Any]] | None = None) -> Dict[str, Any]:
    recs = records or sample_workload()
    isa_txt = encode_batch(recs)
    json_txt = render_json_equivalent(recs)
    md_txt = render_markdown_equivalent(recs)
    prefix_txt, prefix_sha, prefix_bytes = load_isa_prefix()

    # Exact lossless round-trip assertion
    decoded = decode_batch(isa_txt)
    assert decoded == recs, "TALOS-ISA round-trip mismatch!"

    results: Dict[str, Any] = {
        "prefix_bytes": prefix_bytes,
        "prefix_sha256": prefix_sha,
        "dynamic_bytes": {"markdown": len(md_txt), "json": len(json_txt), "talos_isa": len(isa_txt)},
        "tokenizers": {},
    }

    # 1. OpenAI tiktoken (cl100k_base & o200k_base)
    try:
        import tiktoken  # type: ignore

        for enc_name in ("o200k_base", "cl100k_base"):
            enc = tiktoken.get_encoding(enc_name)
            pt = len(enc.encode(prefix_txt))
            mt = len(enc.encode(md_txt))
            jt = len(enc.encode(json_txt))
            it = len(enc.encode(isa_txt))
            results["tokenizers"][enc_name] = {
                "prefix_tokens": pt,
                "markdown_tokens": mt,
                "json_tokens": jt,
                "talos_isa_tokens": it,
                "vs_json_pct": round((1.0 - it / jt) * 100.0, 2),
                "vs_markdown_pct": round((1.0 - it / mt) * 100.0, 2),
            }
    except Exception as e:
        results["tiktoken_error"] = str(e)

    # 2. Local open-weight HF tokenizers (Qwen3, Granite-4)
    _pmtp_base = Path(__file__).resolve().parents[2] / "PMTP"
    _kit_base = _pmtp_base / "student_kit_einsof_pmtp" / "kaggle_einsof3_outputs"
    hf_toks = {
        "qwen3_local": _kit_base / "account_1_v7" / "einsof3_qwen3_v7_out" / "tokenizer.json",
        "granite4_local": _kit_base / "account_2_v7" / "einsof3_granite_v7_out" / "tokenizer.json",
    }
    try:
        from tokenizers import Tokenizer  # type: ignore

        for name, path in hf_toks.items():
            if not path.exists():
                continue
            tok = Tokenizer.from_file(str(path))
            pt = len(tok.encode(prefix_txt).ids)
            mt = len(tok.encode(md_txt).ids)
            jt = len(tok.encode(json_txt).ids)
            it = len(tok.encode(isa_txt).ids)
            results["tokenizers"][name] = {
                "prefix_tokens": pt,
                "markdown_tokens": mt,
                "json_tokens": jt,
                "talos_isa_tokens": it,
                "vs_json_pct": round((1.0 - it / jt) * 100.0, 2),
                "vs_markdown_pct": round((1.0 - it / mt) * 100.0, 2),
            }
    except Exception as e:
        results["hf_tokenizer_error"] = str(e)

    # 3. Amortized 10-turn effective input cost (prefix paid once at 1.0x write, then cached read)
    # Using o200k_base if present, else first available tokenizer
    ref_key = "o200k_base" if "o200k_base" in results["tokenizers"] else next(iter(results["tokenizers"]), None)
    if ref_key:
        m = results["tokenizers"][ref_key]
        pt, jt, it = m["prefix_tokens"], m["json_tokens"], m["talos_isa_tokens"]
        turns = 10
        no_cache_json = turns * (pt + jt)
        # Provider read multipliers: Gemini 0.05 (95% dcto), Claude 1h (2.0 write + 0.10 read), OpenAI 24h (1.0 write + 0.10 read)
        gem_isa = pt + it + (turns - 1) * (0.05 * pt + it)
        cld_1h_isa = 2.0 * pt + it + (turns - 1) * (0.10 * pt + it)
        oai_24h_isa = pt + it + (turns - 1) * (0.10 * pt + it)
        results["amortized_10_turns_ref"] = {
            "tokenizer": ref_key,
            "turns": turns,
            "no_cache_prefix_plus_json_eff_tok": round(no_cache_json, 1),
            "gemini_95pct_isa_eff_tok": round(gem_isa, 1),
            "gemini_savings_pct": round((1.0 - gem_isa / no_cache_json) * 100.0, 2),
            "claude_1h_isa_eff_tok": round(cld_1h_isa, 1),
            "claude_1h_savings_pct": round((1.0 - cld_1h_isa / no_cache_json) * 100.0, 2),
            "openai_24h_isa_eff_tok": round(oai_24h_isa, 1),
            "openai_24h_savings_pct": round((1.0 - oai_24h_isa / no_cache_json) * 100.0, 2),
        }
    return results


if __name__ == "__main__":
    print(json.dumps(benchmark_tokenizers(), indent=2))
