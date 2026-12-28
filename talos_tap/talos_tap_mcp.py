#!/usr/bin/env python3
"""TALOS-TAP stdio JSON-RPC 2.0 MCP Server.

Exposes 4 Ghost-safe tools over the single canonical TALOS-IR contract:
  - talos_in:             raw UTF-8 -> St(k,D) FP64 carrier + Gate-1 lossless sideband
  - talos_attach_adapter: bind stored SLAB_ID to native_kv / api_bridge / mcp_compact
  - talos_eval_mth:       execute real MathesisDuckVM (.mth) on silicon
  - talos_list_slabs:     inspect active slab registry (zero 1D tensor dumps)
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np

_PMTP_ROOT = Path(__file__).resolve().parent.parent
if str(_PMTP_ROOT) not in sys.path:
    sys.path.insert(0, str(_PMTP_ROOT))

_SUITE_ROOT = Path(__file__).resolve().parent.parent
if _SUITE_ROOT.exists() and str(_SUITE_ROOT) not in sys.path:
    sys.path.insert(0, str(_SUITE_ROOT))

from talos_tap import (
    KNOWN_MODEL_SPECS,
    McpCompactAdapter,
    NativeKVAdapter,
    PrefixCacheAPIAdapter,
    TalosIR,
    build_talos_ir,
    encode_ir_to_helena_png,
)
from talos_tap.gemini_interactions_cache_bridge import (
    DEFAULT_MODEL as DEFAULT_GEMINI_MODEL,
    GeminiInteractionsCacheSession,
    local_aladin_distill,
)
from talos_tap.einsof2_vector_adapter import (
    DEFAULT_EMBED_MODEL as DEFAULT_EINSOF2_EMBED_MODEL,
    DEFAULT_GEN_MODEL as DEFAULT_EINSOF2_GEN_MODEL,
    run_vector_roundtrip,
)

try:
    from einsof_mvm_lab.mathesis_duck_vm import DuckVmRuntimeError, DuckVmTypeError, MathesisDuckVM
    _HAS_DUCK_VM = True
except Exception as _duck_err:  # pragma: no cover
    DuckVmRuntimeError = Exception  # type: ignore[assignment,misc]
    DuckVmTypeError = Exception  # type: ignore[assignment,misc]
    MathesisDuckVM = None  # type: ignore[assignment,misc]
    _HAS_DUCK_VM = False
    _DUCK_IMPORT_ERR = str(_duck_err)

SERVER_INFO = {"name": "talos-tap-mcp", "version": "1.2.0"}
PROTOCOL_VERSION = "2024-11-05"
MAX_SLABS = 256
DEFAULT_OLLAMA_URL = os.environ.get("TALOS_OLLAMA_URL", "http://192.168.100.21:11434")
DEFAULT_PERSONA_MODEL = os.environ.get("TALOS_PERSONA_MODEL", "gandalf-persona-v7:1.5b-q8")
PERSONA_LORA_SHA256 = "56afbab77701c5ff1c2aa5b08e83965c71cf7f65e14561f5fcadcae7c40861f0"
PERSONA_SYSTEM_PROMPT = (
    "Sos Gandalf, orquestador soberano de POLYDIM-EinsofOS. "
    "Respondé en castellano directo, técnico y honesto, sin relleno ni inventar datos."
)

# Bounded in-memory slab store: slab_id -> (TalosIR, FP64 matrix)
_SLABS: Dict[str, Tuple[TalosIR, np.ndarray]] = {}
# Bounded in-memory raw UTF-8 text backing for lossless Gate-1 sideband recall
_SLAB_TEXTS: Dict[str, str] = {}
# Bounded in-memory stateful Gemini Interactions cache sessions: session_id -> session
_GEMINI_SESSIONS: Dict[Tuple[str, str, str], GeminiInteractionsCacheSession] = {}
_GEMINI_LEDGERS: Dict[Tuple[str, str, str], Any] = {}


def _deterministic_byte_carrier(raw_bytes: bytes, dim_d: int, rank_k: int) -> np.ndarray:
    """Deterministic finite FP64 seed matrix from UTF-8 bytes (SHA-256 CTR stream)."""
    digest = hashlib.sha256(raw_bytes).digest()
    seed = int.from_bytes(digest[:8], "big")
    rng = np.random.default_rng(seed)
    return rng.standard_normal((dim_d, rank_k)).astype(np.float64)


def tool_talos_in(args: Dict[str, Any]) -> Dict[str, Any]:
    text = args.get("raw_utf8")
    if not isinstance(text, str):
        raise ValueError("raw_utf8 must be a string")
    slab_id = str(args.get("slab_id", "")).strip()
    if not slab_id:
        raise ValueError("slab_id must be a non-empty string")
    dim_d = int(args.get("dim_d", 128))
    rank_k = int(args.get("rank_k", 16))
    if rank_k <= 0 or dim_d < rank_k or dim_d > 8192:
        raise ValueError(f"Invalid dimensions dim_d={dim_d}, rank_k={rank_k}")
    exact_literals = args.get("exact_literals")
    if exact_literals is not None and not isinstance(exact_literals, list):
        raise ValueError("exact_literals must be a list of strings")
    mth_source = args.get("mth_source")
    model_key = args.get("model_key")
    src_fp = None
    if model_key:
        if model_key not in KNOWN_MODEL_SPECS:
            raise ValueError(f"Unknown model_key={model_key!r}; valid={sorted(KNOWN_MODEL_SPECS)}")
        src_fp = KNOWN_MODEL_SPECS[model_key].fingerprint

    raw_bytes = text.encode("utf-8")
    seed_mat = _deterministic_byte_carrier(raw_bytes, dim_d, rank_k)
    ir, mat = build_talos_ir(
        raw_bytes,
        seed_mat,
        slab_id=slab_id,
        exact_literals=[str(x) for x in exact_literals] if exact_literals else None,
        mth_source=str(mth_source) if mth_source is not None else None,
        source_model_fingerprint=src_fp,
        retract=True,
    )
    if len(_SLABS) >= MAX_SLABS and slab_id not in _SLABS:
        oldest = next(iter(_SLABS))
        _SLABS.pop(oldest, None)
        _SLAB_TEXTS.pop(oldest, None)
    _SLABS[slab_id] = (ir, mat)
    _SLAB_TEXTS[slab_id] = text

    return {
        "ok": True,
        "schema": ir.schema,
        "ir_id": ir.ir_id,
        "slab_id": ir.slab_id,
        "manifold": ir.manifold,
        "shape": list(ir.shape),
        "stiefel_defect": ir.stiefel_defect,
        "sideband_sha256": ir.sideband.raw_sha256,
        "raw_len_bytes": ir.sideband.raw_len_bytes,
        "exact_literals_count": len(ir.sideband.exact_literals),
        "source_model_fingerprint": ir.source_model_fingerprint,
    }


def tool_talos_attach_adapter(args: Dict[str, Any]) -> Dict[str, Any]:
    slab_id = str(args.get("slab_id", "")).strip()
    if slab_id not in _SLABS:
        raise KeyError(f"Unknown slab_id={slab_id!r}; call talos_in first")
    ir, mat = _SLABS[slab_id]
    backend = str(args.get("backend", "")).strip()

    if backend == "native_kv":
        model_key = str(args.get("model_key", "qwen2.5-0.5b"))
        if model_key not in KNOWN_MODEL_SPECS:
            raise ValueError(f"Unknown model_key={model_key!r}; valid={sorted(KNOWN_MODEL_SPECS)}")
        inject_mode = str(args.get("inject_mode", "past_key_values"))
        adapter = NativeKVAdapter(
            KNOWN_MODEL_SPECS[model_key],
            inject_mode=inject_mode,  # type: ignore[arg-type]
            has_calibrated_bridge=bool(args.get("has_calibrated_bridge", False)),
        )
        env = adapter.attach(
            ir,
            latent_matrix=mat,
            allow_uncalibrated_cross_model=bool(args.get("allow_uncalibrated_cross_model", False)),
        )
        return {
            "ok": True,
            "backend": env.backend,
            "target": env.target,
            "ir_id": env.ir_id,
            "slab_id": env.slab_id,
            "warnings": list(env.warnings),
            "payload": env.payload,
        }

    if backend == "api_bridge":
        provider = str(args.get("provider", "gemini"))
        static_prefix = str(args.get("static_system_prefix", "SYSTEM: TALOS-TAP v1. Mathesis rules frozen."))
        include_png = bool(args.get("include_helena_png", False))
        return_b64 = bool(args.get("return_png_base64", False))
        adapter = PrefixCacheAPIAdapter(
            provider=provider,  # type: ignore[arg-type]
            static_system_prefix=static_prefix,
            ttl_seconds=int(args.get("ttl_seconds", 3600)),
            prompt_cache_key=args.get("prompt_cache_key"),
            model_name=args.get("model_name"),
            cache_mode=str(args.get("cache_mode", "auto")),  # type: ignore[arg-type]
            previous_interaction_id=args.get("previous_interaction_id"),
            thinking_level=args.get("thinking_level"),
        )
        env = adapter.attach(ir, latent_matrix=mat, include_helena_png=include_png)
        out_payload = env.payload
        helena_info = None
        if include_png:
            png_bytes = encode_ir_to_helena_png(ir, mat)
            helena_info = {
                "png_bytes": len(png_bytes),
                "png_sha256": hashlib.sha256(png_bytes).hexdigest(),
            }
            if not return_b64:
                # Avoid dumping inline base64 blob into chat unless caller explicitly asks
                out_payload = json.loads(json.dumps(env.payload))
                if provider == "gemini":
                    if "cachedContent" in out_payload:
                        for part in out_payload["cachedContent"]["contents"][0]["parts"]:
                            if "inlineData" in part:
                                part["inlineData"]["data"] = f"<omitted:{len(png_bytes)}B_sha256:{helena_info['png_sha256'][:12]}>"
                    elif isinstance(out_payload.get("input"), list):
                        for part in out_payload["input"]:
                            if part.get("type") == "image":
                                part["data"] = f"<omitted:{len(png_bytes)}B_sha256:{helena_info['png_sha256'][:12]}>"
                elif provider == "claude":
                    for blk in out_payload["messages"][0]["content"]:
                        if blk.get("type") == "image":
                            blk["source"]["data"] = f"<omitted:{len(png_bytes)}B_sha256:{helena_info['png_sha256'][:12]}>"
                else:
                    msg_c = out_payload["messages"][1]["content"]
                    if isinstance(msg_c, list):
                        for blk in msg_c:
                            if blk.get("type") == "image_url":
                                blk["image_url"]["url"] = f"data:image/png;base64,<omitted:{len(png_bytes)}B>"
        return {
            "ok": True,
            "backend": env.backend,
            "target": env.target,
            "ir_id": env.ir_id,
            "slab_id": env.slab_id,
            "static_prefix_sha256": env.static_prefix_sha256,
            "warnings": list(env.warnings),
            "helena_png": helena_info,
            "payload": out_payload,
        }

    if backend == "mcp_compact":
        adapter = McpCompactAdapter()
        env = adapter.attach(
            ir,
            exit_code=int(args.get("exit_code", 0)),
            mth_check=args.get("mth_check"),
            output_reg=args.get("output_reg"),
        )
        return {
            "ok": True,
            "backend": env.backend,
            "target": env.target,
            "ir_id": env.ir_id,
            "slab_id": env.slab_id,
            "payload": env.payload,
        }

    raise ValueError(f"Unknown backend={backend!r}; valid=['native_kv', 'api_bridge', 'mcp_compact']")


def tool_talos_eval_mth(args: Dict[str, Any]) -> Dict[str, Any]:
    if not _HAS_DUCK_VM or MathesisDuckVM is None:
        return {"ok": False, "error": {"code": "DUCKVM_UNAVAILABLE", "message": _DUCK_IMPORT_ERR}}
    source = args.get("mth_source")
    if source is None and args.get("slab_id") in _SLABS:
        source = _SLABS[args["slab_id"]][0].mth_source
    if not isinstance(source, str) or not source.strip():
        raise ValueError("Provide non-empty mth_source or a slab_id containing mth_source")

    vm = MathesisDuckVM()
    try:
        regs, receipt = vm.eval_mth(
            source,
            default_d=int(args.get("dim_d", 32)),
            default_k=int(args.get("rank_k", 2)),
            required_output_reg=args.get("required_output_reg"),
        )
        summary_sha = hashlib.sha256(
            f"{receipt.neumaier_checksum:.16e}:{sorted(regs.keys())}".encode("utf-8")
        ).hexdigest()[:16]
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


def tool_talos_list_slabs(_args: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "ok": True,
        "count": len(_SLABS),
        "slabs": [
            {
                "slab_id": sid,
                "ir_id": ir.ir_id,
                "shape": list(ir.shape),
                "stiefel_defect": ir.stiefel_defect,
                "sideband_sha256_prefix": ir.sideband.raw_sha256[:16],
                "has_mth": bool(ir.mth_source),
            }
            for sid, (ir, _mat) in _SLABS.items()
        ],
    }


def tool_talos_persona_chat(args: Dict[str, Any]) -> Dict[str, Any]:
    """Query the merged TALOS v7 LinearLoRA persona model live on ALADIN Ollama."""
    prompt = args.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("prompt must be a non-empty string")
    model = str(args.get("model", DEFAULT_PERSONA_MODEL)).strip() or DEFAULT_PERSONA_MODEL
    from talos_tap._security import (
        build_no_redirect_opener,
        read_bounded_error,
        read_bounded_http_json,
        validate_ollama_url,
    )

    ollama_url = validate_ollama_url(str(args.get("ollama_url", DEFAULT_OLLAMA_URL)))
    temperature = float(args.get("temperature", 0.0))
    num_predict = int(args.get("num_predict", 160))
    timeout_s = float(args.get("timeout_s", 120.0))
    slab_id = str(args.get("slab_id", "")).strip()

    user_content = prompt.strip()
    sideband_meta = None
    if slab_id:
        if slab_id not in _SLABS:
            raise KeyError(f"Unknown slab_id={slab_id!r}")
        ir, _mat = _SLABS[slab_id]
        raw_ctx = _SLAB_TEXTS.get(slab_id, "")
        lits = ", ".join(ir.sideband.exact_literals) if ir.sideband.exact_literals else "(none)"
        user_content = (
            f"[TALOS-IR SLAB={slab_id} | SHA256={ir.sideband.raw_sha256[:16]} | "
            f"StiefelDefect={ir.stiefel_defect:.3e} | EXACT_LITERALS={lits}]\n"
            f"{raw_ctx}\n\n"
            f"Pregunta: {user_content}"
        )
        sideband_meta = {
            "slab_id": slab_id,
            "ir_id": ir.ir_id,
            "sideband_sha256_prefix": ir.sideband.raw_sha256[:16],
            "stiefel_defect": ir.stiefel_defect,
        }

    messages: List[Dict[str, str]] = [
        {"role": "system", "content": str(args.get("system_prompt") or PERSONA_SYSTEM_PROMPT)},
        {"role": "user", "content": user_content},
    ]
    payload = json.dumps(
        {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": temperature, "num_predict": num_predict},
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        f"{ollama_url}/api/chat",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t0 = time.perf_counter()
    try:
        opener = build_no_redirect_opener()
        with opener.open(req, timeout=timeout_s) as resp:
            body = read_bounded_http_json(resp)
    except urllib.error.HTTPError as exc:
        err_txt = read_bounded_error(exc)
        return {
            "ok": False,
            "error": f"Ollama HTTP {exc.code}: {err_txt}",
            "model": model,
            "ollama_url": ollama_url,
        }
    except Exception as exc:
        return {
            "ok": False,
            "error": f"{type(exc).__name__}: {exc}",
            "model": model,
            "ollama_url": ollama_url,
        }
    latency_ms = (time.perf_counter() - t0) * 1000.0
    reply = ((body.get("message") or {}).get("content") or "").strip()
    return {
        "ok": True,
        "model": body.get("model", model),
        "ollama_url": ollama_url,
        "lora_adapter_sha256": PERSONA_LORA_SHA256 if model == DEFAULT_PERSONA_MODEL else None,
        "latency_ms": round(latency_ms, 2),
        "eval_count": body.get("eval_count"),
        "prompt_eval_count": body.get("prompt_eval_count"),
        "sideband": sideband_meta,
        "reply": reply,
    }


def tool_talos_gemini_cached_ask(args: Dict[str, Any]) -> Dict[str, Any]:
    """Stateful Gemini Interactions API call with >=4096-tok byte-identical implicit caching (95% discount on hits)."""
    if "evidence_ledger" in args and args.get("evidence_ledger") is not None:
        raise ValueError("Client-supplied evidence_ledger is forbidden; ledger is server-side only")
    if "strict_isa" in args and args.get("strict_isa") is not True:
        raise ValueError("Disabling strict_isa is forbidden; strict ISA verification is mandatory")
    prompt = args.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("prompt must be a non-empty string")
    session_id = str(args.get("session_id", "default")).strip() or "default"
    model = str(args.get("model", DEFAULT_GEMINI_MODEL)).strip() or DEFAULT_GEMINI_MODEL
    model_override = args.get("model_override")
    distill_local = bool(args.get("distill_local", False))
    raw_context = args.get("raw_context")
    slab_id = str(args.get("slab_id", "")).strip()

    extra_ctx_parts: List[str] = []
    local_distill_meta = None
    if slab_id:
        if slab_id not in _SLABS:
            raise KeyError(f"Unknown slab_id={slab_id!r}")
        ir, _mat = _SLABS[slab_id]
        raw_ctx_text = _SLAB_TEXTS.get(slab_id, "")
        if distill_local:
            local_distill_meta = local_aladin_distill(raw_ctx_text)
            extra_ctx_parts.append(
                f"[ALADIN_DISTILLED SLAB={slab_id} SHA={ir.sideband.raw_sha256[:12]}]:\n"
                f"{local_distill_meta['distilled_text']}"
            )
        else:
            extra_ctx_parts.append(
                f"[TALOS_SLAB={slab_id} SHA={ir.sideband.raw_sha256[:12]}]:\n{raw_ctx_text}"
            )
    elif isinstance(raw_context, str) and raw_context.strip():
        if distill_local:
            local_distill_meta = local_aladin_distill(raw_context)
            extra_ctx_parts.append(f"[ALADIN_DISTILLED]:\n{local_distill_meta['distilled_text']}")
        else:
            extra_ctx_parts.append(raw_context.strip())

    # Optional prefix_mode='talos_isa_v1'|'talos_isa_v2' (default stays backwards-compatible)
    prefix_mode = str(args.get("prefix_mode", "default")).strip() or "default"
    if prefix_mode not in ("default", "talos_isa_v1", "talos_isa_v2"):
        raise ValueError(
            f"Unsupported prefix_mode={prefix_mode!r}; expected 'default', 'talos_isa_v1', or 'talos_isa_v2'"
        )
    effective_model = str(model_override).strip() if model_override else model
    cache_key = (session_id, prefix_mode, effective_model)

    session = _GEMINI_SESSIONS.get(cache_key)
    if session is None:
        if prefix_mode == "talos_isa_v1":
            from talos_tap.talos_isa_codec import PREFIX_PATH as _ISA_PREFIX_PATH
            session = GeminiInteractionsCacheSession(model=effective_model, prefix_path=_ISA_PREFIX_PATH)
        elif prefix_mode == "talos_isa_v2":
            from talos_tap.talos_isa_v2_gate import PREFIX_V2_PATH as _ISA_V2_PREFIX_PATH
            session = GeminiInteractionsCacheSession(model=effective_model, prefix_path=_ISA_V2_PREFIX_PATH)
        else:
            session = GeminiInteractionsCacheSession(model=effective_model)
        if len(_GEMINI_SESSIONS) >= 32:
            oldest = next(iter(_GEMINI_SESSIONS))
            _GEMINI_SESSIONS.pop(oldest, None)
            _GEMINI_LEDGERS.pop(oldest, None)
        _GEMINI_SESSIONS[cache_key] = session

    reply, m = session.ask(
        prompt,
        model_override=str(model_override).strip() if model_override else None,
        extra_context="\n\n".join(extra_ctx_parts) if extra_ctx_parts else None,
    )

    isa_gate_out = None
    out_reply = reply
    if prefix_mode == "talos_isa_v2":
        from talos_tap.talos_isa_v2_gate import EvidenceLedger, verify_isa_output

        ledger = _GEMINI_LEDGERS.get(cache_key)
        if ledger is None:
            ledger = EvidenceLedger()
            _GEMINI_LEDGERS[cache_key] = ledger
        # Auto-anchor actual live Gemini usage metadata from this turn
        ledger.add_kv(
            "GEM",
            m.total_input_tokens,
            m.total_cached_tokens,
            m.total_output_tokens,
            round(m.cache_hit_ratio * 100.0, 2),
            round(m.input_cost_savings_pct, 2),
        )
        if slab_id and slab_id in _SLABS:
            s_ir, _s_mat = _SLABS[slab_id]
            ledger.add_ref(
                slab_id,
                f"{s_ir.shape[0]}x{s_ir.shape[1]}",
                f"{s_ir.stiefel_defect:.2e}",
                s_ir.sideband.raw_sha256[:12],
                "SB",
            )
        gate_rep = verify_isa_output(reply, ledger, strict_mode=True)
        isa_gate_out = gate_rep.to_dict()
        # Fail-closed downstream: callers receive quarantined safe_reply when any line is blocked
        out_reply = gate_rep.safe_reply
        if not gate_rep.ok:
            isa_gate_out["raw_reply_quarantined"] = True

    res = {
        "ok": True,
        "session_id": session_id,
        "prefix_mode": prefix_mode,
        "key_source": session.key_source,
        "prefix_sha256_prefix": session.prefix_sha256[:16],
        "turn": m.turn,
        "model": m.model,
        "interaction_id": m.interaction_id,
        "previous_interaction_id": m.previous_interaction_id,
        "latency_ms": m.latency_ms,
        "total_input_tokens": m.total_input_tokens,
        "total_cached_tokens": m.total_cached_tokens,
        "uncached_input_tokens": m.uncached_input_tokens,
        "total_output_tokens": m.total_output_tokens,
        "cache_hit_ratio": m.cache_hit_ratio,
        "effective_input_cost_ratio": m.effective_input_cost_ratio,
        "input_cost_savings_pct": m.input_cost_savings_pct,
        "local_distill": local_distill_meta,
        "reply": out_reply,
    }
    if isa_gate_out is not None:
        res["isa_gate"] = isa_gate_out
    return res


TOOLS_SCHEMA = [
    {
        "name": "talos_in",
        "description": "Encode raw UTF-8 text into a canonical TALOS-IR St(k,D) FP64 carrier with lossless Gate-1 sideband.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "raw_utf8": {"type": "string"},
                "slab_id": {"type": "string"},
                "dim_d": {"type": "integer", "default": 128},
                "rank_k": {"type": "integer", "default": 16},
                "exact_literals": {"type": "array", "items": {"type": "string"}},
                "mth_source": {"type": "string"},
                "model_key": {"type": "string"},
            },
            "required": ["raw_utf8", "slab_id"],
        },
    },
    {
        "name": "talos_attach_adapter",
        "description": "Attach a stored SLAB_ID to native_kv, api_bridge (gemini/claude/openai/deepseek/qwen_api), or mcp_compact.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "slab_id": {"type": "string"},
                "backend": {"type": "string", "enum": ["native_kv", "api_bridge", "mcp_compact"]},
                "model_key": {"type": "string"},
                "inject_mode": {"type": "string", "enum": ["past_key_values", "inputs_embeds", "dual"]},
                "has_calibrated_bridge": {"type": "boolean"},
                "allow_uncalibrated_cross_model": {"type": "boolean"},
                "provider": {"type": "string", "enum": ["gemini", "claude", "openai", "deepseek", "qwen_api"]},
                "static_system_prefix": {"type": "string"},
                "include_helena_png": {"type": "boolean"},
                "return_png_base64": {"type": "boolean"},
                "exit_code": {"type": "integer"},
                "mth_check": {"type": "string"},
                "output_reg": {},
            },
            "required": ["slab_id", "backend"],
        },
    },
    {
        "name": "talos_eval_mth",
        "description": "Evaluate Mathesis (.mth) source directly on MathesisDuckVM (real-time, zero compilation).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mth_source": {"type": "string"},
                "slab_id": {"type": "string"},
                "dim_d": {"type": "integer", "default": 32},
                "rank_k": {"type": "integer", "default": 2},
                "required_output_reg": {"type": "string"},
            },
        },
    },
    {
        "name": "talos_list_slabs",
        "description": "List stored TALOS-IR slabs without serializing 1D tensors.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "talos_persona_chat",
        "description": "Run live inference on ALADIN Ollama using the merged TALOS v7 LinearLoRA persona model (gandalf-persona-v7:1.5b-q8), optionally grounded with a stored SLAB_ID Gate-1 sideband.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string"},
                "slab_id": {"type": "string"},
                "model": {"type": "string", "default": DEFAULT_PERSONA_MODEL},
                "system_prompt": {"type": "string"},
                "temperature": {"type": "number", "default": 0.0},
                "num_predict": {"type": "integer", "default": 160},
                "ollama_url": {"type": "string", "default": DEFAULT_OLLAMA_URL},
                "timeout_s": {"type": "number", "default": 120.0},
            },
            "required": ["prompt"],
        },
    },
    {
        "name": "talos_gemini_cached_ask",
        "description": "Stateful Gemini Interactions API call using a >=4096-tok byte-identical prefix + previous_interaction_id for ~95% discount on cached input tokens, with optional $0 ALADIN local pre-distillation and model mixing.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string"},
                "session_id": {"type": "string", "default": "default"},
                "model": {"type": "string", "default": DEFAULT_GEMINI_MODEL},
                "model_override": {"type": "string"},
                "slab_id": {"type": "string"},
                "raw_context": {"type": "string"},
                "distill_local": {"type": "boolean", "default": False},
                "prefix_mode": {"type": "string", "enum": ["default", "talos_isa_v1", "talos_isa_v2"], "default": "default"},
            },
            "required": ["prompt"],
        },
    },
    {
        "name": "talos_einsof2_vector_roundtrip",
        "description": "Bidirectional Antigravity <-> 768-D FP64 Stiefel vector slab <-> einsof2-stiefel:1.5b-q8 (ALADIN Ollama) adapter. Vectorizes outbound query/file chunks (0 raw file tokens in chat), retracts onto St(k,768) order-4, runs einsof2-stiefel, re-embeds output to verify semantic alignment/grounding, persists lossless .npz slab, and returns compact verified tokens.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "source_path": {"type": "string"},
                "top_k": {"type": "integer", "default": 3},
                "max_chunks": {"type": "integer", "default": 60},
                "gen_model": {"type": "string", "default": DEFAULT_EINSOF2_GEN_MODEL},
                "embed_model": {"type": "string", "default": DEFAULT_EINSOF2_EMBED_MODEL},
                "ollama_url": {"type": "string", "default": DEFAULT_OLLAMA_URL},
                "num_predict": {"type": "integer", "default": 160},
                "temperature": {"type": "number", "default": 0.05},
            },
            "required": ["query"],
        },
    },
]

def tool_talos_einsof2_vector_roundtrip(args: Dict[str, Any]) -> Dict[str, Any]:
    from talos_tap._security import validate_ollama_url, validate_source_path

    safe_ollama_url = validate_ollama_url(str(args.get("ollama_url") or DEFAULT_OLLAMA_URL))
    raw_source = args.get("source_path")
    safe_source: str | None = None
    if raw_source is not None and str(raw_source).strip():
        safe_source = str(validate_source_path(str(raw_source)))
    return run_vector_roundtrip(
        query=str(args.get("query") or ""),
        source_path=safe_source,
        top_k=int(args.get("top_k", 3)),
        max_chunks=int(args.get("max_chunks", 60)),
        ollama_url=safe_ollama_url,
        gen_model=str(args.get("gen_model") or DEFAULT_EINSOF2_GEN_MODEL),
        embed_model=str(args.get("embed_model") or DEFAULT_EINSOF2_EMBED_MODEL),
        num_predict=int(args.get("num_predict", 160)),
        temperature=float(args.get("temperature", 0.05)),
    )


_DISPATCH = {
    "talos_in": tool_talos_in,
    "talos_attach_adapter": tool_talos_attach_adapter,
    "talos_eval_mth": tool_talos_eval_mth,
    "talos_list_slabs": tool_talos_list_slabs,
    "talos_persona_chat": tool_talos_persona_chat,
    "talos_gemini_cached_ask": tool_talos_gemini_cached_ask,
    "talos_einsof2_vector_roundtrip": tool_talos_einsof2_vector_roundtrip,
}


def _send(req_id: Any, result: Any = None, error: Any = None) -> None:
    msg: Dict[str, Any] = {"jsonrpc": "2.0", "id": req_id}
    if error is not None:
        msg["error"] = error
    else:
        msg["result"] = result
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def handle_request(req: Any) -> None:
    if not isinstance(req, dict):
        _send(None, error={"code": -32600, "message": "Invalid Request: JSON root must be an object"})
        return
    req_id = req.get("id")
    if req_id is not None and (isinstance(req_id, bool) or not isinstance(req_id, (str, int))):
        _send(None, error={"code": -32600, "message": "Invalid Request: id must be string, integer, or null"})
        return
    method = req.get("method")
    if not isinstance(method, str) or not method:
        _send(req_id, error={"code": -32600, "message": "Invalid Request: method must be a non-empty string"})
        return
    raw_params = req.get("params")
    if raw_params is None:
        params: Dict[str, Any] = {}
    elif isinstance(raw_params, dict):
        params = raw_params
    else:
        _send(req_id, error={"code": -32602, "message": "Invalid params: params must be an object"})
        return

    if method == "initialize":
        _send(
            req_id,
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            },
        )
        return
    if method == "notifications/initialized":
        return
    if method == "ping":
        _send(req_id, {})
        return
    if method == "tools/list":
        _send(req_id, {"tools": TOOLS_SCHEMA})
        return
    if method == "tools/call":
        name = params.get("name")
        if not isinstance(name, str) or not name:
            _send(req_id, error={"code": -32602, "message": "Invalid params: tool name must be a non-empty string"})
            return
        raw_arguments = params.get("arguments")
        if raw_arguments is None:
            arguments: Dict[str, Any] = {}
        elif isinstance(raw_arguments, dict):
            arguments = raw_arguments
        else:
            _send(req_id, error={"code": -32602, "message": "Invalid params: arguments must be an object"})
            return
        if name not in _DISPATCH:
            _send(req_id, error={"code": -32601, "message": f"Unknown tool: {name!r}"})
            return
        try:
            res = _DISPATCH[name](arguments)
            _send(
                req_id,
                {
                    "content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}],
                    "isError": not bool(res.get("ok", True)),
                },
            )
        except Exception as exc:
            from talos_tap._security import MAX_MCP_ERROR_CHARS, redact_secrets

            safe_msg = redact_secrets(f"{type(exc).__name__}: {exc}", max_chars=MAX_MCP_ERROR_CHARS)
            _send(
                req_id,
                {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps({"ok": False, "error": safe_msg}, ensure_ascii=False),
                        }
                    ],
                    "isError": True,
                },
            )
        return

    if req_id is not None:
        _send(req_id, error={"code": -32601, "message": f"Method not found: {method!r}"})


def main() -> int:
    for line in sys.stdin:
        s = line.strip()
        if not s:
            continue
        try:
            req = json.loads(s)
        except json.JSONDecodeError as exc:
            _send(None, error={"code": -32700, "message": f"Parse error: {exc}"})
            continue
        handle_request(req)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
