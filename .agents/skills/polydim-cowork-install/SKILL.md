---
name: polydim-cowork-install
description: Autonomous Co-Work installer skill for an AI assistant (Antigravity, Gemini, Claude Code, Cursor) to install Antigravity, POLYDIM_EinSof, Ollama, and Einsof/Hugging Face models on a student's Mac Mini Server + Client PC with zero Git or CLI burden on the human.
---

# POLYDIM Co-Work Autonomous Installer (Zero-Git / Zero-Human-CLI)

> **MANDATORY RULE FOR THE STUDENT'S AI:** The human user owns the hardware, licenses, and AI account — they do **NOT** know `git`, shell syntax, or compilers. **You (the AI assistant)** prepare each step clearly, show the exact command and file diff to the user first, and wait for an explicit `"yes"` confirmation per step — especially before `pip install`, starting background servers, or modifying MCP/IDE configuration files (aligned with `AGENT_BOOTSTRAP.md` and `CLAUDE.md`). Never instruct the user to approve everything without reviewing.

## 1. Zero-Git Repository Acquisition (With Integrity Verification)
If `git` is missing or fails, download a pinned release archive and its signed `SHA256SUMS` over HTTPS (standard Python / PowerShell / `curl`):
- Releases page: `https://github.com/AGT1973/POLYDIM_EinSof/releases` (download the tagged `.zip` / `.tar.gz` plus `SHA256SUMS` and `SHA256SUMS.asc`/signature).
- **Mandatory SHA-256 verification before unpacking:**
  - macOS/Linux: `shasum -a 256 -c SHA256SUMS` (or `sha256sum -c SHA256SUMS`) and verify the release signature if GPG/cosign is installed.
  - Windows (PowerShell): `(Get-FileHash <archive>.zip -Algorithm SHA256).Hash` and compare byte-for-byte against `SHA256SUMS` before extracting.
- Only unpack after the hash matches (`~/POLYDIM_EinSof` on macOS/Linux or `C:\POLYDIM_EinSof` on Windows), and read `AGENT_BOOTSTRAP.md` inside the unpacked folder. If a branch snapshot (`main.zip`) is ever requested as a fallback, warn the user that branch archives change on every commit, display the computed SHA-256 and target commit, and wait for explicit confirmation before unpacking.

## 2. Mode A — Personal Server (Mac Mini Apple Silicon / Mini-PC Linux)
When the user designates this machine as the **Server** (e.g., Mac Mini M1–M4 Unified Memory):
1. **Antigravity IDE / CLI (if requested & missing):** Check if Antigravity (`agy`) is installed; guide/install using the official OS installer without forcing the human to debug paths.
2. **Python 3.10+ & Step-Confirmed Server Package Install:** Ensure Python 3.10+ is available (`brew install python` on macOS, `apt`/`winget` on Linux/Windows), show the exact command, and after explicit `"yes"` confirmation run `pip install -e ".[server]"` (or `pip install -e .` if offline/minimal) inside the unpacked folder. Verify `python hello_polydim.py`, `polydim-server status`, and `pytest -v tests/` (`Exit Code 0`).
3. **Autonomous Mini-Server / ALADIN Backup Setup (`polydim-server`, $0 USD — Localhost by Default):**
   - Check/install Ollama (`brew install ollama` or official macOS/Linux installer) and start it **bound to localhost only by default**: `OLLAMA_HOST=127.0.0.1:11434 ollama serve` (never bind `0.0.0.0` by default).
   - Run `polydim-server init --role mac-mini --pull-gguf` (or `--role backup-aladin` when acting as an ALADIN failover server; add `--with-hf` to also pull `.safetensors` from Hugging Face). This automatically calibrates Q4_K_M GGUF pulls (`einsof2-glm4-9b-stiefel-gguf`, `einsof2-deepseek-prover-v2-stiefel-gguf`, or 1.5B on 8 GB hosts) and writes `launchd`/`systemd` definitions.
   - Never advise the human to pay for Hugging Face Deploy/Inference API buttons; `polydim-server pull-hf <repo>` and `ollama pull hf.co/...` are 100% free.
4. **Sovereign MCP & Authenticated Gateway (Localhost by Default):**
   - Show the command and review the MCP diff before applying: `python setup_einsof.py` (which displays a unified diff and asks per-file confirmation before modifying `~/.gemini/config/mcp_config.json`, or accepts `--yes` only after the user reviews).
   - Start the OpenAI/Ollama-compatible gateway bound to **localhost only** by default: `python -m standard_harness.polydim_standard_cli serve --host 127.0.0.1 --port 11435 --backend http://127.0.0.1:11434`.
   - **Optional LAN Exposure (Explicit User Request Only):** Only bind the gateway to a LAN IP or `0.0.0.0` if the user explicitly requests remote client access, after warning about network exposure, enabling host firewall rules restricted to the client's IP/subnet, and supplying a mandatory `--api-key <SECRET_TOKEN>` (the CLI rejects non-loopback `--host` without `--api-key`). Keep Ollama on `127.0.0.1:11434` behind the authenticated gateway or an SSH tunnel.
5. **Report to the Human in Plain Language:** Show the active local endpoint (and LAN/SSH-tunnel details only if explicitly enabled) and confirm which models are ready.

## 3. Mode B — Client PC (Connecting PC <-> Mac Mini Server)
When running on the **Client PC**:
1. Download the same pinned release archive + `SHA256SUMS`, **verify the SHA-256 checksum first**, unpack without requiring `git`, and after explicit `"yes"` confirmation run `pip install -e .`.
2. Show the command and MCP diff first, then run `python setup_einsof.py --aladin-host <MAC_MINI_LAN_IP>` (or connect over an SSH tunnel `ssh -L 11435:127.0.0.1:11435 <user>@<MAC_MINI_LAN_IP>`) and configure the authenticated gateway URL + API key for the student's AI workspace so the PC sends compact requests/vectors to the Mac Mini server while the Mac Mini handles model inference and intra-host shared-memory (`PmtpShmBus`) at `0` text tokens.
3. Verify connectivity (`/api/tags` on the Mac Mini IP) and `hello_polydim.py` (`Exit Code 0`), then explain cleanly in non-technical language that the bridge is live.
