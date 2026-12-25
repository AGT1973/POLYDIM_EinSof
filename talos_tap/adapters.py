"""Three thin edge adapters over a single canonical TALOS-IR payload:

1. NativeKVAdapter      — Open-weight models (past_key_values / inputs_embeds, architecture-keyed).
2. PrefixCacheAPIAdapter — Closed APIs (Gemini cachedContents, Claude cache_control, OpenAI/DeepSeek prefix).
3. McpCompactAdapter    — Universal MCP tool response (Ghost Protocol: zero 1D tensor dumps).
"""
from __future__ import annotations

import base64
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict, List, Literal, Optional, Tuple

import numpy as np

from .talos_ir import (
    TALOS_IR_SCHEMA,
    TalosIR,
    compute_model_fingerprint,
    encode_ir_to_helena_png,
    sha256_hex,
    validate_talos_ir,
)


@dataclass(frozen=True)
class ModelSpec:
    """Architecture fingerprint metadata for open-weight NativeKV binding."""
    model_id: str
    n_layers: int
    d_model: int
    n_kv_heads: int
    head_dim: int
    rope_theta: float
    sliding_window: Optional[int] = None

    @property
    def fingerprint(self) -> str:
        return compute_model_fingerprint(
            model_id=self.model_id,
            n_layers=self.n_layers,
            d_model=self.d_model,
            n_kv_heads=self.n_kv_heads,
            head_dim=self.head_dim,
            rope_theta=self.rope_theta,
            sliding_window=self.sliding_window,
        )


# Standard open-weight specs used in local/Kaggle TALOS benchmarks
KNOWN_MODEL_SPECS: Dict[str, ModelSpec] = {
    "qwen2.5-0.5b": ModelSpec("Qwen/Qwen2.5-0.5B-Instruct", 24, 896, 2, 64, 1_000_000.0),
    "qwen2.5-1.5b": ModelSpec("Qwen/Qwen2.5-1.5B-Instruct", 28, 1536, 2, 128, 1_000_000.0),
    "smollm2-360m": ModelSpec("HuggingFaceTB/SmolLM2-360M-Instruct", 32, 960, 5, 64, 100_000.0),
    # Verified against huggingface.co/Qwen/Qwen3-1.7B/raw/main/config.json (2026-12-23)
    "qwen3-1.7b": ModelSpec("Qwen/Qwen3-1.7B", 28, 2048, 8, 128, 1_000_000.0),
    "qwen3:1.7b": ModelSpec("Qwen/Qwen3-1.7B", 28, 2048, 8, 128, 1_000_000.0),
    "einsof3-stiefel:1.7b-q8": ModelSpec("Polydim-Einsof/einsof3-qwen3-1.7b-stiefel-gguf", 28, 2048, 8, 128, 1_000_000.0),
}


@dataclass(frozen=True)
class AdapterEnvelope:
    backend: str
    target: str
    ir_id: str
    slab_id: str
    payload: Dict[str, Any]
    static_prefix_sha256: Optional[str] = None
    warnings: Tuple[str, ...] = ()


class TalosAdapter(ABC):
    @abstractmethod
    def attach(self, ir: TalosIR, **kwargs: Any) -> AdapterEnvelope:
        ...


class NativeKVAdapter(TalosAdapter):
    """Open-weight KV-cache / inputs_embeds adapter.

    Enforces strict checkpoint ABI fingerprint matching: raw KV tensors are NOT
    cross-architecture portable without an explicitly calibrated bridge.
    """

    def __init__(
        self,
        spec: ModelSpec,
        inject_mode: Literal["past_key_values", "inputs_embeds", "dual"] = "past_key_values",
        has_calibrated_bridge: bool = False,
    ) -> None:
        self.spec = spec
        self.inject_mode = inject_mode
        self.has_calibrated_bridge = has_calibrated_bridge

    def attach(
        self,
        ir: TalosIR,
        *,
        latent_matrix: Optional[np.ndarray] = None,
        allow_uncalibrated_cross_model: bool = False,
        **_: Any,
    ) -> AdapterEnvelope:
        validate_talos_ir(ir, latent_matrix=latent_matrix)
        target_fp = self.spec.fingerprint
        warnings: List[str] = []

        if ir.source_model_fingerprint and ir.source_model_fingerprint != target_fp:
            if not (self.has_calibrated_bridge or allow_uncalibrated_cross_model):
                raise ValueError(
                    f"Cross-model KV/latent mismatch: source={ir.source_model_fingerprint[:12]} "
                    f"!= target={target_fp[:12]} ({self.spec.model_id}). "
                    "Provide a calibrated bridge or bind to matching checkpoint."
                )
            warnings.append("CROSS_MODEL_BRIDGE_ACTIVE")

        d_in, k_slots = ir.shape
        kv_shape_per_layer = [1, self.spec.n_kv_heads, k_slots, self.spec.head_dim]
        payload = {
            "schema": TALOS_IR_SCHEMA,
            "inject_mode": self.inject_mode,
            "model_id": self.spec.model_id,
            "model_fingerprint": target_fp,
            "n_layers": self.spec.n_layers,
            "d_model": self.spec.d_model,
            "kv_shape_per_layer": kv_shape_per_layer,
            "embeds_shape": [1, k_slots, self.spec.d_model],
            "source_d_in": d_in,
            "slab_id": ir.slab_id,
            "stiefel_defect": ir.stiefel_defect,
            "sideband_sha256": ir.sideband.raw_sha256,
            "mth_source": ir.mth_source,
            "requires_kv_projector": self.inject_mode in ("past_key_values", "dual"),
        }
        return AdapterEnvelope(
            backend="native_kv",
            target=self.spec.model_id,
            ir_id=ir.ir_id,
            slab_id=ir.slab_id,
            payload=payload,
            warnings=tuple(warnings),
        )


