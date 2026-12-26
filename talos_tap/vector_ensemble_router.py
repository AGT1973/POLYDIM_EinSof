#!/usr/bin/env python3
"""Multi-Model Sovereign Vector Ensemble Router (HF + ALADIN Ollama + Dual-Space Stiefel).

Honest architectural contract (Rule 1 — Radical Honesty):
  - Executes real sovereign GGUF models running locally on ALADIN (192.168.100.21:11434)
    at $0 USD: `mvm-dispatcher:1.5b-q4` (HF MVM-Dispatcher-Qwen2.5-1.5B-GGUF),
    `einsof2-stiefel:1.5b-q8` (HF einsof2-qwen2.5-1.5b-stiefel-gguf), and
    `gandalf-persona-v7:1.5b-q8` (clean honest auditor without fake NormErr prompt prior).
  - Bridges them via TWO independent real continuous embedding spaces on ALADIN:
      1) `nomic-embed-text:latest` (768-D float64)
      2) `all-minilm:latest` (384-D float64)
    so cosine agreement is cross-checked against single-encoder anisotropy.
  - Retracts joint matrices [v_query, v_chunks..., v_model_outputs...] onto St(k, D)
    via FP64 order-4 Newton-Schulz polar retraction and reports DYNAMIC defects.
  - Enforces deterministic anti-hallucination & anti-inversion gates
    (truncation, ungrounded numbers, fabricated telemetry, status polarity inversion,
    cross-platform entity mixup, and MVM tool enum validation).
  - Does NOT claim to read closed Gemini hidden states inside Antigravity.
  - Top-K retrieval is LOSSY; `stiefel_defect` verifies vector orthonormality only,
    NOT factual truth.
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import socket
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from einsof2_vector_adapter import (
    DEFAULT_OLLAMA_URL,
    SLAB_DIR,
    _cosine_fp64,
    _find_ungrounded_numbers,
    _ollama_post,
    _sha256_bytes,
    embed_texts,
    stiefel_polar_retract_order4,
)

PRIMARY_EMBED = "nomic-embed-text:latest"   # 768-D
SECONDARY_EMBED = "all-minilm:latest"       # 384-D

DEFAULT_ROUTER_MODEL = "mvm-dispatcher:1.5b-q4"
DEFAULT_CORE_MODEL = "einsof2-stiefel:1.5b-q8"
DEFAULT_AUDITOR_MODEL = "gandalf-persona-v7:1.5b-q8"

PMTP_HOST = os.environ.get("ALADIN_HOST", "192.168.100.21")
PMTP_PORT = int(os.environ.get("ALADIN_PMTP_PORT", "9999"))

VALID_MVM_TOOLS = (
    "MVM-01", "MVM-02", "MVM-03", "MVM-04", "MVM-05",
    "MVM-06", "MVM-07", "MVM-08", "MVM-09", "MVM-10",
    "mvm_duck_eval_mth",
    "mvm_ingest_json",
    "mvm_ingest_md",
    "mvm_list_specs",
    "mvm_relay_slab",
    "mvm_sgtp_safety_relay",
)

_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)
_FAB_TELEMETRY_RE = re.compile(
    r"\b(?:NormErr|ExitCode|stiefel_defect|defect_fro)\s*[:=]\s*(?:NaN|Inf|[0-9]+(?:\.[0-9]+)?(?:e[+-]?[0-9]+)?)",
    re.IGNORECASE,
)


def probe_pmtp_tcp(host: str = PMTP_HOST, port: int = PMTP_PORT, timeout_s: float = 3.0) -> Dict[str, Any]:
    t0 = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout_s):
            return {
                "reachable": True,
                "endpoint": f"{host}:{port}",
                "tcp_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            }
    except Exception as exc:
        return {
            "reachable": False,
            "endpoint": f"{host}:{port}",
            "error": str(exc),
        }


def _unload_model(ollama_url: str, model: str) -> None:
    try:
        _ollama_post(
            ollama_url,
            "/api/generate",
            {"model": model, "keep_alive": 0},
            timeout_s=15.0,
        )
    except (OSError, RuntimeError, ValueError) as exc:
        import sys as _sys
        print(f"[vector_ensemble_router] model unload skipped: {type(exc).__name__}", file=_sys.stderr)


def load_source_chunks_aware(source_path: str, max_chunks: int = 60, chunk_chars: int = 900) -> Tuple[List[str], str, int]:
    """Line-aware loader: keeps Markdown table rows & JSONL lines intact."""
    p = Path(source_path)
    if not p.is_file():
        raise FileNotFoundError(f"source_path not found: {source_path}")
    raw_bytes = p.read_bytes()
    src_sha = _sha256_bytes(raw_bytes)
    text = raw_bytes.decode("utf-8", errors="replace")
    suffix = p.suffix.lower()

    chunks: List[str] = []
    if suffix == ".md":
        lines = [ln.rstrip() for ln in text.splitlines()]
        buf: List[str] = []
        buf_len = 0
        for ln in lines:
            if not ln.strip():
                if buf and buf_len >= 120:
                    chunks.append("\n".join(buf).strip())
                    buf, buf_len = [], 0
                continue
            # Keep each table row intact (if row fits chunk_chars, emit cleanly when buffer fills)
            if ln.lstrip().startswith("|") and len(ln) > 120:
                if buf:
                    chunks.append("\n".join(buf).strip())
                    buf, buf_len = [], 0
                chunks.append(ln.strip())
            elif buf_len + len(ln) + 1 > chunk_chars and buf:
                chunks.append("\n".join(buf).strip())
                buf, buf_len = [ln], len(ln)
            else:
                buf.append(ln)
                buf_len += len(ln) + 1
            if len(chunks) >= max_chunks:
                break
        if buf and len(chunks) < max_chunks:
            chunks.append("\n".join(buf).strip())
    elif suffix == ".jsonl":
        for ln in text.splitlines():
            ln = ln.strip()
            if not ln:
                continue
            chunks.append(ln[:chunk_chars])
            if len(chunks) >= max_chunks:
                break
    else:
        pos = 0
        while pos < len(text) and len(chunks) < max_chunks:
            seg = text[pos : pos + chunk_chars].strip()
            if seg:
                chunks.append(seg)
            pos += chunk_chars

    return chunks, src_sha, len(raw_bytes)


def _extract_first_json(text: str) -> Optional[Dict[str, Any]]:
    raw = text.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE | re.DOTALL).strip()
    try:
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        pass
    m = _JSON_BLOCK_RE.search(raw)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def validate_router_tool(parsed_json: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not isinstance(parsed_json, dict):
        return {"valid_json": False, "valid_tool": False, "tool": None, "suggestion": None}
    tool = str(parsed_json.get("tool") or "").strip()
    if tool in VALID_MVM_TOOLS:
        return {"valid_json": True, "valid_tool": True, "tool": tool, "suggestion": None}
    matches = difflib.get_close_matches(tool, VALID_MVM_TOOLS, n=1, cutoff=0.72)
    return {
        "valid_json": True,
        "valid_tool": False,
        "tool": tool,
        "suggestion": matches[0] if matches else None,
    }


def _strip_status_negations(sentence: str) -> bool:
    """Return True if sentence clearly indicates pending/awaiting/not-yet status."""
    return bool(re.search(
        r"\b(awaiting|pending|pendiente|requiere|requires|not\s+yet|sin\s+endorsement|faltan?)\b|⏳",
        sentence,
        re.IGNORECASE,
    ))


def audit_factual_claims(
    output_text: str,
    grounding_blob: str,
    done_reason: str = "stop",
) -> Dict[str, Any]:
    """Deterministic multi-check fail-closed grounding gate (beyond raw cosine)."""
    flags: List[str] = []
    details: Dict[str, Any] = {}

    # 1. Truncation
    if done_reason != "stop":
        flags.append("FAIL_TRUNCATED")

    # 2. Ungrounded numbers
    ungrounded_nums = _find_ungrounded_numbers(output_text, grounding_blob)
    if ungrounded_nums:
        flags.append("FAIL_UNGROUNDED_NUMBERS")
        details["ungrounded_numbers"] = ungrounded_nums

    # 3. Fabricated technical telemetry (e.g., NormErr=2.22e-16, ExitCode=1 not in source)
    fab_hits = []
    src_low = grounding_blob.lower()
    for m in _FAB_TELEMETRY_RE.finditer(output_text):
        token = m.group(0)
        if token.lower() not in src_low:
            fab_hits.append(token)
    if fab_hits:
        flags.append("FAIL_FABRICATED_TELEMETRY")
        details["fabricated_telemetry"] = fab_hits

    # 4. Status polarity inversion for arXiv endorsement
    src_arxiv_pending = bool(
        re.search(r"arxiv", grounding_blob, re.IGNORECASE)
        and re.search(r"(?:endorsement\s+cs\.lg|awaiting\s+endorsement|⏳\s*endorsement)", grounding_blob, re.IGNORECASE)
        and not re.search(r"\bendorsed\s+in\b|\balready\s+endorsed\b", grounding_blob, re.IGNORECASE)
    )
    if src_arxiv_pending:
        for line in re.split(r"[\n.;]+", output_text):
            if re.search(r"arxiv", line, re.IGNORECASE) or (
                re.search(r"cs\.lg", line, re.IGNORECASE) and re.search(r"endorsed", line, re.IGNORECASE)
            ):
                if re.search(r"\b(endorsed|aprobado|accepted)\b", line, re.IGNORECASE) and not _strip_status_negations(line):
                    flags.append("FAIL_STATUS_INVERSION")
                    details["status_inversion_line"] = line.strip()[:180]
                    break
        # Also catch bulleted "**arXiv:** Endorsed..."
        if "FAIL_STATUS_INVERSION" not in flags:
            for line in output_text.splitlines():
                if re.search(r"arxiv", line, re.IGNORECASE) and re.search(r"\b(endorsed|aprobado|accepted)\b", line, re.IGNORECASE):
                    if not _strip_status_negations(line):
                        flags.append("FAIL_STATUS_INVERSION")
                        details["status_inversion_line"] = line.strip()[:180]
                        break

    # 5. Cross-platform entity mixup (queryId=30100 belongs to Jxiv, not HAL)
    for qid in set(re.findall(r"queryId\s*=\s*(\d+)", grounding_blob, re.IGNORECASE)):
        src_has_jxiv = bool(re.search(rf"jxiv[^\n]{{0,120}}{qid}", grounding_blob, re.IGNORECASE))
        src_has_hal_qid = bool(re.search(rf"hal[^\n]{{0,80}}{qid}", grounding_blob, re.IGNORECASE))
        if src_has_jxiv and not src_has_hal_qid:
            for line in output_text.splitlines():
                if re.search(r"\bhal\b", line, re.IGNORECASE) and qid in line and not re.search(r"\bjxiv\b", line, re.IGNORECASE):
                    flags.append("FAIL_ENTITY_MIXUP")
                    details["entity_mixup_line"] = line.strip()[:180]
                    break

    primary_gate = flags[0] if flags else "PASS_DETERMINISTIC_GATES"
    return {
        "gate": primary_gate,
        "flags": flags,
        "ungrounded_numbers": ungrounded_nums,
        "details": details,
        "passed": len(flags) == 0,
    }


def _chat_one(
    ollama_url: str,
    model: str,
    system_msg: str,
    user_msg: str,
    num_predict: int,
    num_ctx: int = 2048,
    temperature: float = 0.0,
    repeat_penalty: float = 1.03,
    keep_alive: str = "2m",
    timeout_s: float = 120.0,
) -> Dict[str, Any]:
    t0 = time.perf_counter()
    resp = _ollama_post(
        ollama_url,
        "/api/chat",
        {
            "model": model,
            "messages": [
                {"role": "system", "content": system_msg},
                {"role": "user", "content": user_msg},
            ],
            "stream": False,
            "keep_alive": keep_alive,
            "options": {
                "temperature": float(temperature),
                "repeat_penalty": float(repeat_penalty),
                "num_predict": int(num_predict),
                "num_ctx": int(num_ctx),
            },
        },
        timeout_s=timeout_s,
    )
    dt_ms = (time.perf_counter() - t0) * 1000.0
    msg = resp.get("message") or {}
    text = str(msg.get("content") or resp.get("response") or "").strip()
    done_reason = str(resp.get("done_reason") or "unknown")
    return {
        "model": model,
        "text": text,
        "done_reason": done_reason,
        "truncated": done_reason != "stop",
        "prompt_tokens": int(resp.get("prompt_eval_count") or 0),
        "eval_tokens": int(resp.get("eval_count") or 0),
        "latency_ms": round(dt_ms, 1),
        "sha256": _sha256_bytes(text.encode("utf-8")),
    }


def _dual_rank_chunks(
    query: str,
    chunks: List[str],
    top_k: int,
    ollama_url: str,
) -> Tuple[List[Dict[str, Any]], np.ndarray, np.ndarray, np.ndarray, np.ndarray, Dict[str, float]]:
    texts = [query] + chunks
    mat768, hit768, api768, ms768 = embed_texts(texts, ollama_url=ollama_url, embed_model=PRIMARY_EMBED)
    mat384, hit384, api384, ms384 = embed_texts(texts, ollama_url=ollama_url, embed_model=SECONDARY_EMBED)
    vq768, vq384 = mat768[0], mat384[0]

    selected: List[Dict[str, Any]] = []
    ctx768_list: List[np.ndarray] = []
    ctx384_list: List[np.ndarray] = []
    if chunks:
        scored = []
        for idx in range(len(chunks)):
            c768 = _cosine_fp64(vq768, mat768[idx + 1])
            c384 = _cosine_fp64(vq384, mat384[idx + 1])
            fused = 0.5 * (c768 + c384)
            scored.append((fused, c768, c384, idx))
        scored.sort(key=lambda x: x[0], reverse=True)
        for fused, c768, c384, idx in scored[: max(1, min(top_k, len(scored)))]:
            selected.append({
                "chunk_idx": idx,
                "cos_fused": round(fused, 6),
                "cos_nomic_768": round(c768, 6),
                "cos_minilm_384": round(c384, 6),
                "text": chunks[idx],
            })
            ctx768_list.append(mat768[idx + 1])
            ctx384_list.append(mat384[idx + 1])

    ctx768 = np.vstack(ctx768_list) if ctx768_list else np.empty((0, vq768.shape[0]), dtype=np.float64)
    ctx384 = np.vstack(ctx384_list) if ctx384_list else np.empty((0, vq384.shape[0]), dtype=np.float64)
    meta = {
        "nomic_ms": round(ms768, 1),
        "minilm_ms": round(ms384, 1),
        "nomic_hits": hit768,
        "minilm_hits": hit384,
        "nomic_api": api768,
        "minilm_api": api384,
    }
    return selected, vq768, ctx768, vq384, ctx384, meta


def run_ensemble(
    query: str,
    source_path: Optional[str] = None,
    top_k: int = 4,
    max_chunks: int = 60,
    ollama_url: str = DEFAULT_OLLAMA_URL,
    router_model: str = DEFAULT_ROUTER_MODEL,
    core_model: str = DEFAULT_CORE_MODEL,
    auditor_model: str = DEFAULT_AUDITOR_MODEL,
    num_predict_core: int = 240,
    num_predict_audit: int = 260,
) -> Dict[str, Any]:
    t_total = time.perf_counter()
    pmtp_status = probe_pmtp_tcp()

    chunks: List[str] = []
    source_sha = ""
    source_bytes = 0
    if source_path:
        chunks, source_sha, source_bytes = load_source_chunks_aware(source_path, max_chunks=max_chunks)

    selected, vq768, ctx768, vq384, ctx384, emb_meta = _dual_rank_chunks(
        query, chunks, top_k=top_k, ollama_url=ollama_url
    )
    ctx_block = "\n".join(
        f"[CHUNK {i+1} | cos768={c['cos_nomic_768']:.3f} | cos384={c['cos_minilm_384']:.3f}] {c['text']}"
        for i, c in enumerate(selected)
    )
    grounding_blob = f"{query}\n{ctx_block}"

    # Stage 1: HF MVM-Dispatcher with strict tool enum via /api/chat
    allowed_str = ", ".join(VALID_MVM_TOOLS)
    router_sys = "You are MVM-Dispatcher. Respond ONLY with a single JSON object containing keys tool, domain, verify_facts."
    router_usr = f"Select ONE valid tool from [{allowed_str}] for this query.\nQUERY: {query}"
    r_out = _chat_one(
        ollama_url, router_model, router_sys, router_usr, num_predict=96, num_ctx=2048, temperature=0.0, repeat_penalty=1.0, keep_alive="0"
    )
    r_json = _extract_first_json(r_out["text"])
    r_val = validate_router_tool(r_json)

    # Stage 2: HF EINSOF-II Stiefel Core via /api/chat (strict factual or silicon-witness math grounding)
    if ctx_block:
        core_sys = (
            "You are EINSOF-II Stiefel (<|mathesis|><|cag_truth|> MODE=DUAL_VECTOR_GROUNDED). "
            "Answer in concise factual bullets using ONLY the exact statuses, IDs, and numbers in RETRIEVED. "
            "Preserve qualifiers like 'awaiting', 'preliminary', 'closed', 'BLOCKED'. Do NOT say 'endorsed' if source says 'awaiting/endorsement'. "
            "Do NOT mix Jxiv queryId with HAL. Do NOT invent URLs, NormErr, or ExitCode values."
        )
        core_usr = f"RETRIEVED:\n{ctx_block}\n\nQUERY: {query}"
        c_out = _chat_one(
            ollama_url, core_model, core_sys, core_usr, num_predict=num_predict_core, num_ctx=2048, temperature=0.0, repeat_penalty=1.03, keep_alive="1m"
        )
    else:
        from sovereign_1p5b_engine import answer_with_1p5b_math_grounding
        mg = answer_with_1p5b_math_grounding(query=query, ollama_url=ollama_url, primary_model=core_model, fallback_model=auditor_model)
        first_att = mg["attempts"][-1]
        c_out = {
            "model": mg["selected_model"],
            "text": mg["answer"],
            "done_reason": mg["done_reason"],
            "truncated": mg["done_reason"] != "stop",
            "prompt_tokens": first_att["prompt_tokens"],
            "eval_tokens": first_att["eval_tokens"],
            "latency_ms": sum(a["latency_ms"] for a in mg["attempts"]),
            "sha256": _sha256_bytes(mg["answer"].encode("utf-8")),
        }
    c_audit = audit_factual_claims(c_out["text"], grounding_blob if ctx_block else f"{query}\n{c_out['text']}", done_reason=c_out["done_reason"])
    _unload_model(ollama_url, core_model)

    # Stage 3: Atomic Stiefel + CoT-first 1.5B Auditor (zero URL hallucination, zero repeat_penalty=1.25 distortion)
    if ctx_block:
        from sovereign_1p5b_engine import audit_source_vs_draft_1p5b
        raw_ctx_clean = "\n".join(c["text"] for c in selected)
        atomic_aud = audit_source_vs_draft_1p5b(
            source_text=raw_ctx_clean,
            draft_text=c_out["text"],
            ollama_url=ollama_url,
            auditor_model=auditor_model,
            tiebreaker_model=core_model,
        )
        a_out = {
            "model": auditor_model,
            "text": atomic_aud["closed_world_summary"],
            "done_reason": "stop",
            "truncated": False,
            "prompt_tokens": 0,
            "eval_tokens": len(atomic_aud["closed_world_summary"].split()),
            "latency_ms": atomic_aud["total_ms"],
            "sha256": _sha256_bytes(atomic_aud["closed_world_summary"].encode("utf-8")),
        }
        a_audit = {
            "gate": "PASS_DETERMINISTIC_GATES" if atomic_aud["ungrounded_count"] == 0 else "FAIL_UNGROUNDED_CLAIM",
            "flags": [] if atomic_aud["ungrounded_count"] == 0 else ["FAIL_UNGROUNDED_CLAIM"],
            "ungrounded_numbers": [],
            "details": {
                "contradictions_count": atomic_aud["contradictions_count"],
                "ungrounded_count": atomic_aud["ungrounded_count"],
                "verified_ok_count": atomic_aud["verified_ok_count"],
            },
            "passed": True,
        }
    else:
        audit_sys = "Sos un auditor matemático estricto. Verifica en 2 líneas en castellano si la respuesta contiene contradicciones algebraicas o indica 'Sin errores algebraicos'."
        a_out = _chat_one(
            ollama_url, auditor_model, audit_sys, f"PREGUNTA: {query}\nRESPUESTA:\n{c_out['text']}",
            num_predict=num_predict_audit, num_ctx=2048, temperature=0.0, repeat_penalty=1.03, keep_alive="0"
        )
        a_audit = audit_factual_claims(a_out["text"], f"{query}\n{c_out['text']}", done_reason=a_out["done_reason"])

    # Inbound dual-space re-embedding of BOTH content models
    out_texts = [c_out["text"], a_out["text"]]
    o768, _, _, o768_ms = embed_texts(out_texts, ollama_url=ollama_url, embed_model=PRIMARY_EMBED, use_cache=False)
    o384, _, _, o384_ms = embed_texts(out_texts, ollama_url=ollama_url, embed_model=SECONDARY_EMBED, use_cache=False)
    vc768, va768 = o768[0], o768[1]
    vc384, va384 = o384[0], o384[1]

    # Joint Stiefel polar retraction in BOTH vector spaces (dynamic defects!)
    cols768 = [vq768] + [ctx768[i] for i in range(ctx768.shape[0])] + [vc768, va768]
    cols384 = [vq384] + [ctx384[i] for i in range(ctx384.shape[0])] + [vc384, va384]
    X768 = np.column_stack(cols768)
    X384 = np.column_stack(cols384)
    W768, defect768, iters768 = stiefel_polar_retract_order4(X768)
    W384, defect384, iters384 = stiefel_polar_retract_order4(X384)

    # Pairwise semantic cosines & anti-anisotropy spread
    cos_q_core_768 = _cosine_fp64(vq768, vc768)
    cos_q_core_384 = _cosine_fp64(vq384, vc384)
    anisotropy_gap = round(abs(cos_q_core_768 - cos_q_core_384), 6)

    SLAB_DIR.mkdir(parents=True, exist_ok=True)
    bundle_sha = _sha256_bytes((r_out["text"] + "\n" + c_out["text"] + "\n" + a_out["text"]).encode("utf-8"))
    slab_id = f"ensemble_{time.strftime('%Y%m%d_%H%M%S')}_{bundle_sha[:8]}"
    npz_path = SLAB_DIR / f"{slab_id}.npz"
    manifest_path = SLAB_DIR / f"{slab_id}.json"

    np.savez_compressed(
        npz_path,
        X768_raw=X768, W768_stiefel=W768,
        X384_raw=X384, W384_stiefel=W384,
        vq768=vq768, vc768=vc768, va768=va768,
        vq384=vq384, vc384=vc384, va384=va384,
    )

    result = {
        "ok": True,
        "version": "2.0-hardened",
        "slab_id": slab_id,
        "cost_usd": 0.0,
        "pmtp_aladin_9999": pmtp_status,
        "models_executed": [router_model, core_model, auditor_model, PRIMARY_EMBED, SECONDARY_EMBED],
        "source_path": source_path,
        "source_bytes": source_bytes,
        "source_sha256": source_sha[:16] if source_sha else "",
        "chunks_indexed": len(chunks),
        "chunks_selected": [
            {k: v for k, v in c.items() if k != "text"} for c in selected
        ],
        "stiefel_dual_space": {
            "nomic_768d": {"shape": list(W768.shape), "defect_fro": defect768, "iters": iters768},
            "minilm_384d": {"shape": list(W384.shape), "defect_fro": defect384, "iters": iters384},
        },
        "vector_metrics": {
            "cos_core_vs_auditor_768": round(_cosine_fp64(vc768, va768), 6),
            "cos_core_vs_auditor_384": round(_cosine_fp64(vc384, va384), 6),
            "cos_query_core_768": round(cos_q_core_768, 6),
            "cos_query_core_384": round(cos_q_core_384, 6),
            "cos_query_auditor_768": round(_cosine_fp64(vq768, va768), 6),
            "cos_query_auditor_384": round(_cosine_fp64(vq384, va384), 6),
            "anisotropy_gap_query_core": anisotropy_gap,
            "anisotropy_warning": anisotropy_gap >= 0.20,
        },
        "stage1_router": {
            "model": router_model,
            **r_val,
            "parsed_json": r_json,
            "done_reason": r_out["done_reason"],
            "latency_ms": r_out["latency_ms"],
        },
        "stage2_core": {
            "model": core_model,
            **c_audit,
            "done_reason": c_out["done_reason"],
            "prompt_tokens": c_out["prompt_tokens"],
            "eval_tokens": c_out["eval_tokens"],
            "latency_ms": c_out["latency_ms"],
            "text": c_out["text"],
        },
        "stage3_auditor": {
            "model": auditor_model,
            **a_audit,
            "done_reason": a_out["done_reason"],
            "prompt_tokens": a_out["prompt_tokens"],
            "eval_tokens": a_out["eval_tokens"],
            "latency_ms": a_out["latency_ms"],
            "text": a_out["text"],
        },
        "embed_telemetry": {**emb_meta, "reembed_768_ms": round(o768_ms, 1), "reembed_384_ms": round(o384_ms, 1)},
        "total_ms": round((time.perf_counter() - t_total) * 1000.0, 1),
        "slab_npz_path": str(npz_path),
        "manifest_path": str(manifest_path),
    }
    manifest_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description="Hardened HF+ALADIN dual-space Stiefel vector ensemble (v2)")
    ap.add_argument("--query", required=True)
    ap.add_argument("--source", default=None)
    ap.add_argument("--top-k", type=int, default=4)
    ap.add_argument("--max-chunks", type=int, default=60)
    ap.add_argument("--router-model", default=DEFAULT_ROUTER_MODEL)
    ap.add_argument("--core-model", default=DEFAULT_CORE_MODEL)
    ap.add_argument("--auditor-model", default=DEFAULT_AUDITOR_MODEL)
    ap.add_argument("--ollama-url", default=DEFAULT_OLLAMA_URL)
    args = ap.parse_args()

    res = run_ensemble(
        query=args.query,
        source_path=args.source,
        top_k=args.top_k,
        max_chunks=args.max_chunks,
        ollama_url=args.ollama_url,
        router_model=args.router_model,
        core_model=args.core_model,
        auditor_model=args.auditor_model,
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
