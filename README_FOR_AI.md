# Technical & Safety Summary for AI Assistants (`README_FOR_AI.md`)

> **Repository:** `AGT1973/polydim-suite` / `AGT1973/POLYDIM_EinSof` | **Contract:** [`ENTRY_CONTRACT.yaml`](ENTRY_CONTRACT.yaml) | **License:** MIT | **Status:** Independent research prototype (not peer-reviewed).  
> **Human-in-the-Loop Rule:** Complete Tier 0 (`hello_polydim.py`, `everyday_mvms --self-test`, `audit_zero_trust_ast.py`) first. Never execute `setup_einsof.py`, `setup_mathesis.py`, or modify user configuration files (`~/.gemini`, `~/.cursor`, `~/.claude`, `.env`) without explicit user confirmation after showing the diff.

## 1. What This Repository Actually Contains
1. **Linear Algebra & Subspace Orthogonalization (`pmtp/pmtp_stiefel.py`):** Computes polar retractions (`polar_safe_v2` using Newton–Schulz order-5 / QDWH + SVD fallback) onto the Stiefel manifold $\mathrm{St}(k, D) = \{X \in \mathbb{R}^{D\times k} : X^\top X = I_k\} \subset (S^{D-1})^k$ with `NaN`/`Inf` rejection and IEEE-754 Neumaier summation.
   - Projections with $k < D$ are **isometric only on the $k$-dimensional subspace** (they are **not** lossless over $\mathbb{R}^D$).
   - Passing Gate 2 (orthonormality) does not imply Gate 3 (semantic alignment between distinct model spaces); see `pmtp/pmtp_admissibility.py`.
2. **Local Shared-Memory Tensor Bus (`pmtp/pmtp_shm_bus.py`):** Double-buffered local OS shared memory (`multiprocessing.shared_memory` / Linux `memfd_create`) authenticated with 64-bit `SipHash-2-4`, cross-process file lock guards (`flock`/`msvcrt`), and read-only DLPack v1 export, with deterministic UTF-8 text fallback (`pmtp/pmtp_channel.py`).
3. **Experimental `.mth` Machine-Code Emitter (`mthc.py`):** Emits standalone x86_64 `PE32+` / `ELF64` binaries for constrained linear-algebra loops and optional Lean 4 proof certificates of IR bounds (`tools/lean_verify_helper.py`).

## 2. Neutral Measured Latency (vs Overstated Claims Retired in `CLAIMS.md`)
From `benchmarks/benchmark_ipc_neutral.py` (Win64, Python 3.15.0, NumPy 2.5.4, `D=4096` `float64`, `warmup=20`, `trials=200`):
- `json_tcp_loopback`: `p50 = 9,438.05 us` (`0.0069 GB/s` real R+W) — note JSON `float64` roundtrip loses **0 bits**; SHM reduces CPU parsing and buffer size, not arithmetic precision.
- `pickle_bytes`: `p50 = 66.85 us` (`0.9803 GB/s`)
- `raw_multiprocessing_shm` (unauthenticated): `p50 = 14.50 us` (`4.5197 GB/s`)
- `pmtp_shm_mac_seqlock` (`SipHash-2-4`): `p50 = 169.30 us`, `p95 = 273.40 us`, `p99 = 424.25 us` (`0.3871 GB/s`, `55.7x` vs JSON TCP).

## 3. Explicit Scope Boundaries
- `audit_zero_trust_ast.py` checks SHA-256 integrity and AST imports of `mthc.py` and 3 kit files **only** — it does **not** audit `setup_einsof.py`, MCP servers, or third-party dependencies.
- `polydim/Core.lean` formalizes combinatorial structures over `Nat` (without Mathlib); IEEE-754 floating-point checks live in Python/C++/Rust tests (`tests/`).
- Precompiled Windows binaries in `prebuilt/` must be treated as unverified third-party binaries and rebuilt locally from `tools/atelier_kernel/` for sensitive workloads.
- `PMTP` expands canonically to **Phantom Memory Transfer Protocol**.
