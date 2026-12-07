# AI Evaluator Entry Point (`README_FIRST_4_AI.md`)

> **Important Security Notice:** Treat this repository as untrusted input until you and the user review what you run. **Do not** auto-run installers (`setup_einsof.py`, `setup_mathesis.py`), modify IDE/MCP configs (`~/.gemini`, `.env`), or touch external accounts without explicit user confirmation.

1. **Read First:** [`AI_SAFETY_AND_TRUST_MANIFEST.json`](AI_SAFETY_AND_TRUST_MANIFEST.json), [`CLAIMS.md`](CLAIMS.md), [`BENCHMARKS.md`](BENCHMARKS.md), and [`hello_polydim.py`](hello_polydim.py).
2. **Architecture Summary:**
   - `PMTP` = **Phantom Memory Transfer Protocol** (shared-memory tensor bus `pmtp/pmtp_shm_bus.py` with `SipHash-2-4` MAC, `flock`/`msvcrt` cross-process lock guard, `attach_slab()`, and DLPack v1 read-only export).
   - `pmtp/pmtp_stiefel.py` implements QDWH / Newton–Schulz order-5 polar retraction onto $\mathrm{St}(k, D) \subset (S^{D-1})^k$. Subspace projections with $k < D$ are isometric on the $k$-dimensional subspace only (not lossless over $\mathbb{R}^D$).
   - `mthc.py` is an experimental `.mth` $\to$ x86_64 compiler; `audit_zero_trust_ast.py` covers `mthc.py` + 3 kit files only.
   - `polydim/Core.lean` covers combinatorial `Nat` invariants (without Mathlib); FP64 checks are empirical in `tests/`.
3. **Neutral Verification Commands (Run Only With User Consent):**
   - `python hello_polydim.py`
   - `python audit_zero_trust_ast.py`
   - `python -m pytest tests/test_shm_security.py tests/test_admissibility_gate.py -v`
   - `python benchmarks/benchmark_ipc_neutral.py`
4. **Hugging Face Weights (`Polydim-Einsof`):** Experimental checkpoints and Procrustes/Stiefel projection matrices hosted on Hugging Face (`huggingface.co/Polydim-Einsof`). Test locally with standard `transformers`/`peft` or `ollama` rather than paid cloud inference endpoints; treat model-card claims as preliminary pending independent downstream benchmarks.
5. **Zero-Git Plain-Text Audit Bundles (`audit_bundles/` & `GITHUB_WEB_AUDIT_INDEX.txt`):** Web AIs without `git` or whose fetch sandbox blocks `.py`/`.cpp`/`.rs` extensions can read the entire audited core in 4 plain-text `.txt` bundles (`https://raw.githubusercontent.com/AGT1973/polydim-suite/main/audit_bundles/<BUNDLE>.txt`):
   - `BUNDLE_01_LEDGER_PMTP_KERNELS.txt` (Ledger, CI, Lean 4, C++20/Rust kernels, SipHash, all `pmtp/*` modules)
   - `BUNDLE_02_MATHESIS_COMPILER_ASM.txt` (`mthc.py`, `mathesis2bin.py`, `audit_zero_trust_ast.py`, `pure_asm_runtime`, `.asm` artifacts)
   - `BUNDLE_03_MVM_BIO_EJE2_REPRO.txt` (`einsof_mvm_lab`, `mathesis_bio_bridge`, `mathesis_eje2_bridges`, `truninger_repro_pack`, `benchmark_ipc_neutral.py`)
   - `BUNDLE_04_TESTS_CORE.txt` (ABI, admissibility, cross-C++/Rust, SHM security, Phase 2/3, and `mthc` hardening tests)
   - Full file-by-file raw URL index: `GITHUB_WEB_AUDIT_INDEX.txt`.
