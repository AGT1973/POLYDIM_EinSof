# POLYDIM Standard-Format & Universal Harness Bridge

## Problem Solved

External users running POLYDIM models in standard agentic harnesses (Ollama, Claude Code, Codex CLI, Cline, Copilot CLI, OpenCode, OpenClaw, Hermes Agent/Desktop, Droid, Pi, Oh My Pi, DeepSeek Harness, Qwen Code, Terminal, Antigravity) were blocked by **custom loaders** (`trust_remote_code=True`, proprietary `auto_map` entries, non-standard GGUF architectures).

This module eliminates that barrier completely.

## Architecture

```
┌────────────────────────────────────────────────────────────────────────┐
│          USER'S HARNESS (any of 16 supported, zero custom loader)     │
│  Claude Code │ Codex CLI │ Cline │ Copilot │ OpenCode │ Ollama │ ... │
└──────┬──────────┬──────────┬──────────┬──────────┬──────────┬────────┘
       │ Anthropic│ OpenAI   │ OpenAI   │ OpenAI   │ OpenAI   │ Ollama
       │ Messages │ Responses│ Chat     │ Chat     │ Compat   │ Native
       ▼          ▼          ▼          ▼          ▼          ▼
┌────────────────────────────────────────────────────────────────────────┐
│  UniversalHarnessGateway (http://127.0.0.1:11435)                     │
│  Pure Python stdlib · 0 pip deps · Multi-protocol translator          │
│  /v1/messages → /v1/chat/completions → /v1/responses → /api/chat     │
└──────────────────────────────┬─────────────────────────────────────────┘
                               │ OpenAI Chat / Ollama Native
                               ▼
┌────────────────────────────────────────────────────────────────────────┐
│  Standard Backend (Ollama / llama-server / vLLM / SGLang / LM Studio) │
│  Loading GGUF or safetensors — ZERO custom loader / trust_remote_code │
└────────────────────────────────────────────────────────────────────────┘
```

## Modules

| File | Purpose |
|---|---|
| `standard_model_packager.py` | Bake LoRA+Stiefel into standard safetensors (`trust_remote_code=False`), audit safetensors/GGUF binaries, strip `auto_map` |
| `universal_harness_gateway.py` | Multi-protocol HTTP gateway (OpenAI Chat + Responses + Anthropic Messages + Ollama Native + SSE + tool_use) |
| `harness_config_generator.py` | Generate drop-in configs for all 16 harnesses |
| `polydim_standard_cli.py` | Unified CLI: `audit-safetensors`, `audit-gguf`, `generate-configs`, `serve`, `doctor` |

## Quick Start

```bash
# 1. Doctor check (verify local Ollama backend + 41 models)
python -m standard_harness.polydim_standard_cli doctor

# 2. Generate configs for all 16 harnesses
python -m standard_harness.polydim_standard_cli generate-configs --out ./configs

# 3. Start the Universal Gateway
python -m standard_harness.polydim_standard_cli serve --port 11435

# 4. Use from ANY harness (example: Claude Code)
export ANTHROPIC_BASE_URL="http://127.0.0.1:11435"
export ANTHROPIC_AUTH_TOKEN="polydim-local"
claude

# 5. Audit a GGUF file for standard compliance
python -m standard_harness.polydim_standard_cli audit-gguf path/to/model.gguf

# 6. Audit safetensors for trust_remote_code=False compliance
python -m standard_harness.polydim_standard_cli audit-safetensors path/to/model_dir/
```

## Verification

```
pytest -v standard_harness/tests/test_standard_harness_adversarial.py
# 6 passed in 56.65s (Exit Code 0, live Ollama silicon test)
```

## Standard Formats Supported

- **safetensors**: Fused weights with Stiefel polar retraction order-4 baked in FP64, `config.json` stripped of `auto_map`/`_auto_class`, architecture validated against 25 upstream HF classes
- **GGUF v2/v3**: Binary-level audit (magic, architecture, `tokenizer.chat_template`), validated against 25 upstream llama.cpp/Ollama architectures

## License

POLYDIM-EinsofOS Research Initiative · Ariel H. García Traba (ORCID: 0009-0001-2787-6067)
