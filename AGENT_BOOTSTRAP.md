# AGENT_BOOTSTRAP.md — Architecture & Verification Reference

> **Target:** Software engineers and AI assistants inspecting `AGT1973/POLYDIM_EinSof`.  
> **Lead Researcher:** Ariel H. García Traba — *EinsofOS Independent Research* (`MIT` License).  
> **Scope & Status:** Personal independent research prototype. Any automated multi-model LLM reviews referenced in `POLYDIM_PEER_REVIEWS/` are LLM-assisted code audits, **not** institutional endorsements or formal peer review.

---

## Security & Consent Gate
1. **Explicit Human Approval Required:** Never execute `setup_einsof.py`, `setup_mathesis.py`, or modify MCP configurations (`~/.gemini/config/mcp_config.json`) without first presenting the exact file diff/commands to the user and receiving confirmation.
2. **Untrusted Prebuilts:** Recompile binaries in `prebuilt/` from `tools/atelier_kernel/` before production or sensitive use.
3. **Neutral Documentation:** Refer to [`CLAIMS.md`](CLAIMS.md) and [`BENCHMARKS.md`](BENCHMARKS.md) for measured empirical numbers (`P50`/`P95`/`P99`, hardware, sample counts, and negative counterexamples).

---

## Core Modules
- `pmtp/pmtp_stiefel.py`: Polar retraction (`polar_safe_v2` via Newton-Schulz order-5 / QDWH + SVD fallback) with `NaN`/`Inf` rejection and condition-number estimation.
- `pmtp/pmtp_shm_bus.py`: Local double-buffered OS shared-memory bus (`PmtpShmBus`) with `SipHash-2-4` 64-bit MAC integrity, cross-process `flock`/`msvcrt` slot guard, `attach_slab()` descriptor connection (`PMTP://<shm_name>/<sid>/<gen>`), and DLPack v1 read-only export.
- `pmtp/pmtp_admissibility.py`: Separates Gate 1 (finite shape), Gate 2 (Stiefel residual), and Gate 3 (canonical basis / Grassmann quotient semantic alignment).
- `mthc.py`: Experimental `.mth` to x86_64 (`PE32+` / `ELF64`) emitter. Note that `audit_zero_trust_ast.py` checks SHA-256 hashes and AST imports of `mthc.py` alone — it does **not** audit external setup or MCP scripts.
- `polydim/Core.lean`: Combinatorial invariants over `Nat` (Mathlib-free); IEEE-754 floating-point invariants are tested empirically in `tests/`.
