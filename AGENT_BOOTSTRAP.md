# AGENT_BOOTSTRAP.md — Architecture & Verification Reference

> **Canonical Entry & Contract:** Read [`README.md`](README.md) (human+AI entry) and [`ENTRY_CONTRACT.yaml`](ENTRY_CONTRACT.yaml) (canonical LF hashes, URLs, and allowlisted Tier 0/1/2 commands).  
> **Lead Researcher:** Ariel H. García Traba — *EinsofOS Independent Research* (`MIT` License).  
> **Scope & Status:** Independent research prototype (not peer-reviewed). LLM-assisted audits in `POLYDIM_PEER_REVIEWS/` are not institutional endorsements.

---

## Security & Consent Gate
1. **Tier 0 First:** Run read-only verification in an isolated `venv` (`hello_polydim.py`, `einsof_mvm_lab.everyday_mvms --self-test`, `audit_zero_trust_ast.py`) as specified in [`README_FIRST_4_AI.md`](README_FIRST_4_AI.md).
2. **Explicit Human Approval Required for Tier 1/2:** Never execute `setup_einsof.py`, `setup_mathesis.py`, or modify MCP configurations (`~/.gemini/config/mcp_config.json`) without first presenting the hardware topology question (PC vs Server), exact file diff/commands, and receiving confirmation.
3. **Safe Archive Unpacking:** Use `pmtp/safe_zip.py` (`safe_extract_zip`) for any ZIP acquisition so SHA-256 is verified on the open file handle before writing and traversal/symlinks/reparse points/ADS are rejected.
4. **Untrusted Prebuilts & Neutral Metrics:** Recompile `prebuilt/` from `tools/atelier_kernel/` for sensitive workloads; refer to [`CLAIMS.md`](CLAIMS.md) and [`BENCHMARKS.md`](BENCHMARKS.md) for measured empirical numbers (`P50`/`P95`/`P99`, hardware, sample counts, and negative counterexamples).

---

## Core Modules
- `pmtp/pmtp_stiefel.py`: Polar retraction (`polar_safe_v2` via Newton–Schulz order-5 / QDWH + SVD fallback) with `NaN`/`Inf` rejection and condition-number estimation.
- `mthc.py`: Experimental `.mth` to x86_64 (`PE32+` / `ELF64`) emitter.
- `audit_zero_trust_ast.py`: Two-Tier AST Zero-Trust lattice covering **100% of active Python across Pieces 1–11** — **Tier-0 Air-Gapped Core** (`5` core modules: `0` network, `0` subprocess, `0` dynamic code) and **Tier-1 Capability-Bounded Perimeter** (`124` active files incl. `6` MCP servers, `24` `tools/*.py`, and `setup_einsof.py`), plus full `MANIFEST.json` LF SHA-256 verification (`151/151`).
- `pmtp/pmtp_shm_bus.py`: Local double-buffered OS shared-memory bus (`PmtpShmBus`) with `SipHash-2-4` 64-bit MAC integrity, binary CRC32 reader lease slots (`flock`/`msvcrt`), single-handle TOCTOU-free PID liveness (`WaitForSingleObject` + `GetProcessTimes` `CreationTime`/`ExitTime` on Win32; `/proc/<pid>/stat` on Linux; UTC `/bin/ps lstart` on Darwin), `attach_slab()` (`PMTP://<shm_name>/<sid>/<gen>`), and DLPack v1 read-only export.
- `pmtp/pmtp_admissibility.py`: Separates Gate 1 (finite shape), Gate 2 (Stiefel residual + Björck–Golub CGS2 dual-branch Grassmann distance), and Gate 3 (cross-covariance SVD + held-out OOF permutation-null test + chiral degeneracy block).
- `setup_einsof.py` / `setup_mathesis.py`: Fail-closed installers (`--offline`, `ProxyHandler({})`, no 3xx redirects, `PATHEXT` resolution excluding `.` CWD on Windows, cp1252-safe output, `-O` `RuntimeError` guards).
- `tools/setup_pgvector_graphrag.py` / `tools/kag_graphrag_latent_enricher.py` / `tools/hybrid_bm25_rrf.py`: PG16 `SAVEPOINT` atomic transactions, `ESCAPE`, real embedder enforcement, Neumaier `max_abs` scaling, `isfinite` + `doc_id` RRF tie-break, cut-locus geodesic handling, and anti-Base64 `VARCHAR(512)` guards.
- `polydim/Core.lean`: Combinatorial invariants over `Nat` (Mathlib-free); IEEE-754 floating-point invariants are tested empirically in `tests/`.
