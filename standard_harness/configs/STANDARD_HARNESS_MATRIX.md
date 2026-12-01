# POLYDIM Standard-Format Harness Compatibility Matrix (Zero Custom Loaders)

Todos los harnesses listados operan contra pesos **100% estándar** (`GGUF` vía Ollama/llama.cpp o `safetensors` fusionado con `trust_remote_code=False` vía vLLM/SGLang), sin ningún cargador propietario.

- **Gateway Universal:** `http://127.0.0.1:11435` (OpenAI `/v1/chat/completions`, OpenAI `/v1/responses`, Anthropic `/v1/messages`, Ollama `/api/*`)
- **Backend estándar por defecto:** `http://127.0.0.1:11434` | Modelo: `einsof-qwen-comm-slm:latest`

| Harness | Formato Modelo | Protocolo Estándar | Config Generada |
|---|---|---|---|
| Ollama | GGUF estándar | Ollama Native (`/api/*`) | `ollama/Modelfile.polydim`, `ollama/quickstart.ps1` |
| Claude Code | GGUF / safetensors | Anthropic Messages (`/v1/messages` + SSE) | `claude_code/claude_code.ps1`, `claude_code/settings.json` |
| Codex CLI | GGUF / safetensors | OpenAI Responses (`/v1/responses`) | `codex_cli/config.toml`, `codex_cli/launch.ps1` |
| OpenClaw | GGUF / safetensors | OpenAI Chat (`/v1/chat/completions`) | `openclaw/openclaw.json` |
| OpenCode | GGUF / safetensors | OpenAI Compatible (`@ai-sdk/openai-compatible`) | `opencode/opencode.json` |
| Hermes Agent | GGUF / safetensors | OpenAI Chat (`/v1/chat/completions`) | `hermes_agent/config.yaml`, `hermes_agent/hermes.env.example` |
| Hermes Desktop | GGUF / safetensors | OpenAI Chat / Ollama | `hermes_desktop/provider_profile.json` |
| Droid (Factory) | GGUF / safetensors | OpenAI Generic Chat API | `droid/factory_config.json` |
| Pi | GGUF / safetensors | OpenAI Completions | `pi/models.json` |
| Oh My Pi | GGUF / safetensors | OpenAI Completions | `oh_my_pi/models.json` |
| Cline | GGUF / safetensors | OpenAI Compatible / Ollama + MCP | `cline/cline_provider_settings.json` |
| Copilot CLI | GGUF / safetensors | BYOK OpenAI Compatible + MCP | `copilot_cli/copilot_byok.ps1`, `copilot_cli/mcp-config.json` |
| DeepSeek Harness | GGUF / safetensors | OpenAI Chat (`DEEPSEEK_BASE_URL`) | `deepseek_harness/deepseek_env.ps1` |
| Qwen Code | GGUF / safetensors | OpenAI Chat (`OPENAI_BASE_URL`) | `qwen_code/settings.json`, `qwen_code/qwen_code.ps1` |
| Terminal (CLI/curl) | GGUF / safetensors | OpenAI + Anthropic + Ollama | `terminal/polydim_env.ps1`, `terminal/polydim_env.sh` |
| Antigravity | GGUF / safetensors | MCP + Ollama + Universal Gateway | `antigravity/ollama_local_profile.json` |

## Catálogo GGUF Estándar en Hugging Face (`Polydim-Einsof`)
- `Polydim-Einsof/einsof2-gemma4-31b-stiefel-gguf` (`Q4_K_M`): `ollama run hf.co/Polydim-Einsof/einsof2-gemma4-31b-stiefel-gguf:Q4_K_M`
- `Polydim-Einsof/einsof2-deepseek-v4-lite-stiefel-gguf` (`Q4_K_M`): `ollama run hf.co/Polydim-Einsof/einsof2-deepseek-v4-lite-stiefel-gguf:Q4_K_M`
- `Polydim-Einsof/einsof2-qwen3.8-27b-stiefel-gguf` (`Q4_K_M`): `ollama run hf.co/Polydim-Einsof/einsof2-qwen3.8-27b-stiefel-gguf:Q4_K_M`
- `Polydim-Einsof/einsof2-glm4-9b-stiefel-gguf` (`Q4_K_M`): `ollama run hf.co/Polydim-Einsof/einsof2-glm4-9b-stiefel-gguf:Q4_K_M`
