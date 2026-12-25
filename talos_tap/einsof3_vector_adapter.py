#!/usr/bin/env python3
"""EINSOF-3 Hardened Vector Adapter (wraps einsof2_vector_adapter without breaking it).

Adds the 2026-12-23 Deep Council (24/27 = 88.9%) fail-closed gates:
  1. Explicit lossless channel declaration: SSH+zlib+SHA256 (Top-K retrieval is LOSSY).
  2. Fails semantic_gate if done_reason != "stop" OR ungrounded_numbers != [].
  3. Checks exact numeric preservation against query/grounding required numbers.
  4. Honest lexical overlap entailment diagnostic (explicitly NOT neural DeBERTa NLI).
  5. Optional SSH+zlib+SHA256 lossless sideband packaging for full source fidelity.
"""

from __future__ import annotations

import base64
import hashlib
import re
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

import einsof2_vector_adapter as _base

NUM_RE = re.compile(r"(?<![A-Za-z0-9_])[-+]?\d+(?:[.,]\d+)?(?:e[-+]?\d+)?(?![A-Za-z0-9_])", re.IGNORECASE)
WORD_RE = re.compile(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ0-9_]{4,}")
LOSSLESS_CHANNEL = "SSH+zlib+SHA256"


def extract_numbers(text: str) -> Set[str]:
    return {m.group(0).replace(",", ".") for m in NUM_RE.finditer(text or "")}


def lexical_entailment_proxy(response_text: str, grounding_text: str) -> float:
    """Honest lexical grounding overlap (NOT a neural NLI cross-encoder)."""
    r_toks = {w.lower() for w in WORD_RE.findall(response_text or "")}
    if not r_toks:
        return 0.0
    g_toks = {w.lower() for w in WORD_RE.findall(grounding_text or "")}
    return round(len(r_toks & g_toks) / float(len(r_toks)), 4)


def verify_grounded_response(
    response_text: str,
    grounding_text: str,
    done_reason: str = "stop",
    required_numbers: Optional[List[str]] = None,
    min_lexical_overlap: float = 0.0,
) -> Dict[str, Any]:
    """Fail-closed post-return grounding check for both open- and closed-weight models."""
    ungrounded = _base._find_ungrounded_numbers(response_text, grounding_text)
    truncated = str(done_reason).lower() != "stop"
    missing_required: List[str] = []
    if required_numbers:
        resp_nums = extract_numbers(response_text)
        for rn in required_numbers:
            norm_rn = str(rn).replace(",", ".")
            if norm_rn not in resp_nums and str(rn) not in response_text:
                missing_required.append(str(rn))

    lex_score = lexical_entailment_proxy(response_text, grounding_text)
    reasons: List[str] = []
    if truncated:
        reasons.append(f"TRUNCATED(done_reason={done_reason})")
    if ungrounded:
        reasons.append(f"UNGROUNDED_NUMBERS({ungrounded[:8]})")
    if missing_required:
        reasons.append(f"MISSING_REQUIRED_NUMBERS({missing_required[:8]})")
    if min_lexical_overlap > 0.0 and lex_score < min_lexical_overlap:
        reasons.append(f"LOW_LEXICAL_OVERLAP({lex_score}<{min_lexical_overlap})")

    passed = len(reasons) == 0
    return {
        "passed": passed,
        "gate": "PASS_FAIL_CLOSED_GROUNDED" if passed else f"FAIL_{reasons[0].split('(')[0]}",
        "reasons": reasons,
        "truncated": truncated,
        "ungrounded_numbers": ungrounded,
        "missing_required_numbers": missing_required,
        "lexical_entailment_proxy": lex_score,
        "nli_disclaimer": "LEXICAL_OVERLAP_ONLY_NOT_NEURAL_NLI",
        "lossless_channel": LOSSLESS_CHANNEL,
    }


def encode_lossless_sideband(payload_bytes: bytes) -> Dict[str, Any]:
    """Exact lossless envelope via zlib level-9 + SHA-256."""
    sha = hashlib.sha256(payload_bytes).hexdigest()
    comp = zlib.compress(payload_bytes, level=9)
    return {
        "channel": LOSSLESS_CHANNEL,
        "raw_bytes": len(payload_bytes),
        "zlib_bytes": len(comp),
        "ratio": round(len(comp) / max(len(payload_bytes), 1), 4),
        "sha256": sha,
        "payload_b64": base64.b64encode(comp).decode("ascii"),
    }


def decode_lossless_sideband(envelope: Dict[str, Any]) -> bytes:
    """Verify SHA-256 and reconstruct bit-exact payload bytes."""
    raw = zlib.decompress(base64.b64decode(envelope["payload_b64"]))
    got = hashlib.sha256(raw).hexdigest()
    if got != envelope["sha256"]:
        raise ValueError(f"Lossless sideband SHA-256 mismatch: {got} != {envelope['sha256']}")
    return raw


def run_vector_roundtrip_v3(
    query: str,
    source_path: Optional[str] = None,
    top_k: int = 3,
    max_chunks: int = 60,
    ollama_url: str = "http://192.168.100.21:11434",
    gen_model: str = _base.DEFAULT_GEN_MODEL,
    embed_model: str = "nomic-embed-text:latest",
    num_predict: int = 256,
    num_ctx: int = 2048,
    temperature: float = 0.05,
    timeout_s: float = 90.0,
    required_numbers: Optional[List[str]] = None,
    attach_lossless_sideband: bool = False,
) -> Dict[str, Any]:
    """Hardened v3 wrapper over einsof2_vector_adapter.run_vector_roundtrip."""
    res = _base.run_vector_roundtrip(
        query=query,
        source_path=source_path,
        top_k=top_k,
        max_chunks=max_chunks,
        ollama_url=ollama_url,
        gen_model=gen_model,
        embed_model=embed_model,
        num_predict=num_predict,
        num_ctx=num_ctx,
        temperature=temperature,
        timeout_s=timeout_s,
        mth_header=True,
    )
    grounding = query
    sideband_meta: Optional[Dict[str, Any]] = None
    if source_path and Path(source_path).is_file():
        src_bytes = Path(source_path).read_bytes()
        grounding = query + "\n" + src_bytes.decode("utf-8", errors="replace")
        if attach_lossless_sideband:
            sb = encode_lossless_sideband(src_bytes)
            sideband_meta = {k: v for k, v in sb.items() if k != "payload_b64"}

    out_text = str(res.get("output_text") or res.get("reply_compact") or res.get("response_preview") or "")
    gate = verify_grounded_response(
        response_text=out_text,
        grounding_text=grounding,
        done_reason=str(res.get("done_reason") or "unknown"),
        required_numbers=required_numbers,
    )
    res["v3_grounding_gate"] = gate
    res["semantic_gate"] = gate["gate"]
    res["lossless_channel"] = LOSSLESS_CHANNEL
    res["retrieval_is_lossy"] = bool(source_path)
    if sideband_meta:
        res["lossless_sideband_meta"] = sideband_meta
    return res
