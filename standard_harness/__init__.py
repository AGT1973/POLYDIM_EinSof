# -*- coding: utf-8 -*-
"""
POLYDIM Standard-Format (safetensors / GGUF) & Universal Harness Bridge
=======================================================================
Elimina la dependencia de cargadores personalizados (custom loaders / trust_remote_code)
para que cualquier usuario ejecute modelos POLYDIM-Einsof en formato estándar
(safetensors o GGUF) en Ollama, Claude Code, Codex CLI, OpenClaw, OpenCode,
Hermes Agent, Hermes Desktop, Droid, Pi, Oh My Pi, Cline, Copilot CLI,
DeepSeek Harness, Qwen Code, Terminal y Antigravity.
"""

from .standard_model_packager import (
    STANDARD_HF_ARCHITECTURES,
    STANDARD_GGUF_ARCHITECTURES,
    audit_gguf_standard,
    audit_safetensors_standard,
    bake_stiefel_safetensors,
    generate_ollama_modelfile,
    merge_peft_safetensors_dir,
    project_stiefel_polar_order4_fp64,
    read_safetensors_dict,
    write_minimal_gguf_v3,
    write_standard_safetensors,
)
from .universal_harness_gateway import (
    GatewayConfig,
    UniversalHarnessGateway,
    anthropic_to_openai_request,
    openai_to_anthropic_response,
    responses_to_chat_request,
    chat_to_responses_payload,
)
from .harness_config_generator import (
    SUPPORTED_HARNESSES,
    generate_all_harness_configs,
)

__all__ = [
    "STANDARD_HF_ARCHITECTURES",
    "STANDARD_GGUF_ARCHITECTURES",
    "audit_gguf_standard",
    "audit_safetensors_standard",
    "bake_stiefel_safetensors",
    "generate_ollama_modelfile",
    "merge_peft_safetensors_dir",
    "project_stiefel_polar_order4_fp64",
    "read_safetensors_dict",
    "write_minimal_gguf_v3",
    "write_standard_safetensors",
    "GatewayConfig",
    "UniversalHarnessGateway",
    "anthropic_to_openai_request",
    "openai_to_anthropic_response",
    "responses_to_chat_request",
    "chat_to_responses_payload",
    "SUPPORTED_HARNESSES",
    "generate_all_harness_configs",
]
