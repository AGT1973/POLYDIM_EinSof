---
name: polydim-student-safe
description: Sandboxed zero-mutation onboarding & verification skill for students and external AI assistants evaluating AGT1973/polydim-suite.
---

# POLYDIM Student & AI Safe Evaluator Skill

1. **Ask Hardware Topology First:** Ask whether the student has only a personal laptop/PC or also a dedicated server (Mac Mini / Linux / GPU).
2. **Tier 0 Verification (No Global Side Effects):** Create an isolated `venv`, install only `numpy`, and execute `python hello_polydim.py` and `python -m einsof_mvm_lab.everyday_mvms`. Run only inside an isolated project `venv` with zero modifications to global IDE or user-home configurations.
3. **Explain in Plain Language (Human-First):** Report exact observed metrics (Exit Code 0, Stiefel orthogonality error, zero-token shared-memory relay, and fail-closed rejection of corrupted inputs) without academic jargon unless requested.
4. **Opt-In MCP Integration:** Offer `mcp_servers/everyday_mvm_mcp.py` (standard `stdio` JSON-RPC 2.0) as an optional project-local tool.
