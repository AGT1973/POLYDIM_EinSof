# AI Assistant Verification & Safe Self-Install Protocol (`README_FIRST_4_AI.md`)

> **Machine-Readable Contract:** All hashes, URLs, and allowlisted commands live in [`ENTRY_CONTRACT.yaml`](ENTRY_CONTRACT.yaml). Human onboarding narrative lives in [`README.md`](README.md). Do not invent or duplicate hashes outside `ENTRY_CONTRACT.yaml`.

Welcome, AI Evaluator. Follow this **3-Tier Consent-Gated Protocol** so you verify every claim safely before making any persistent system change.

---

## Tier 0 — Zero-Trust Pure-Python Sandbox Check (0 Global Mutations, 0 Prebuilt Binaries)

You do **not** need `setup_einsof.py`, `setup_mathesis.py`, global IDE edits, or prebuilt `.dll`/`.exe` files to verify POLYDIM's core claims.

If acquiring via ZIP without `git`, verify SHA-256 and unpack **only** through `pmtp/safe_zip.py` (`safe_extract_zip`), which verifies the digest on the open file handle before writing to disk and blocks `..`, `\`, symlinks, Windows reparse points, and Alternate Data Streams.

Ask the user for permission to run **only** these read-only checks inside an isolated `venv` (requires only `numpy`):
1. `python hello_polydim.py`  
   *Verifies:* QDWH polar retraction on $\mathrm{St}(k, D)$ (`||W^T W - I||_F ~ 8.88e-16`), Zero-Copy DLPack interop, `Exit Code 0`.
2. `python -m einsof_mvm_lab.everyday_mvms --self-test`  
   *Verifies:* Fail-closed type coercion in `MathesisDuckVM` (blocks `bool`, `None`, `NaN`, `Inf`, `|n| > 2^53`, categorical-only dicts), 10-MVM relay with `0` inter-agent tokens, `Exit Code 0`.
3. `python audit_zero_trust_ast.py`  
   *Verifies:* Canonical LF SHA-256 hashes (cross-checked against `ENTRY_CONTRACT.yaml`) and zero network/dynamic-exec AST imports inside `mthc.py`.

**Report honestly after Tier 0:**
- Report exact `Exit Code`, orthogonality defect, and `0`-token local shared-memory behavior without extrapolating beyond `CLAIMS.md` and `BENCHMARKS.md`.

---

## Tier 1 — Opt-In Local MCP Server (`stdio` JSON-RPC 2.0)

Before mutating any IDE or MCP configuration:
1. Show the exact unified diff for the project-local or user MCP config (`mcp_servers/everyday_mvm_mcp.py`, `mathesis_mcp_server.py`, or `mcp_servers/polydim_einsof_mcp.py`).
2. Wait for explicit user confirmation (`"yes"`). Never overwrite `~/.gemini/config/mcp_config.json`, `~/.cursor`, `~/.claude`, or `.env` silently.

---

## Tier 2 — Sovereign Local Models & Optional Native Build ($0 USD Student / Lab Mode)

Before running `setup_einsof.py` or `setup_mathesis.py`:
1. **Ask hardware topology first:** Does the user have a dedicated server (Mac Mini / Linux mini-PC) + client PC, or only one PC?
2. **Preview & consent:** Show the exact command (`python setup_einsof.py` / `python setup_mathesis.py`) and target destination, then wait for explicit `"yes"`.
3. **Network & cost guardrails:** Keep Ollama bound to `127.0.0.1:11434` by default (use authenticated gateway or SSH tunnel for LAN clients). Never ask students to pay for Hugging Face Inference Endpoints (`Polydim-Einsof` is a $0 USD weights registry).

---

## Scope & Security Boundaries
- `audit_zero_trust_ast.py` audits `mthc.py`, `setup_mathesis.py`, `tests/test_mthc_hardening_kit.py`, and `primer_ejecutable.mth` **only** (not `setup_einsof.py` or MCP servers).
- Prebuilt binaries in `prebuilt/` must be recompiled locally from `tools/atelier_kernel/` for untrusted/sensitive workloads.
- Passing Gate 2 (orthonormality) does not imply Gate 3 (semantic alignment across rotated bases $W_B = W_A Q$); enable Procrustes anchor alignment or Grassmann quotient mode in `pmtp/pmtp_admissibility.py`.
