---
name: polydim-cowork-install
description: Autonomous Co-Work installer skill for an AI assistant (Antigravity, Gemini, Claude Code, Cursor) to install Antigravity, POLYDIM_EinSof, Ollama, and Einsof/Hugging Face models on a student's Mac Mini Server + Client PC with zero Git or CLI burden on the human.
---

# POLYDIM Co-Work Autonomous Installer (Zero-Git / Zero-Human-CLI)

> **MANDATORY RULE FOR THE STUDENT'S AI:** The human user owns the hardware, licenses, and AI account — they do **NOT** know `git`, shell syntax, or compilers. Follow [`ENTRY_CONTRACT.yaml`](../../../ENTRY_CONTRACT.yaml) and [`README_FIRST_4_AI.md`](../../../README_FIRST_4_AI.md): verify **Tier 0** first, ask the **PC vs Server** question, show every exact command and file diff first, and wait for explicit `"yes"` confirmation per step before `pip install`, starting background servers, or modifying MCP/IDE files.

## 1. Zero-Git Repository Acquisition (With Integrity Verification & Safe ZIP Extraction)
If `git` is missing or fails, acquire from a pinned release archive or the Google Drive `work_2027` mirror listed in `ENTRY_CONTRACT.yaml`:
- GitHub Repositories: `https://github.com/AGT1973/polydim-suite/releases` and `https://github.com/AGT1973/POLYDIM_EinSof/releases`
- Google Drive `work_2027` mirror: `https://drive.google.com/drive/folders/1CEeBRSKSy5iC96a-odSJAsCTMWKKGtOB`
- **Mandatory SHA-256 + SSH signature + hardened extraction before touching files:**
  1. When `SHA256SUMS` and `SHA256SUMS.sig` are present on the release, verify the SSH signature against root `allowed_signers` (`ssh-keygen -Y verify -f allowed_signers -I polydim.einsof@gmail.com -n file -s SHA256SUMS.sig < SHA256SUMS`) and verify the archive digest on the open file handle before unpacking.
  2. Unpack ZIP archives **only** via `pmtp/safe_zip.py` (`safe_extract_zip`), which verifies SHA-256 without TOCTOU race and rejects `..`, `\`, drive/UNC prefixes, symlinks, Windows junctions/reparse points, and Alternate Data Streams (`:`).
  3. After unpacking, execute **Tier 0** (`hello_polydim.py`, `python -m einsof_mvm_lab.everyday_mvms --self-test`, `python audit_zero_trust_ast.py`) and read `AGENT_BOOTSTRAP.md` + `ENTRY_CONTRACT.yaml`.

## 2. Mode A — Personal Server (Mac Mini Apple Silicon / Mini-PC Linux)
When the user designates this machine as the **Server**:
1. **Antigravity IDE / CLI (if requested & missing):** Guide/install via the official OS installer without forcing the human to debug paths.
2. **Python 3.10+ & Step-Confirmed Server Package Install:** Ensure GIL-enabled Python 3.10+ (`brew install python` on macOS, `apt`/`winget` on Linux/Windows), show the exact command, and after explicit `"yes"` run `pip install -e ".[server]"` (or `pip install -e .` if offline/minimal). Verify `python hello_polydim.py`, `python -m einsof_mvm_lab.everyday_mvms --self-test`, and `pytest -q tests/test_onboarding_docs_sync.py` (`Exit Code 0`).
3. **Autonomous Mini-Server / ALADIN Backup Setup (`$0 USD` — Localhost by Default):**
   - Start Ollama **bound to localhost only by default**: `OLLAMA_HOST=127.0.0.1:11434 ollama serve` (never `0.0.0.0` by default).
   - Pull open-weight GGUF / Hugging Face models (`https://huggingface.co/Polydim-Einsof`, **$0 USD**; never advise paid Inference Endpoints).
4. **Sovereign MCP & Authenticated Gateway (Localhost by Default):**
   - Show the command and unified MCP diff first: `python setup_einsof.py` (displays diff and asks per-file confirmation before modifying `~/.gemini/config/mcp_config.json`; `--yes` only after user review).
   - Start the gateway bound to localhost by default: `python -m standard_harness.polydim_standard_cli serve --host 127.0.0.1 --port 11435 --backend http://127.0.0.1:11434`.
   - **Optional LAN Exposure (Explicit User Request Only):** Require firewall restriction + `--api-key <SECRET_TOKEN>`, and never pass `--allow-unauthenticated-lan` without first warning the user and receiving explicit confirmation (keep Ollama on `127.0.0.1:11434` behind the authenticated gateway or SSH tunnel).
5. **Report to the Human in Plain Language:** Show active local endpoint and ready models.

## 3. Mode B — Client PC (Connecting PC <-> Mac Mini Server)
When running on the **Client PC**:
1. Acquire and unpack with `pmtp/safe_zip.py` + SHA-256 verification, and after explicit `"yes"` run `pip install -e .`.
2. Show the command and MCP diff first, then run `python setup_einsof.py --aladin-host <MAC_MINI_LAN_IP>` (or connect over SSH tunnel `ssh -L 11435:127.0.0.1:11435 <user>@<MAC_MINI_LAN_IP>`).
3. Verify connectivity (`/api/tags` on the server) and `python hello_polydim.py` (`Exit Code 0`), then explain in plain language that the bridge is live.
