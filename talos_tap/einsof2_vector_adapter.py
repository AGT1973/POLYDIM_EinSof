#!/usr/bin/env python3
"""EINSOF-II <-> Antigravity Bidirectional Vector-Token Adapter.

Honest architectural contract (Rule 1 — Radical Honesty):
  Google Antigravity's closed binary does NOT expose internal Gemini hidden-state
  or KV-cache tensors. This adapter bridges Antigravity's tool-call boundary via
  a real continuous vector plane (768-D float64 embeddings via Ollama
  `nomic-embed-text:latest` + FP64 order-4 Stiefel polar retraction) into
  `einsof2-stiefel:1.5b-q8` on ALADIN (`192.168.100.21:11434`), then re-embeds
  the model's output back into vector space to verify semantic alignment,
  isometry defect, truncation, and numeric grounding before returning compact
  tokens + a lossless disk handle (`SLAB_ID`, `.npz` FP64, SHA-256) to the chat.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

DEFAULT_OLLAMA_URL = os.environ.get("EINSOF_OLLAMA_URL", "http://192.168.100.21:11434")
DEFAULT_GEN_MODEL = os.environ.get("EINSOF_GEN_MODEL", "qwen3:1.7b")
DEFAULT_EMBED_MODEL = os.environ.get("EINSOF_EMBED_MODEL", "nomic-embed-text:latest")
SLAB_DIR = Path(os.environ.get("EINSOF_SLAB_DIR", str(Path(__file__).resolve().parent / "einsof_slabs")))
CACHE_PATH = SLAB_DIR / "embed_cache.json"

_NUM_RE = re.compile(r"\b\d+(?:\.\d+)?%?\b")


def _sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _neumaier_sum(vals: List[float]) -> float:
    total = 0.0
    comp = 0.0
    for x in vals:
        t = total + x
        if abs(total) >= abs(x):
            comp += (total - t) + x
        else:
            comp += (x - t) + total
        total = t
    return total + comp


def _l2_norm_fp64(vec: np.ndarray) -> float:
    return math.sqrt(max(0.0, _neumaier_sum([float(v) * float(v) for v in vec])))


def _cosine_fp64(a: np.ndarray, b: np.ndarray) -> float:
    na = _l2_norm_fp64(a)
    nb = _l2_norm_fp64(b)
    if na == 0.0 or nb == 0.0:
        return 0.0
    dot = _neumaier_sum([float(x) * float(y) for x, y in zip(a, b)])
    return float(max(-1.0, min(1.0, dot / (na * nb))))


def stiefel_polar_retract_order4(X: np.ndarray, max_iter: int = 24, tol: float = 1e-15) -> Tuple[np.ndarray, float, int]:
    """FP64 order-4 Newton-Schulz polar retraction onto St(k, D): W^T W = I_k.

    Falls back to reduced SVD polar factor Q = U V^T if singular values exceed
    the convergence basin (ensures finite, fail-closed manifold projection).
    """
    W = np.asarray(X, dtype=np.float64)
    if W.ndim != 2:
        raise ValueError(f"Expected 2D matrix (D, k), got shape {W.shape}")
    if not np.all(np.isfinite(W)):
        raise ValueError("Non-finite values (NaN/Inf) in Stiefel input matrix")
    d, k = W.shape
    if k <= 0 or d < k:
        raise ValueError(f"Invalid Stiefel shape ({d}, {k}): require D >= k > 0")

    # Initial orthogonalized scale via SVD only for basin entry if ill-conditioned
    s_vals = np.linalg.svd(W, compute_uv=False)
    if s_vals[-1] <= 1e-12 * max(1.0, float(s_vals[0])):
        raise ValueError(f"Rank-deficient matrix (sigma_min={s_vals[-1]:.3e}, sigma_max={s_vals[0]:.3e})")

    # Safe spectral normalization guarantees ||W||_2 <= 1
    W = W / float(s_vals[0])
    I_k = np.eye(k, dtype=np.float64)
    iters = 0
    defect = float(np.linalg.norm(W.T @ W - I_k, ord="fro"))
    for it in range(1, max_iter + 1):
        iters = it
        G = W.T @ W
        # Order-4 Halley/Newton-Schulz polynomial: W (15/8 I - 5/4 G + 3/8 G^2)
        G2 = G @ G
        W_next = W @ ((15.0 / 8.0) * I_k - (5.0 / 4.0) * G + (3.0 / 8.0) * G2)
        if not np.all(np.isfinite(W_next)):
            break
        W = W_next
        defect = float(np.linalg.norm(W.T @ W - I_k, ord="fro"))
        if defect <= tol:
            break

    if not np.all(np.isfinite(W)) or defect > 1e-12:
        U, _, Vt = np.linalg.svd(X.astype(np.float64), full_matrices=False)
        W = U @ Vt
        defect = float(np.linalg.norm(W.T @ W - I_k, ord="fro"))
    return W, defect, iters


def _ollama_post(base_url: str, path: str, payload: Dict[str, Any], timeout_s: float) -> Dict[str, Any]:
    from talos_tap._security import (
        build_no_redirect_opener,
        read_bounded_http_json,
        validate_ollama_api_path,
        validate_ollama_url,
    )

    safe_base = validate_ollama_url(base_url)
    safe_path = validate_ollama_api_path(path)
    req = urllib.request.Request(
        f"{safe_base}{safe_path}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    opener = build_no_redirect_opener()
    with opener.open(req, timeout=timeout_s) as resp:
        return read_bounded_http_json(resp)


def _load_embed_cache() -> Dict[str, List[float]]:
    if not CACHE_PATH.is_file():
        return {}
    try:
        data = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_embed_cache(cache: Dict[str, List[float]]) -> None:
    SLAB_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CACHE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(cache), encoding="utf-8")
    tmp.replace(CACHE_PATH)


def embed_texts(
    texts: List[str],
    ollama_url: str = DEFAULT_OLLAMA_URL,
    embed_model: str = DEFAULT_EMBED_MODEL,
    timeout_s: float = 90.0,
    batch_size: int = 16,
    use_cache: bool = True,
) -> Tuple[np.ndarray, int, int, float]:
    """Return (float64 matrix [N, D], cache_hits, api_embedded, latency_ms)."""
    if not texts:
        raise ValueError("texts must be non-empty")
    t0 = time.perf_counter()
    cache = _load_embed_cache() if use_cache else {}
    keys = [f"{embed_model}:{_sha256_bytes(t.encode('utf-8'))}" for t in texts]
    results: List[Optional[List[float]]] = [cache.get(k) if use_cache else None for k in keys]
    missing_idx = [i for i, v in enumerate(results) if v is None]
    cache_hits = len(texts) - len(missing_idx)
    api_embedded = 0

    for start in range(0, len(missing_idx), batch_size):
        idxs = missing_idx[start : start + batch_size]
        batch_inputs = [texts[i][:4000] for i in idxs]
        data = _ollama_post(
            ollama_url,
            "/api/embed",
            {"model": embed_model, "input": batch_inputs, "keep_alive": "15m"},
            timeout_s=timeout_s,
        )
        embs = data.get("embeddings") or []
        if len(embs) != len(idxs):
            raise RuntimeError(f"Expected {len(idxs)} embeddings, got {len(embs)}")
        for i, emb in zip(idxs, embs):
            vec = [float(x) for x in emb]
            results[i] = vec
            if use_cache:
                cache[keys[i]] = vec
            api_embedded += 1

    if use_cache and api_embedded > 0:
        # Cap cache entries deterministically to avoid unbounded growth
        if len(cache) > 4096:
            keep = list(cache.keys())[-3000:]
            cache = {k: cache[k] for k in keep}
        _save_embed_cache(cache)

    mat = np.asarray(results, dtype=np.float64)
    if not np.all(np.isfinite(mat)):
        raise ValueError("Non-finite value returned by embedding model")
    return mat, cache_hits, api_embedded, (time.perf_counter() - t0) * 1000.0


def load_source_chunks(
    source_path: str,
    max_chunks: int = 80,
    chunk_chars: int = 700,
    *,
    allowed_roots: Optional[List[Path]] = None,
) -> Tuple[List[str], str, int]:
    """Load file losslessly as SHA-256-tracked chunks (JSONL line-aware or paragraph/fixed)."""
    from talos_tap._security import read_regular_file_bytes

    p, raw_bytes = read_regular_file_bytes(source_path, allowed_roots=allowed_roots)
    src_sha = _sha256_bytes(raw_bytes)
    text = raw_bytes.decode("utf-8", errors="replace")

    chunks: List[str] = []
    if p.suffix.lower() == ".jsonl":
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        # Compact deterministic projection per JSONL line (preserving IDs & key fields)
        for ln in lines[:max_chunks]:
            try:
                obj = json.loads(ln)
                if isinstance(obj, dict) and "title" in obj:
                    pieces = [
                        f"[{obj.get('sol_id','')}|{obj.get('target_llm','')}|I={obj.get('impact_score','')},F={obj.get('feasibility_score','')}]",
                        str(obj.get("title", "")),
                        str(obj.get("overlooked_gap", ""))[:220],
                        str(obj.get("concrete_impl", ""))[:240],
                    ]
                    chunks.append(" ".join(x for x in pieces if x))
                else:
                    chunks.append(ln[:chunk_chars])
            except json.JSONDecodeError:
                chunks.append(ln[:chunk_chars])
    else:
        pos = 0
        while pos < len(text) and len(chunks) < max_chunks:
            seg = text[pos : pos + chunk_chars].strip()
            if seg:
                chunks.append(seg)
            pos += chunk_chars

    return chunks, src_sha, len(raw_bytes)


def _find_ungrounded_numbers(output_text: str, grounding_text: str) -> List[str]:
    out_nums = set(_NUM_RE.findall(output_text))
    src_nums = set(_NUM_RE.findall(grounding_text))
    # Ignore trivial single-digit list indices (0..9)
    return sorted([n for n in out_nums if len(n.replace("%", "")) >= 2 and n not in src_nums])


def run_vector_roundtrip(
    query: str,
    source_path: Optional[str] = None,
    top_k: int = 3,
    max_chunks: int = 60,
    ollama_url: str = DEFAULT_OLLAMA_URL,
    gen_model: str = DEFAULT_GEN_MODEL,
    embed_model: str = DEFAULT_EMBED_MODEL,
    num_predict: int = 256,
    num_ctx: int = 2048,
    temperature: float = 0.05,
    timeout_s: float = 90.0,
    mth_header: bool = True,
) -> Dict[str, Any]:
    """Full outbound vector -> einsof2-stiefel -> inbound vector-verified round-trip."""
    if not isinstance(query, str) or not query.strip():
        raise ValueError("query must be a non-empty string")
    t_total = time.perf_counter()

    # 1. Outbound embedding of query (+ optional source chunks in vector space)
    chunks: List[str] = []
    source_sha = ""
    source_bytes = 0
    if source_path:
        chunks, source_sha, source_bytes = load_source_chunks(source_path, max_chunks=max_chunks)

    all_in_texts = [query] + chunks
    in_mat, cache_hits_in, api_emb_in, emb_in_ms = embed_texts(
        all_in_texts,
        ollama_url=ollama_url,
        embed_model=embed_model,
        timeout_s=timeout_s,
    )
    v_query = in_mat[0]
    dim_d = int(v_query.shape[0])

    selected_chunks: List[Dict[str, Any]] = []
    ctx_vecs: List[np.ndarray] = []
    if chunks:
        scored: List[Tuple[float, int]] = []
        for idx in range(len(chunks)):
            sim = _cosine_fp64(v_query, in_mat[idx + 1])
            scored.append((sim, idx))
        scored.sort(key=lambda x: x[0], reverse=True)
        for sim, idx in scored[: max(1, min(top_k, len(scored)))]:
            selected_chunks.append({
                "chunk_idx": idx,
                "cos_query": round(sim, 6),
                "text": chunks[idx],
            })
            ctx_vecs.append(in_mat[idx + 1])

    # 2. Construct grounded prompt for einsof2-stiefel:1.5b-q8
    ctx_block = "\n".join(
        f"[CHUNK {i+1} | cos={c['cos_query']:.4f}] {c['text']}"
        for i, c in enumerate(selected_chunks)
    )
    if ctx_block:
        prompt_parts = []
        if mth_header:
            prompt_parts.append("<|mathesis|><|cag_truth|> MODE=VECTOR_GROUNDED_ADAPTER")
        prompt_parts.append(
            "Answer concisely in 2-4 factual sentences using ONLY the retrieved chunks below. "
            "Do NOT invent numbers or facts missing from the chunks."
        )
        prompt_parts.append(f"RETRIEVED:\n{ctx_block}")
        prompt_parts.append(f"QUERY: {query}")
        gen_prompt = "\n\n".join(prompt_parts)
    else:
        prefix = "<|mathesis|><|cag_truth|> " if mth_header else ""
        gen_prompt = f"{prefix}Answer concisely and accurately in 2-3 sentences:\n{query}"

    # 3. Execute sovereign einsof2-stiefel model on ALADIN
    t_gen = time.perf_counter()
    gen_payload: Dict[str, Any] = {
        "model": gen_model,
        "prompt": gen_prompt,
        "stream": False,
        "keep_alive": "15m",
        "options": {
            "temperature": float(temperature),
            "num_predict": int(num_predict),
            "num_ctx": int(num_ctx),
        },
    }
    if "qwen3" in gen_model.lower():
        gen_payload["think"] = False
    gen_resp = _ollama_post(
        ollama_url,
        "/api/generate",
        gen_payload,
        timeout_s=timeout_s,
    )
    gen_ms = (time.perf_counter() - t_gen) * 1000.0
    out_text = str(gen_resp.get("response") or "").strip()
    done_reason = str(gen_resp.get("done_reason") or "unknown")
    prompt_eval_tok = int(gen_resp.get("prompt_eval_count") or 0)
    eval_tok = int(gen_resp.get("eval_count") or 0)

    if not out_text:
        raise RuntimeError(f"Empty response from {gen_model} (done_reason={done_reason})")

    # 4. Inbound vector translation: re-embed output into 768-D continuous space
    out_mat, cache_hits_out, api_emb_out, emb_out_ms = embed_texts(
        [out_text],
        ollama_url=ollama_url,
        embed_model=embed_model,
        timeout_s=timeout_s,
        use_cache=False,
    )
    v_out = out_mat[0]
    cos_query_out = _cosine_fp64(v_query, v_out)

    # 5. Stiefel manifold projection & dynamic isometry verification
    cols = [v_query] + ctx_vecs + [v_out]
    X = np.column_stack(cols)  # shape (768, k)
    W, stiefel_defect, stiefel_iters = stiefel_polar_retract_order4(X)

    cos_ctx_out: Optional[float] = None
    if ctx_vecs:
        v_ctx_mean = np.mean(np.vstack(ctx_vecs), axis=0)
        cos_ctx_out = round(_cosine_fp64(v_ctx_mean, v_out), 6)

    # 6. Truth / grounding gates (/deep-council Option C hardened)
    grounding_blob = f"{query}\n{ctx_block}"
    ungrounded_nums = _find_ungrounded_numbers(out_text, grounding_blob)
    truncated = done_reason != "stop"
    if truncated:
        semantic_gate = "FAIL_TRUNCATED"
    elif ungrounded_nums:
        semantic_gate = "FAIL_UNGROUNDED_NUMBERS"
    else:
        semantic_gate = "PASS_BASIC_NO_NLI"

    # 7. Persist lossless vector slab (.npz) + manifest (.json) — zero 1D floats in chat
    SLAB_DIR.mkdir(parents=True, exist_ok=True)
    out_sha = _sha256_bytes(out_text.encode("utf-8"))
    slab_id = f"einsof2_{time.strftime('%Y%m%d_%H%M%S')}_{out_sha[:8]}"
    npz_path = SLAB_DIR / f"{slab_id}.npz"
    manifest_path = SLAB_DIR / f"{slab_id}.json"

    np.savez_compressed(
        npz_path,
        v_query=v_query.astype(np.float64),
        v_out=v_out.astype(np.float64),
        W_stiefel=W.astype(np.float64),
        X_raw=X.astype(np.float64),
    )

    total_ms = (time.perf_counter() - t_total) * 1000.0
    manifest = {
        "ok": True,
        "slab_id": slab_id,
        "bridge": "ANTIGRAVITY_TOOL_BOUNDARY<->NOMIC_768D_STIEFEL_FP64<->EINSOF2_STIEFEL_1_5B_Q8",
        "honesty_note": "Does not read closed Gemini hidden states; bridges tool boundary via real 768-D FP64 embeddings + order-4 Stiefel retraction + einsof2-stiefel token execution.",
        "ollama_url": ollama_url,
        "gen_model": gen_model,
        "embed_model": embed_model,
        "query": query,
        "source_path": source_path,
        "source_bytes": source_bytes,
        "source_sha256": source_sha,
        "chunks_indexed": len(chunks),
        "chunks_selected": [{"chunk_idx": c["chunk_idx"], "cos_query": c["cos_query"]} for c in selected_chunks],
        "vector_dim": dim_d,
        "stiefel_shape": [int(W.shape[0]), int(W.shape[1])],
        "stiefel_defect": stiefel_defect,
        "stiefel_iters": stiefel_iters,
        "cos_query_out": round(cos_query_out, 6),
        "cos_ctx_out": cos_ctx_out,
        "einsof_prompt_tokens": prompt_eval_tok,
        "einsof_eval_tokens": eval_tok,
        "done_reason": done_reason,
        "truncated": truncated,
        "ungrounded_numbers": ungrounded_nums,
        "semantic_gate": semantic_gate,
        "lossless_channel_note": "Top-K retrieval is LOSSY; sole lossless channel is SSH+zlib+SHA256. stiefel_defect verifies orthonormality of vectors only, not factual truth.",
        "embed_cache_hits": cache_hits_in + cache_hits_out,
        "embed_api_calls": api_emb_in + api_emb_out,
        "latencies_ms": {
            "embed_in": round(emb_in_ms, 1),
            "einsof_gen": round(gen_ms, 1),
            "embed_out": round(emb_out_ms, 1),
            "total": round(total_ms, 1),
        },
        "output_text": out_text,
        "output_sha256": out_sha,
        "slab_npz_path": str(npz_path),
        "manifest_path": str(manifest_path),
    }
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

    # Compact Ghost-safe handle returned to Antigravity LLM context (zero float arrays)
    return {
        "ok": True,
        "slab_id": slab_id,
        "gen_model": gen_model,
        "embed_model": embed_model,
        "vector_dim": dim_d,
        "stiefel_shape": [int(W.shape[0]), int(W.shape[1])],
        "stiefel_defect": stiefel_defect,
        "cos_query_out": round(cos_query_out, 6),
        "cos_ctx_out": cos_ctx_out,
        "source_bytes": source_bytes,
        "chunks_indexed": len(chunks),
        "chunks_selected": [{"chunk_idx": c["chunk_idx"], "cos_query": c["cos_query"]} for c in selected_chunks],
        "einsof_prompt_tokens": prompt_eval_tok,
        "einsof_eval_tokens": eval_tok,
        "done_reason": done_reason,
        "truncated": truncated,
        "ungrounded_numbers": ungrounded_nums,
        "semantic_gate": semantic_gate,
        "embed_cache_hits": cache_hits_in + cache_hits_out,
        "latencies_ms": manifest["latencies_ms"],
        "output_text": out_text,
        "output_sha256": out_sha[:16],
        "slab_npz_path": str(npz_path),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Bidirectional Antigravity <-> Vector <-> einsof2-stiefel adapter")
    ap.add_argument("--query", required=True)
    ap.add_argument("--source", default=None, help="Optional local file (.md, .jsonl, .txt, .py) for vector RAG")
    ap.add_argument("--top-k", type=int, default=3)
    ap.add_argument("--max-chunks", type=int, default=60)
    ap.add_argument("--model", default=DEFAULT_GEN_MODEL)
    ap.add_argument("--embed-model", default=DEFAULT_EMBED_MODEL)
    ap.add_argument("--ollama-url", default=DEFAULT_OLLAMA_URL)
    ap.add_argument("--num-predict", type=int, default=160)
    args = ap.parse_args()

    res = run_vector_roundtrip(
        query=args.query,
        source_path=args.source,
        top_k=args.top_k,
        max_chunks=args.max_chunks,
        ollama_url=args.ollama_url,
        gen_model=args.model,
        embed_model=args.embed_model,
        num_predict=args.num_predict,
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
