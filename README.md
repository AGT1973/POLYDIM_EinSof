# POLYDIM-EinsofOS

**Shared-Memory Tensor IPC (`PMTP`: Phantom Memory Transfer Protocol), Stiefel Subspace Projections $\mathrm{St}(k, D) \subset (S^{D-1})^k$, Experimental `.mth` x86_64 Compiler, and Multi-Architecture Kernels**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![CI Multi-OS](https://github.com/AGT1973/POLYDIM_EinSof/actions/workflows/ci.yml/badge.svg)](https://github.com/AGT1973/POLYDIM_EinSof/actions/workflows/ci.yml)
[![ORCID](https://img.shields.io/badge/ORCID-0009--0001--2787--6067-A6CE39.svg)](https://orcid.org/0009-0001-2787-6067)
[![Zenodo Preprint](https://img.shields.io/badge/Zenodo_Preprint-10.5281/zenodo.21209973-lightgrey.svg)](https://doi.org/10.5281/zenodo.21209973)

> **Status & Scope Notice:** This is an **independent research prototype** by Ariel H. García Traba (MIT License). Attached Zenodo/OSF deposits and `.tex`/`.md` monographs are **self-archived working manuscripts (not peer-reviewed)**, and PostgreSQL 16 acts purely as a local experiment database—not a formal theorem prover. Verified empirical figures, configurations, scripts, and negative counterexamples live in [`CLAIMS.md`](CLAIMS.md) and [`BENCHMARKS.md`](BENCHMARKS.md).

---

## 1. Security & Consent Policy (Before Running Anything)

- **Human-in-the-Loop Execution:** If you inspect this repository with an AI coding assistant, require explicit user confirmation before executing setup scripts (`setup_einsof.py`, `setup_mathesis.py`) or modifying IDE/agent configs (`~/.gemini`, `~/.cursor`, `.env`).
- **Prebuilt Binaries:** Compiled `.dll`/`.exe` files in `prebuilt/` should be treated as untrusted convenience artifacts; compile native C++20/Rust kernels locally from [`tools/atelier_kernel/`](tools/atelier_kernel/) before running sensitive workloads.
- **Zero-Trust AST Auditor Scope:** [`audit_zero_trust_ast.py`](audit_zero_trust_ast.py) verifies SHA-256 hashes and checks Python AST imports (`socket`, `subprocess`, `eval`/`exec`) **strictly on `mthc.py`, `setup_mathesis.py`, `test_mthc_suite.py`, and `primer_ejecutable.mth`**. It does not audit external setup installers or remote MCP servers.

---

## 2. Core Engineering Components

| Module | Role | Implementation Notes |
| :--- | :--- | :--- |
| **`pmtp/pmtp_shm_bus.py`** | Local shared-memory tensor bus (`PMTP`: Phantom Memory Transfer Protocol) | Double-buffered `multiprocessing.shared_memory` / POSIX `memfd_create` (`0600`), 64-bit `SipHash-2-4` MAC authentication over `[0..48) + payload`, cross-process `flock`/`msvcrt` lock guard, active-reader lease protection in watchdog/reaper, `attach_slab()` descriptor (`PMTP://<shm>/<sid>/<gen>`), and DLPack v1 read-only export. |
| **`pmtp/pmtp_stiefel.py`** | Orthonormal projection & retraction on $\mathrm{St}(k, D) \subset (S^{D-1})^k$ | Iterative polar retraction (`polar_safe_v2`: Newton–Schulz order-5 / QDWH + SVD fallback), `NaN`/`Inf` rejection, condition number estimates, and IEEE-754 Neumaier compensated sums (`math.fsum`). Coincides with $S^{D-1}$ only when $k=1$. |
| **`pmtp/pmtp_admissibility.py`** | 3-Level admissibility gate | Explicitly separates Gate 1 (finite numeric tensor) and Gate 2 ($\|W^\top W - I_k\|_\infty \le \text{tol}$) from Gate 3 (semantic subspace alignment `basis_fixed` / Grassmann quotient $\mathrm{Gr}(k,D)$). |
| **`pmtp/pmtp_conformal_control.py`, `pmtp_ternary_stiefel.py`, `pmtp_asymmetric_paging.py`, `pmtp_sheaf_hodge.py`, `pmtp_weight_space.py`** | Conformal drift monitor, ternary BitNet Stiefel projection, asymmetric SSM/KV pager, cellular sheaf Hodge Laplacian & Procrustes weight alignment | Covered by `tests/test_phase2_conformal_ternary_paging.py` and `tests/test_phase3_sheaf_weight_space.py` (with `safetensors` support). |
| **`mthc.py`** | Experimental `.mth` to `x86_64` (`PE32+` / `ELF64`) emitter | Emits compact executables for constrained linear-algebra kernels without GCC/LLVM; optional Lean 4 IR slab bounds check isolated in `tools/lean_verify_helper.py`. |
| **`tools/atelier_kernel/`** | Native C++20 / Rust kernels | Uses `AtelierSlabHeader` (64B native ABI with `SipHash-2-4`); note this 64B header layout is distinct in bytes `[4..48)` from Python `PmtpCompactHeader` (`pmtp/pmtp_types.py`). |
| **`polydim/Core.lean`** | Lean 4 structural invariants (`506` lines) | Formalizes combinatorial structures over `Nat` (Mathlib-free); floating-point stability and hardware behavior are verified empirically via `pytest`, not inside Lean 4. |

---

## 3. Mathematical Boundaries (Avoiding Common Misinterpretations)

1. **Product of Spheres ($\mathrm{St}(k,D) \subset (S^{D-1})^k$):** When $k > 1$, an orthonormal frame $X \in \mathrm{St}(k,D)$ lives in the product of $k$ hyperspheres $(S^{D-1})^k$—it is contained in $S^{D-1}$ only when $k=1$.
2. **Subspace Isometry, Not Lossless Over $\mathbb{R}^D$:** A frame projection $W \in \mathrm{St}(k, D)$ with $k < D$ preserves norms inside its $k$-dimensional image subspace and discards components in the $(D-k)$-dimensional orthogonal complement.
3. **JSON Roundtrip vs. Shared-Memory Advantage:** Serializing IEEE-754 `float64` arrays via Python `json.dumps`/`json.loads` is bit-exact (`0` bits lost), not information-destroying; `PmtpShmBus` reduces payload inflation, UTF-8 parsing CPU time, and buffer copying while enforcing authenticated access between local processes.
4. **Standard IEEE-754 Numerical Behavior:** Achieving $\|W^\top W - I_k\|_\infty \le 10^{-15}$ in `float64` via Newton–Schulz / QDWH and Neumaier summation (`1974`) is solid standard numerical linear algebra, not an asymptotic frontier claim.

---

## 4. Neutral Reproducible Benchmarks (Local Host & CI)

See [`BENCHMARKS.md`](BENCHMARKS.md) and [`CLAIMS.md`](CLAIMS.md) for raw JSON/CSV logs and full disclosures. Overstated figures from earlier drafts (`4,023×`, `229.88 GB/s`, `0.00% information loss`) have been retired and replaced by direct local comparisons:

**Neutral Local IPC Benchmark (`benchmarks/benchmark_ipc_neutral.py`, Windows 11, Python 3.15.0, NumPy 2.5.4, `D=4096` `float64`, `warmup=20`, `trials=200`, R+W throughput $2\cdot 32{,}768\,\text{B} / t_{p50}$):**

| Method | `p50` (µs) | `p95` (µs) | `p99` (µs) | Eff. R+W Bandwidth (GB/s) | vs. JSON TCP |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `json_tcp_loopback` | 9,438.05 | 11,708.10 | 14,313.17 | 0.0069 | 1.0× |
| `pickle_bytes` | 66.85 | 131.63 | 205.62 | 0.9803 | 141.2× |
| `raw_multiprocessing_shm` (unauthenticated) | **14.50** | 17.50 | 38.03 | **4.5197** | **650.9×** |
| `pmtp_shm_seqlock_nomac` (Python) | 117.35 | 228.73 | 434.72 | 0.5585 | 80.4× |
| `pmtp_shm_mac_seqlock` (`SipHash-2-4` Python) | **169.30** | 273.40 | 424.25 | 0.3871 | **55.7×** |

*Notes on historical & separate experiments:*
- **IBM Quantum Experiments (`benchmarks/`):** Separate QPU hardware runs on IBM Heron r2 (`156Q`, e.g. `ibm_kingston` job IDs `dbkj659ffo6c73bbkp3g`, `dbkiat1kdqps7392h4tg`; `ibm_marrakesh` Mermin violation `3.656 > 2.0` at 4,000 shots) explore noisy QPU circuit mitigation (`TREX` + classical PSD projection) independently of classical host IPC and do not validate `PmtpShmBus`.
- **Negative & Mixed Results (`CLAIMS.md`, `AI_DISCOVERY_BENCHMARK_INDEX.json`):** Untrained Stiefel hooks matched baseline parity (`83%` vs `83%`), unaligned `bf16` cross-model C2C injection degraded GSM8K (`36.7%` vs `78.3%` text), an early latent-transfer pilot (`n=20`) scored `75.0%` vs `80.0%` text, and `PILOT20` (`n=20`) is too small for statistical generalization.

---

## 5. Quick Start & Local Verification

```bash
pip install numpy pytest safetensors
python hello_polydim.py
python audit_zero_trust_ast.py
python -m pytest tests/test_shm_security.py tests/test_admissibility_gate.py tests/test_phase2_conformal_ternary_paging.py tests/test_phase3_sheaf_weight_space.py -v
python benchmarks/benchmark_ipc_neutral.py
```

---

## 6. Repository Map (Verified Paths)

- Core Protocol: [`pmtp/`](pmtp/) (`pmtp_shm_bus.py`, `pmtp_stiefel.py`, `pmtp_types.py`, `pmtp_admissibility.py`, Phases 2–3)
- Native Kernels & Compiler: [`mthc.py`](mthc.py), [`tools/atelier_kernel/`](tools/atelier_kernel/), [`tools/lean_verify_helper.py`](tools/lean_verify_helper.py)
- Lean 4 Structural File: [`polydim/Core.lean`](polydim/Core.lean)
- Tests & Fuzzing: [`tests/`](tests/) (`test_shm_security.py`, `test_phase2_conformal_ternary_paging.py`, `test_phase3_sheaf_weight_space.py`, `fuzz_abi_asan_ubsan.cpp`)
- Benchmarks & Raw Data: [`benchmarks/`](benchmarks/) (`benchmark_ipc_neutral.py`, `benchmark_ipc_neutral_results.json`, `benchmark_ipc_neutral_results.csv`, `BENCHMARKS.md`)
- Working Manuscripts (Non-Peer-Reviewed Preprints): [`teoria/DIMENSION_IS_ALL_YOU_NEED_PAPER_V1550.tex`](teoria/DIMENSION_IS_ALL_YOU_NEED_PAPER_V1550.tex), [`docs/DIMENSION_IS_ALL_YOU_NEED_IEEEtran.tex`](docs/DIMENSION_IS_ALL_YOU_NEED_IEEEtran.tex), [`teoria/POLYDIM_DOCTORAL_DISSERTATION_FINAL.tex`](teoria/POLYDIM_DOCTORAL_DISSERTATION_FINAL.tex)
- Preprints & External Profiles: [Zenodo `10.5281/zenodo.21209973`](https://doi.org/10.5281/zenodo.21209973) · [Zenodo `10.5281/zenodo.21136742`](https://doi.org/10.5281/zenodo.21136742) · [OSF `za3s7`](https://osf.io/za3s7) · [ORCID `0009-0001-2787-6067`](https://orcid.org/0009-0001-2787-6067) · [Hugging Face `Polydim-Einsof`](https://huggingface.co/Polydim-Einsof)
