#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
POLYDIM Universal Harness Config Generator (16+ Harnesses, 0 Custom Loaders)
============================================================================
Genera configuraciones listas para copiar/ejecutar en los 16 harnesses estándar
sin cargadores personalizados (consumiendo GGUF vía Ollama/llama-server o
safetensors vía vLLM/SGLang detrás del Gateway Universal POLYDIM):

  1. Ollama          9. Pi
  2. Claude Code    10. Oh My Pi
  3. Codex CLI      11. Cline
  4. OpenClaw       12. Copilot CLI
  5. OpenCode       13. DeepSeek Harness
  6. Hermes Agent   14. Qwen Code
  7. Hermes Desktop 15. Terminal (PowerShell / Bash / curl)
  8. Droid          16. Antigravity
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

SUPPORTED_HARNESSES = (
    "ollama",
    "claude_code",
    "codex_cli",
    "openclaw",
    "opencode",
    "hermes_agent",
    "hermes_desktop",
    "droid",
    "pi",
    "oh_my_pi",
    "cline",
    "copilot_cli",
    "deepseek_harness",
    "qwen_code",
    "terminal",
    "antigravity",
)

# Modelos GGUF reales verificados en Hugging Face (Polydim-Einsof) — 100% estándar llama.cpp/Ollama
HF_STANDARD_GGUF_CATALOG = [
    {
        "alias": "polydim-gemma4-31b",
        "hf_repo": "Polydim-Einsof/einsof2-gemma4-31b-stiefel-gguf",
        "quant": "Q4_K_M",
        "ollama_pull": "ollama run hf.co/Polydim-Einsof/einsof2-gemma4-31b-stiefel-gguf:Q4_K_M",
    },
    {
        "alias": "polydim-deepseek-v4",
        "hf_repo": "Polydim-Einsof/einsof2-deepseek-v4-lite-stiefel-gguf",
        "quant": "Q4_K_M",
        "ollama_pull": "ollama run hf.co/Polydim-Einsof/einsof2-deepseek-v4-lite-stiefel-gguf:Q4_K_M",
    },
    {
        "alias": "polydim-qwen38-27b",
        "hf_repo": "Polydim-Einsof/einsof2-qwen3.8-27b-stiefel-gguf",
        "quant": "Q4_K_M",
        "ollama_pull": "ollama run hf.co/Polydim-Einsof/einsof2-qwen3.8-27b-stiefel-gguf:Q4_K_M",
    },
    {
        "alias": "polydim-glm4-9b",
        "hf_repo": "Polydim-Einsof/einsof2-glm4-9b-stiefel-gguf",
        "quant": "Q4_K_M",
        "ollama_pull": "ollama run hf.co/Polydim-Einsof/einsof2-glm4-9b-stiefel-gguf:Q4_K_M",
    },
]


def _write_text(path: Path, content: str) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return str(path)