class PrefixCacheAPIAdapter(TalosAdapter):
    """Closed-API prefix/context cache envelope builder.

    Honest boundary: closed APIs (Gemini, Claude, OpenAI, DeepSeek) do NOT expose
    raw K/V tensors. This adapter freezes a byte-identical static prefix and passes
    only compact SLAB_ID/.mth handles in the dynamic tail so provider-side cache
    hits remain intact.

    For Gemini 4 (`gemini-4-*`) and Gemini Helium (`gemini-helium`), explicit
    `cachedContents` is NOT supported; default mode (`auto` / `implicit`) emits
    the Interactions API (`POST /v1beta/interactions`) implicit prefix caching
    contract (>= 4,096 tok; full multi-turn reuse requires >= 2,050 new tok,
    otherwise trailing 2,050 tok are reprocessed; `system_instruction`, `tools`,
    and `generation_config` must be re-sent on every turn even when chaining
    `previous_interaction_id`).
    """

    SUPPORTED_PROVIDERS = ("gemini", "claude", "openai", "deepseek", "qwen_api")
    EXPLICIT_CACHE_UNSUPPORTED_PREFIXES = ("gemini-4", "gemini-helium")

    def __init__(
        self,
        provider: Literal["gemini", "claude", "openai", "deepseek", "qwen_api"],
        static_system_prefix: str,
        *,
        ttl_seconds: int = 3600,
        mcp_tools_schema: Optional[List[Dict[str, Any]]] = None,
        prompt_cache_key: Optional[str] = None,
        model_name: Optional[str] = None,
        cache_mode: Literal["auto", "implicit", "explicit"] = "auto",
        previous_interaction_id: Optional[str] = None,
        thinking_level: Optional[str] = None,
        claude_ttl: Literal["5m", "1h"] = "5m",
        openai_api: Literal["responses", "chat_completions"] = "responses",
        openai_cache_retention: Literal["in_memory", "24h"] = "24h",
        previous_response_id: Optional[str] = None,
    ) -> None:
        if provider not in self.SUPPORTED_PROVIDERS:
            raise ValueError(f"Unsupported provider: {provider!r}")
        if not static_system_prefix:
            raise ValueError("static_system_prefix must be non-empty")
        if cache_mode not in ("auto", "implicit", "explicit"):
            raise ValueError(f"Unsupported cache_mode: {cache_mode!r}")
        if claude_ttl not in ("5m", "1h"):
            raise ValueError(f"Unsupported claude_ttl: {claude_ttl!r}")
        if openai_api not in ("responses", "chat_completions"):
            raise ValueError(f"Unsupported openai_api: {openai_api!r}")
        if openai_cache_retention not in ("in_memory", "24h"):
            raise ValueError(f"Unsupported openai_cache_retention: {openai_cache_retention!r}")
        if (
            provider == "gemini"
            and cache_mode == "explicit"
            and model_name
            and model_name.lower().startswith(self.EXPLICIT_CACHE_UNSUPPORTED_PREFIXES)
        ):
            raise ValueError(
                f"Explicit cachedContents is NOT supported on {model_name!r}. "
                "Use cache_mode='implicit' (or 'auto') with a byte-identical >=4096-token prefix."
            )
        self.provider = provider
        self.static_system_prefix = static_system_prefix
        self.ttl_seconds = int(ttl_seconds)
        self.mcp_tools_schema = list(mcp_tools_schema or [])
        self.prompt_cache_key = prompt_cache_key
        self.model_name = model_name
        self.cache_mode = cache_mode
        self.previous_interaction_id = previous_interaction_id
        self.thinking_level = thinking_level
        self.claude_ttl = claude_ttl
        self.openai_api = openai_api
        self.openai_cache_retention = openai_cache_retention
        self.previous_response_id = previous_response_id
        self._prefix_hash = sha256_hex(static_system_prefix.encode("utf-8"))

    def _use_gemini_implicit(self) -> bool:
        if self.cache_mode == "implicit":
            return True
        if self.cache_mode == "explicit":
            return False
        # auto: default to implicit for Gemini 4, Helium, or unspecified modern Gemini target
        if not self.model_name:
            return True
        return self.model_name.lower().startswith(self.EXPLICIT_CACHE_UNSUPPORTED_PREFIXES)

    @property
    def prefix_sha256(self) -> str:
        return self._prefix_hash

    def attach(
        self,
        ir: TalosIR,
        *,
        latent_matrix: Optional[np.ndarray] = None,
        include_helena_png: bool = False,
        **_: Any,
    ) -> AdapterEnvelope:
        validate_talos_ir(ir, latent_matrix=latent_matrix)
        dynamic_handle = (
            f"TALOS_REF id={ir.ir_id} slab={ir.slab_id} "
            f"shape={ir.shape[0]}x{ir.shape[1]} defect={ir.stiefel_defect:.2e} "
            f"sb={ir.sideband.raw_sha256[:16]}"
        )
        if ir.mth_source:
            dynamic_handle += f" mth={len(ir.mth_source)}B"

        helena_b64: Optional[str] = None
        if include_helena_png:
            if latent_matrix is None:
                raise ValueError("latent_matrix required when include_helena_png=True")
            png_bytes = encode_ir_to_helena_png(ir, latent_matrix)
            helena_b64 = base64.b64encode(png_bytes).decode("ascii")

        warnings: List[str] = ["CLOSED_API_OPAQUE_CACHE_ONLY"]

        if self.provider == "gemini":
            if self._use_gemini_implicit():
                warnings.append("CLOSED_API_IMPLICIT_PREFIX_ONLY")
                input_parts: Any = dynamic_handle
                if helena_b64:
                    # Option D audit note: PNG is visual content only, never an adapter/instruction register.
                    warnings.append("OPTION_D_PNG_CARRIER_NOT_INSTRUCTION_CHANNEL")
                    input_parts = [
                        {"type": "text", "text": dynamic_handle},
                        {"type": "image", "mime_type": "image/png", "data": helena_b64},
                    ]
                gen_cfg: Dict[str, Any] = {}
                if self.thinking_level:
                    gen_cfg["thinking_level"] = self.thinking_level
                payload = {
                    "endpoint": "POST /v1beta/interactions",
                    "model": self.model_name or "gemini-helium",
                    "cache_mode": "implicit_prefix",
                    "explicit_cached_contents_supported": False,
                    "min_implicit_cache_tokens": 4096,
                    "multi_turn_delta_tokens_for_full_cache": 2050,
                    "system_instruction": self.static_system_prefix,
                    "tools": list(self.mcp_tools_schema),
                    "generation_config": gen_cfg,
                    "interaction_scoped_params_resent_per_turn": True,
                    "input": input_parts,
                    "raw_kv_accessible": False,
                }
                if self.previous_interaction_id:
                    payload["previous_interaction_id"] = self.previous_interaction_id
            else:
                # Legacy explicit cache path (e.g., gemini-3.8-flash / gemini-2.5-*)
                static_parts: List[Dict[str, Any]] = [{"text": self.static_system_prefix}]
                if helena_b64:
                    warnings.append("OPTION_D_PNG_CARRIER_NOT_INSTRUCTION_CHANNEL")
                    static_parts.append({"inlineData": {"mimeType": "image/png", "data": helena_b64}})
                payload = {
                    "endpoint": "POST /v1beta/cachedContents",
                    "model": self.model_name or "gemini-3.8-flash",
                    "cache_mode": "explicit_cached_content_legacy",
                    "cachedContent": {
                        "systemInstruction": {"parts": [{"text": self.static_system_prefix}]},
                        "contents": [{"role": "user", "parts": static_parts}],
                        "ttl": f"{self.ttl_seconds}s",
                    },
                    "dynamicTail": {"role": "user", "parts": [{"text": dynamic_handle}]},
                    "raw_kv_accessible": False,
                }
        elif self.provider == "claude":
            cc: Dict[str, Any] = {"type": "ephemeral"}
            if self.claude_ttl == "1h":
                cc["ttl"] = "1h"
            # Strict Anthropic cache evaluation order: tools -> system -> messages
            tools_blocks = [
                {**t, "cache_control": dict(cc)} if i == len(self.mcp_tools_schema) - 1 else dict(t)
                for i, t in enumerate(self.mcp_tools_schema)
            ]
            system_blocks: List[Dict[str, Any]] = [
                {
                    "type": "text",
                    "text": self.static_system_prefix,
                    "cache_control": dict(cc),
                }
            ]
            user_content: List[Dict[str, Any]] = []
            if helena_b64:
                warnings.append("OPTION_D_PNG_CARRIER_NOT_INSTRUCTION_CHANNEL")
                user_content.append(
                    {
                        "type": "image",
                        "source": {"type": "base64", "media_type": "image/png", "data": helena_b64},
                        "cache_control": dict(cc),
                    }
                )
            user_content.append({"type": "text", "text": dynamic_handle})
            payload = {
                "endpoint": "POST /v1/messages",
                "cache_order": ["tools", "system", "messages"],
                "cache_ttl": self.claude_ttl,
                "tools": tools_blocks,
                "system": system_blocks,
                "messages": [{"role": "user", "content": user_content}],
                "raw_kv_accessible": False,
            }
        elif self.provider == "openai" and self.openai_api == "responses":
            input_content: Any = dynamic_handle
            if helena_b64:
                warnings.append("OPTION_D_PNG_CARRIER_NOT_INSTRUCTION_CHANNEL")
                input_content = [
                    {
                        "role": "user",
                        "content": [
                            {"type": "input_text", "text": dynamic_handle},
                            {"type": "input_image", "image_url": f"data:image/png;base64,{helena_b64}"},
                        ],
                    }
                ]
            payload = {
                "endpoint": "POST /v1/responses",
                "instructions": self.static_system_prefix,
                "tools": list(self.mcp_tools_schema),
                "input": input_content,
                "prompt_cache_retention": self.openai_cache_retention,
                "raw_kv_accessible": False,
            }
            if self.prompt_cache_key:
                payload["prompt_cache_key"] = self.prompt_cache_key
            if self.previous_response_id:
                payload["previous_response_id"] = self.previous_response_id
        else:
            # OpenAI (legacy chat_completions) / DeepSeek / Qwen API: deterministic byte-identical prefix
            user_msg: Any
            if helena_b64:
                warnings.append("OPTION_D_PNG_CARRIER_NOT_INSTRUCTION_CHANNEL")
                user_msg = [
                    {"type": "text", "text": dynamic_handle},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{helena_b64}"}},
                ]
            else:
                user_msg = dynamic_handle
            payload = {
                "messages": [
                    {"role": "system", "content": self.static_system_prefix},
                    {"role": "user", "content": user_msg},
                ],
                "tools": list(self.mcp_tools_schema),
                "raw_kv_accessible": False,
            }
            if self.prompt_cache_key:
                payload["prompt_cache_key"] = self.prompt_cache_key

        return AdapterEnvelope(
            backend="api_bridge",
            target=self.provider,
            ir_id=ir.ir_id,
            slab_id=ir.slab_id,
            payload=payload,
            static_prefix_sha256=self._prefix_hash,
            warnings=tuple(warnings),
        )


