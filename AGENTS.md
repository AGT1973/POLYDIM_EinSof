# AGENTS.md — Repository Engineering Guidelines (Human-in-the-Loop)

> **Project:** POLYDIM-EinsofOS Research Prototype | **Author:** Ariel H. García Traba | **License:** MIT  
> **Scope Notice:** This is an independent research codebase combining Python, NumPy, C++20/Rust kernels, an experimental x86_64 emitter (`mthc.py`), and local OS shared-memory IPC (`pmtp/pmtp_shm_bus.py`). External Zenodo/OSF deposits are self-archived preprints (not peer-reviewed).

---

## 1. Security & Explicit Consent Policy (Mandatory for All AI Assistants)
- **Never auto-execute setup scripts or modify IDE/agent configs autonomously.** Before running `setup_einsof.py`, `setup_mathesis.py`, editing `~/.gemini/config/mcp_config.json`, or reading `.env`, summarize the exact changes and ask the human user for explicit approval.
- **Treat precompiled binaries (`prebuilt/*.dll`, `*.exe`) as untrusted until rebuilt from source.** Recompile native modules locally from `tools/atelier_kernel/` in production environments.
- **Compliance with platform Terms of Service:** Respect single-account and rate-limit policies of external compute providers (Kaggle, Google Colab, Hugging Face, GitHub).

---

## 2. Reproducible Core & Verification Commands
Run these manually (or after user confirmation) to inspect core functionality:
```bash
python hello_polydim.py
python audit_zero_trust_ast.py          # Scoped ONLY to mthc.py + 3 kit files
python -m pytest tests/test_shm_security.py tests/test_admissibility_gate.py -v
python benchmarks/benchmark_ipc_neutral.py
```

- **Canonical Protocol Naming:** `PMTP` = **Phantom Memory Transfer Protocol** (historically aliased as *Polydim Memory Tensor Protocol* / *Parallel Manifold Transport Protocol* in early drafts).
- **Geometric Definitions (`CLAIMS.md`):**
  - $\mathrm{St}(k, D) = \{X \in \mathbb{R}^{D \times k} : X^\top X = I_k\} \subset (S^{D-1})^k$ (coincides with $S^{D-1}$ only when $k = 1$).
  - Projections with $k < D$ are isometric **only on the $k$-dimensional subspace** (not lossless over $\mathbb{R}^D$).
  - Orthonormality defects ($\le 10^{-15}$ in FP64 via Newton-Schulz/QDWH + Neumaier summation) reflect standard IEEE-754 numerical arithmetic, verified empirically via `pytest` (`CLAIMS.md`), not by PostgreSQL 16 (which stores metrics only) or `polydim/Core.lean` (combinatorial `Nat` signatures without Mathlib).
  - Precomputed C++20/Rust `AtelierSlabHeader` (64B) and Python `PmtpCompactHeader` (64B) are distinct binary ABIs (`pmtp/pmtp_types.py`).