def _write_json(path: Path, obj: Any) -> str:
    return _write_text(path, json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


def generate_all_harness_configs(
    output_dir: str | Path,
    gateway_base_url: str = "http://127.0.0.1:11435",
    ollama_base_url: str = "http://127.0.0.1:11434",
    model_id: str = "einsof-qwen-comm-slm:latest",
    api_key_placeholder: str = "polydim-local",
) -> Dict[str, List[str]]:
    """
    Emite configuraciones estándar verificables para los 16 harnesses objetivo.
    Nota Regla 10: usa únicamente marcador local no-secreto (`polydim-local`).
    """
    root = Path(output_dir)
    root.mkdir(parents=True, exist_ok=True)
    v1_url = f"{gateway_base_url.rstrip('/')}/v1"
    generated: Dict[str, List[str]] = {}

    # 1. Ollama (GGUF nativo estándar)
    generated["ollama"] = [
        _write_text(
            root / "ollama" / "Modelfile.polydim",
            (
                f"# Reemplazar con cualquier .gguf estándar local o referencia hf.co/Polydim-Einsof/...\n"
                f"FROM {model_id}\n"
                f"PARAMETER num_ctx 8192\n"
                f"PARAMETER temperature 0.2\n"
                f'SYSTEM """You are POLYDIM-Einsof running on standard GGUF weights with zero custom loader."""\n'
            ),
        ),
        _write_text(
            root / "ollama" / "quickstart.ps1",
            (
                "# Ejecución directa en Ollama con GGUF estándar (sin cargador personalizado)\n"
                f"ollama run {model_id}\n"
                "# O descarga directa desde Hugging Face en formato GGUF estándar:\n"
                "# ollama run hf.co/Polydim-Einsof/einsof2-glm4-9b-stiefel-gguf:Q4_K_M\n"
            ),
        ),
        _write_text(
            root / "ollama" / "quickstart.sh",
            (
                "#!/usr/bin/env bash\n"
                f"ollama run {model_id}\n"
            ),
        ),
    ]

    # 2. Claude Code (Anthropic Messages API /v1/messages)
    generated["claude_code"] = [
        _write_text(
            root / "claude_code" / "claude_code.ps1",
            (
                f'$env:ANTHROPIC_BASE_URL = "{gateway_base_url}"\n'
                f'$env:ANTHROPIC_AUTH_TOKEN = "{api_key_placeholder}"\n'
                f'$env:ANTHROPIC_MODEL = "{model_id}"\n'
                "claude\n"
            ),
        ),
        _write_text(
            root / "claude_code" / "claude_code.sh",
            (
                "#!/usr/bin/env bash\n"
                f'export ANTHROPIC_BASE_URL="{gateway_base_url}"\n'
                f'export ANTHROPIC_AUTH_TOKEN="{api_key_placeholder}"\n'
                f'export ANTHROPIC_MODEL="{model_id}"\n'
                "claude\n"
            ),
        ),
        _write_json(
            root / "claude_code" / "settings.json",
            {
                "env": {
                    "ANTHROPIC_BASE_URL": gateway_base_url,
                    "ANTHROPIC_AUTH_TOKEN": api_key_placeholder,
                    "ANTHROPIC_MODEL": model_id,
                }
            },
        ),
    ]

    # 3. Codex CLI (OpenAI Responses / Chat API via ~/.codex/config.toml)
    generated["codex_cli"] = [
        _write_text(
            root / "codex_cli" / "config.toml",
            (
                f'model = "{model_id}"\n'
                'model_provider = "polydim"\n\n'
                "[model_providers.polydim]\n"
                'name = "POLYDIM Standard (GGUF/safetensors)"\n'
                f'base_url = "{v1_url}"\n'
                'env_key = "POLYDIM_API_KEY"\n'
                'wire_api = "responses"\n'
            ),
        ),
        _write_text(
            root / "codex_cli" / "launch.ps1",
            (
                f'$env:POLYDIM_API_KEY = "{api_key_placeholder}"\n'
                f'codex -c model_provider=polydim -m "{model_id}"\n'
            ),
        ),
    ]

    # 4. OpenClaw (models.providers.polydim OpenAI-compatible)
    generated["openclaw"] = [
        _write_json(
            root / "openclaw" / "openclaw.json",
            {
                "models": {
                    "mode": "merge",
                    "providers": {
                        "polydim": {
                            "baseUrl": v1_url,
                            "apiKey": api_key_placeholder,
                            "api": "openai-completions",
                            "models": [
                                {
                                    "id": model_id,
                                    "name": f"POLYDIM Standard ({model_id})",
                                    "reasoning": False,
                                    "input": ["text"],
                                    "contextWindow": 32768,
                                    "maxTokens": 4096,
                                }
                            ],
                        }
                    },
                },
                "agents": {"defaults": {"model": {"primary": f"polydim/{model_id}"}}},
            },
        )
    ]

    # 5. OpenCode (@ai-sdk/openai-compatible + MCP opcional)
    generated["opencode"] = [
        _write_json(
            root / "opencode" / "opencode.json",
            {
                "$schema": "https://opencode.ai/config.json",
                "provider": {
                    "polydim": {
                        "npm": "@ai-sdk/openai-compatible",
                        "name": "POLYDIM Standard (GGUF/safetensors)",
                        "options": {
                            "baseURL": v1_url,
                            "apiKey": api_key_placeholder,
                        },
                        "models": {
                            model_id: {
                                "name": f"POLYDIM Standard ({model_id})",
                                "limit": {"context": 32768, "output": 4096},
                            }
                        },
                    }
                },
                "model": f"polydim/{model_id}",
            },
        )
    ]

    # 6. Hermes Agent (~/.hermes/config.yaml + .env)
    generated["hermes_agent"] = [
        _write_text(
            root / "hermes_agent" / "config.yaml",
            (
                "model:\n"
                "  provider: custom\n"
                f"  default: {model_id}\n"
                f"  base_url: {v1_url}\n"
                "  api_key_env: OPENAI_API_KEY\n"
            ),
        ),
        _write_text(
            root / "hermes_agent" / "hermes.env.example",
            (
                f"OPENAI_BASE_URL={v1_url}\n"
                f"OPENAI_API_KEY={api_key_placeholder}\n"
                f"HERMES_MODEL={model_id}\n"
            ),
        ),
    ]

    # 7. Hermes Desktop (perfil JSON OpenAI-compat / Ollama)
    generated["hermes_desktop"] = [
        _write_json(
            root / "hermes_desktop" / "provider_profile.json",
            {
                "providerName": "POLYDIM Standard (Zero Custom Loader)",
                "protocol": "openai-compatible",
                "baseUrl": v1_url,
                "ollamaDirectUrl": ollama_base_url,
                "apiKey": api_key_placeholder,
                "defaultModel": model_id,
                "supportedFormats": ["gguf", "safetensors"],
            },
        )
    ]

    # 8. Droid (Factory Droid ~/.factory/config.json)
    generated["droid"] = [
        _write_json(
            root / "droid" / "factory_config.json",
            {
                "custom_models": [
                    {
                        "model_display_name": f"POLYDIM Standard ({model_id})",
                        "model": model_id,
                        "base_url": v1_url,
                        "api_key": api_key_placeholder,
                        "provider": "generic-chat-completion-api",
                        "max_tokens": 4096,
                    }
                ]
            },
        )
    ]

    # 9. Pi (~/.pi/agent/models.json)
    generated["pi"] = [
        _write_json(
            root / "pi" / "models.json",
            {
                "providers": {
                    "polydim": {
                        "baseUrl": v1_url,
                        "apiKey": api_key_placeholder,
                        "api": "openai-completions",
                        "models": [
                            {
                                "id": model_id,
                                "name": f"POLYDIM Standard ({model_id})",
                                "contextWindow": 32768,
                                "maxTokens": 4096,
                            }
                        ],
                    }
                }
            },
        )
    ]

    # 10. Oh My Pi (~/.omp/agent/models.json)
    generated["oh_my_pi"] = [
        _write_json(
            root / "oh_my_pi" / "models.json",
            {
                "providers": {
                    "polydim": {
                        "baseUrl": v1_url,
                        "apiKey": api_key_placeholder,
                        "api": "openai-completions",
                        "models": [
                            {
                                "id": model_id,
                                "name": f"POLYDIM Standard ({model_id})",
                                "contextWindow": 32768,
                                "maxTokens": 4096,
                            }
                        ],
                    }
                }
            },
        )
    ]

    # 11. Cline (OpenAI Compatible + Ollama + MCP)
    generated["cline"] = [
        _write_json(
            root / "cline" / "cline_provider_settings.json",
            {
                "apiProvider": "openai",
                "openAiBaseUrl": v1_url,
                "openAiApiKey": api_key_placeholder,
                "openAiModelId": model_id,
                "ollamaAlternative": {
                    "apiProvider": "ollama",
                    "ollamaBaseUrl": ollama_base_url,
                    "ollamaModelId": model_id,
                },
            },
        ),
        _write_json(
            root / "cline" / "cline_mcp_settings.json",
            {
                "mcpServers": {
                    "polydim-standard": {
                        "command": "python",
                        "args": ["-m", "standard_harness.polydim_standard_cli", "doctor"],
                        "disabled": False,
                    }
                }
            },
        ),
    ]

    # 12. Copilot CLI (BYOK OpenAI-compat + MCP)
    generated["copilot_cli"] = [
        _write_text(
            root / "copilot_cli" / "copilot_byok.ps1",
            (
                '$env:COPILOT_PROVIDER_TYPE = "openai"\n'
                f'$env:COPILOT_PROVIDER_BASE_URL = "{v1_url}"\n'
                f'$env:COPILOT_PROVIDER_API_KEY = "{api_key_placeholder}"\n'
                f'$env:COPILOT_MODEL = "{model_id}"\n'
                "copilot\n"
            ),
        ),
        _write_text(
            root / "copilot_cli" / "copilot_byok.sh",
            (
                "#!/usr/bin/env bash\n"
                'export COPILOT_PROVIDER_TYPE="openai"\n'
                f'export COPILOT_PROVIDER_BASE_URL="{v1_url}"\n'
                f'export COPILOT_PROVIDER_API_KEY="{api_key_placeholder}"\n'
                f'export COPILOT_MODEL="{model_id}"\n'
                "copilot\n"
            ),
        ),
        _write_json(
            root / "copilot_cli" / "mcp-config.json",
            {
                "mcpServers": {
                    "polydim-einsof": {
                        "type": "local",
                        "command": "python",
                        "args": ["-m", "standard_harness.polydim_standard_cli", "doctor"],
                    }
                }
            },
        ),
    ]

    # 13. DeepSeek Harness (OpenAI-compat base URL)
    generated["deepseek_harness"] = [
        _write_text(
            root / "deepseek_harness" / "deepseek_env.ps1",
            (
                f'$env:DEEPSEEK_BASE_URL = "{v1_url}"\n'
                f'$env:DEEPSEEK_API_KEY = "{api_key_placeholder}"\n'
                f'$env:OPENAI_BASE_URL = "{v1_url}"\n'
                f'$env:OPENAI_API_KEY = "{api_key_placeholder}"\n'
                f'$env:DEEPSEEK_MODEL = "{model_id}"\n'
            ),
        ),
        _write_text(
            root / "deepseek_harness" / "deepseek_env.sh",
            (
                "#!/usr/bin/env bash\n"
                f'export DEEPSEEK_BASE_URL="{v1_url}"\n'
                f'export DEEPSEEK_API_KEY="{api_key_placeholder}"\n'
                f'export OPENAI_BASE_URL="{v1_url}"\n'
                f'export OPENAI_API_KEY="{api_key_placeholder}"\n'
                f'export DEEPSEEK_MODEL="{model_id}"\n'
            ),
        ),
    ]

    # 14. Qwen Code (~/.qwen/settings.json + env)
    generated["qwen_code"] = [
        _write_json(
            root / "qwen_code" / "settings.json",
            {
                "security": {"auth": {"selectedType": "openai"}},
                "model": {"name": model_id},
                "env": {
                    "OPENAI_BASE_URL": v1_url,
                    "OPENAI_API_KEY": api_key_placeholder,
                    "OPENAI_MODEL": model_id,
                },
            },
        ),
        _write_text(
            root / "qwen_code" / "qwen_code.ps1",
            (
                f'$env:OPENAI_BASE_URL = "{v1_url}"\n'
                f'$env:OPENAI_API_KEY = "{api_key_placeholder}"\n'
                f'$env:OPENAI_MODEL = "{model_id}"\n'
                "qwen\n"
            ),
        ),
        _write_text(
            root / "qwen_code" / "qwen_code.sh",
            (
                "#!/usr/bin/env bash\n"
                f'export OPENAI_BASE_URL="{v1_url}"\n'
                f'export OPENAI_API_KEY="{api_key_placeholder}"\n'
                f'export OPENAI_MODEL="{model_id}"\n'
                "qwen\n"
            ),
        ),
    ]

    # 15. Terminal universal (PowerShell / Bash / curl)
    generated["terminal"] = [
        _write_text(
            root / "terminal" / "polydim_env.ps1",
            (
                f'$env:OPENAI_BASE_URL = "{v1_url}"\n'
                f'$env:OPENAI_API_KEY = "{api_key_placeholder}"\n'
                f'$env:ANTHROPIC_BASE_URL = "{gateway_base_url}"\n'
                f'$env:ANTHROPIC_AUTH_TOKEN = "{api_key_placeholder}"\n'
                f'$env:OLLAMA_HOST = "{ollama_base_url}"\n'
                f'$env:POLYDIM_MODEL = "{model_id}"\n'
            ),
        ),
        _write_text(
            root / "terminal" / "polydim_env.sh",
            (
                "#!/usr/bin/env bash\n"
                f'export OPENAI_BASE_URL="{v1_url}"\n'
                f'export OPENAI_API_KEY="{api_key_placeholder}"\n'
                f'export ANTHROPIC_BASE_URL="{gateway_base_url}"\n'
                f'export ANTHROPIC_AUTH_TOKEN="{api_key_placeholder}"\n'
                f'export OLLAMA_HOST="{ollama_base_url}"\n'
                f'export POLYDIM_MODEL="{model_id}"\n'
            ),
        ),
    ]

    # 16. Antigravity (local standard endpoint + MCP sin custom loader)
    generated["antigravity"] = [
        _write_json(
            root / "antigravity" / "ollama_local_profile.json",
            {
                "gateway_url": gateway_base_url,
                "openai_v1_url": v1_url,
                "anthropic_url": gateway_base_url,
                "ollama_url": ollama_base_url,
                "default_standard_model": model_id,
                "custom_loader_required": False,
                "hf_standard_gguf_catalog": HF_STANDARD_GGUF_CATALOG,
            },
        )
    ]

    # Matriz Maestra Markdown
    rows = [
        ("Ollama", "GGUF estándar", "Ollama Native (`/api/*`)", "`ollama/Modelfile.polydim`, `ollama/quickstart.ps1`"),
        ("Claude Code", "GGUF / safetensors", "Anthropic Messages (`/v1/messages` + SSE)", "`claude_code/claude_code.ps1`, `claude_code/settings.json`"),
        ("Codex CLI", "GGUF / safetensors", "OpenAI Responses (`/v1/responses`)", "`codex_cli/config.toml`, `codex_cli/launch.ps1`"),
        ("OpenClaw", "GGUF / safetensors", "OpenAI Chat (`/v1/chat/completions`)", "`openclaw/openclaw.json`"),
        ("OpenCode", "GGUF / safetensors", "OpenAI Compatible (`@ai-sdk/openai-compatible`)", "`opencode/opencode.json`"),
        ("Hermes Agent", "GGUF / safetensors", "OpenAI Chat (`/v1/chat/completions`)", "`hermes_agent/config.yaml`, `hermes_agent/hermes.env.example`"),
        ("Hermes Desktop", "GGUF / safetensors", "OpenAI Chat / Ollama", "`hermes_desktop/provider_profile.json`"),
        ("Droid (Factory)", "GGUF / safetensors", "OpenAI Generic Chat API", "`droid/factory_config.json`"),
        ("Pi", "GGUF / safetensors", "OpenAI Completions", "`pi/models.json`"),
        ("Oh My Pi", "GGUF / safetensors", "OpenAI Completions", "`oh_my_pi/models.json`"),
        ("Cline", "GGUF / safetensors", "OpenAI Compatible / Ollama + MCP", "`cline/cline_provider_settings.json`"),
        ("Copilot CLI", "GGUF / safetensors", "BYOK OpenAI Compatible + MCP", "`copilot_cli/copilot_byok.ps1`, `copilot_cli/mcp-config.json`"),
        ("DeepSeek Harness", "GGUF / safetensors", "OpenAI Chat (`DEEPSEEK_BASE_URL`)", "`deepseek_harness/deepseek_env.ps1`"),
        ("Qwen Code", "GGUF / safetensors", "OpenAI Chat (`OPENAI_BASE_URL`)", "`qwen_code/settings.json`, `qwen_code/qwen_code.ps1`"),
        ("Terminal (CLI/curl)", "GGUF / safetensors", "OpenAI + Anthropic + Ollama", "`terminal/polydim_env.ps1`, `terminal/polydim_env.sh`"),
        ("Antigravity", "GGUF / safetensors", "MCP + Ollama + Universal Gateway", "`antigravity/ollama_local_profile.json`"),
    ]
    md_lines = [
        "# POLYDIM Standard-Format Harness Compatibility Matrix (Zero Custom Loaders)",
        "",
        "Todos los harnesses listados operan contra pesos **100% estándar** (`GGUF` vía Ollama/llama.cpp o `safetensors` fusionado con `trust_remote_code=False` vía vLLM/SGLang), sin ningún cargador propietario.",
        "",
        f"- **Gateway Universal:** `{gateway_base_url}` (OpenAI `/v1/chat/completions`, OpenAI `/v1/responses`, Anthropic `/v1/messages`, Ollama `/api/*`)",
        f"- **Backend estándar por defecto:** `{ollama_base_url}` | Modelo: `{model_id}`",
        "",
        "| Harness | Formato Modelo | Protocolo Estándar | Config Generada |",
        "|---|---|---|---|",
    ]
    for h, fmt, proto, cfg_ref in rows:
        md_lines.append(f"| {h} | {fmt} | {proto} | {cfg_ref} |")
    md_lines.append("")
    md_lines.append("## Catálogo GGUF Estándar en Hugging Face (`Polydim-Einsof`)")
    for item in HF_STANDARD_GGUF_CATALOG:
        md_lines.append(f"- `{item['hf_repo']}` (`{item['quant']}`): `{item['ollama_pull']}`")
    _write_text(root / "STANDARD_HARNESS_MATRIX.md", "\n".join(md_lines) + "\n")

    return generated