class McpCompactAdapter(TalosAdapter):
    """Universal Ghost-safe MCP tool envelope (blocks raw D >= 100 tensor dumps)."""

    MAX_INLINE_FLOAT_ELEMENTS = 99

    def attach(
        self,
        ir: TalosIR,
        *,
        exit_code: int = 0,
        mth_check: Optional[str] = None,
        output_reg: Optional[Any] = None,
        **_: Any,
    ) -> AdapterEnvelope:
        validate_talos_ir(ir)
        if isinstance(output_reg, (list, tuple)) and len(output_reg) > self.MAX_INLINE_FLOAT_ELEMENTS:
            raise ValueError(
                f"Ghost Protocol violation: refusing to serialize {len(output_reg)} elements inline "
                f"(limit={self.MAX_INLINE_FLOAT_ELEMENTS}). Pass SLAB_ID instead."
            )
        payload = {
            "schema": TALOS_IR_SCHEMA,
            "ir_id": ir.ir_id,
            "slab_id": ir.slab_id,
            "manifold": ir.manifold,
            "shape": list(ir.shape),
            "exit_code": int(exit_code),
            "stiefel_defect": ir.stiefel_defect,
            "sideband_sha256": ir.sideband.raw_sha256,
            "exact_literals_count": len(ir.sideband.exact_literals),
            "mth_check": mth_check,
            "output_reg": output_reg,
        }
        return AdapterEnvelope(
            backend="mcp_compact",
            target="universal_mcp",
            ir_id=ir.ir_id,
            slab_id=ir.slab_id,
            payload=payload,
        )
