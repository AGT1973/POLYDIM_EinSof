---
name: polydim-cowork-install
description: Autonomous Co-Work installer skill for an AI assistant (Antigravity, Gemini, Claude Code, Cursor) to install Antigravity, POLYDIM_EinSof, Ollama, and Einsof/Hugging Face models on a student's Mac Mini Server + Client PC with zero Git or CLI burden on the human.
---

# POLYDIM Co-Work Autonomous Installer (Zero-Git / Zero-Human-CLI)

> **MANDATORY RULE FOR THE STUDENT'S AI:** The human user owns the hardware, licenses, and AI account — they do **NOT** know `git`, shell syntax, or compilers. **You (the AI assistant)** execute every download, setup, verification, and LAN bridge step autonomously, asking only clean yes/no confirmations before OS-level installs.

## 1. Zero-Git Repository Acquisition
If `git` is missing or fails, download the canonical bundle directly over HTTPS (standard Python / PowerShell / `curl`):
- ZIP URL: `https://github.com/AGT1973/POLYDIM_EinSof/archive/refs/heads/main.zip`
- Unpack to a clean local folder (e.g., `~/POLYDIM_EinSof` on macOS/Linux or `C:\POLYDIM_EinSof` on Windows).
- Also read `AGENT_BOOTSTRAP.md` inside the unpacked folder.

## 2. Mode A — Personal Server (Mac Mini Apple Silicon / Mini-PC Linux)
When the user designates this machine as the **Server** (e.g., Mac Mini M1–M4 Unified Memory):
1. **Antigravity IDE / CLI (if requested & missing):** Check if Antigravity (`agy`) is installed; guide/install using the official OS installer without forcing the human to debug paths.
2. **Python 3.10+ & One-Command Server Package Install:** Ensure Python 3.10+ is available (`brew install python` on macOS, `apt`/`winget` on Linux/Windows), then install `pip install -e ".[server]"` (or `pip install -e .` if offline/minimal) inside the unpacked folder and verify `python hello_polydim.py`, `polydim-server status`, and `pytest -v tests/` (`Exit Code 0`).
3. **Autonomous Mini-Server / ALADIN Backup Setup (`polydim-server`, $0 USD):**
   - Check/install Ollama (`brew install ollama` or official macOS/Linux installer) and start it on the private LAN (`OLLAMA_HOST=0.0.0.0:11434 ollama serve` / `launchctl setenv OLLAMA_HOST "0.0.0.0:11434"` on macOS).
   - Run `polydim-server init --role mac-mini --pull-gguf` (or `--role backup-aladin` when acting as an ALADIN failover server; add `--with-hf` to also pull `.safetensors` from Hugging Face). This automatically calibrates Q4_K_M GGUF pulls (`einsof2-glm4-9b-stiefel-gguf`, `einsof2-deepseek-prover-v2-stiefel-gguf`, or 1.5B on 8 GB hosts) and writes `launchd`/`systemd` definitions.
   - Never advise the human to pay for Hugging Face Deploy/Inference API buttons; `polydim-server pull-hf <repo>` and `ollama pull hf.co/...` are 100% free.
4. **Sovereign MCP & Gateway:**
   - Run `python setup_einsof.py` to register `polydim_einsof` + `mathesis_pmtp` MCP tools in `~/.gemini/config/mcp_config.json`.
   - Optionally expose the OpenAI/Ollama-compatible gateway via `python -m standard_harness.polydim_standard_cli serve --host 0.0.0.0 --port 11435 --backend http://127.0.0.1:11434`.
5. **Report to the Human in Plain Language:** Show the Mac Mini's local LAN IP and confirm which models are ready.

## 3. Mode B — Client PC (Connecting PC <-> Mac Mini Server)
When running on the **Client PC**:
1. Unpack the same ZIP (`POLYDIM_EinSof`) without requiring `git` and install dependencies (`pip install -e .`).
2. Run `python setup_einsof.py --aladin-host <MAC_MINI_LAN_IP>` and set `OLLAMA_HOST=http://<MAC_MINI_LAN_IP>:11434` for the student's AI workspace so the PC sends compact requests/vectors to the Mac Mini server while the Mac Mini handles model inference and intra-host shared-memory (`PmtpShmBus`) at `0` text tokens.
3. Verify connectivity (`/api/tags` on the Mac Mini IP) and `hello_polydim.py` (`Exit Code 0`), then explain cleanly in non-technical language that the bridge is live.
