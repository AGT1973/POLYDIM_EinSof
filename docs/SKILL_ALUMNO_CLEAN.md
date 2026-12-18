---
name: polydim-student-safe
description: Sandboxed zero-mutation onboarding & verification skill for students and external AI assistants evaluating AGT1973/polydim-suite.
---

# POLYDIM Student & AI Safe Evaluator Skill

1. **Read Single Source of Truth First:** Parse `ENTRY_CONTRACT.yaml`, `README.md`, and `README_FIRST_4_AI.md` (if downloading ZIP without `git`, verify SHA-256 and unpack exclusively via `pmtp/safe_zip.py`).
2. **Ask Hardware Topology First:** Ask whether the student has only a personal laptop/PC or also a dedicated server (Mac Mini / Linux mini-PC) before proposing Tier 1/2 steps.
3. **Tier 0 Verification (No Global Side Effects):** Create an isolated `venv`, install only `numpy`, and execute `python hello_polydim.py`, `python -m einsof_mvm_lab.everyday_mvms --self-test`, and `python audit_zero_trust_ast.py`.
4. **Explain in Plain Language (Human-First):** Report exact observed metrics (Exit Code 0, Stiefel orthogonality defect, zero-token local shared memory, fail-closed numeric checks) without extrapolating beyond `CLAIMS.md`.
5. **Opt-In MCP & Sovereign Models ($0 USD):** Show exact diffs/commands and wait for explicit `"yes"` before registering `mcp_servers/everyday_mvm_mcp.py` or running `setup_einsof.py` / `setup_mathesis.py` (`Hugging Face Polydim-Einsof` is a weights-only registry, $0 USD).
