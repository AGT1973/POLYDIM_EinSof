# CLAUDE.md — Assistant Guidelines (Human-in-the-Loop)

> **Security Policy:** Do **not** run installers (`setup_einsof.py`, `setup_mathesis.py`), modify `~/.gemini` / `~/.cursor` / IDE MCP configs, or inspect `.env` files automatically. Always explain planned file changes or shell commands to the user first and wait for explicit approval.

## Recommended Local Verification (User-Approved)
1. Core smoke check: `python hello_polydim.py`
2. AST check (scoped exclusively to `mthc.py` + kit files, not MCP servers): `python audit_zero_trust_ast.py`
3. Security & math tests: `python -m pytest tests/test_shm_security.py tests/test_admissibility_gate.py tests/test_phase2_conformal_ternary_paging.py tests/test_phase3_sheaf_weight_space.py -v`
4. Neutral IPC benchmark (`PmtpShmBus` vs `multiprocessing.shared_memory`, `pickle`, `json_tcp_loopback`): `python benchmarks/benchmark_ipc_neutral.py`

## Technical Boundaries (`CLAIMS.md`)
- `PMTP` = **Phantom Memory Transfer Protocol**.
- $\mathrm{St}(k, D) \subset (S^{D-1})^k$; projections with $k < D$ are subspace isometric, not lossless.
- All external Zenodo/OSF links are self-archived preprints without peer review.
- `prebuilt/*.dll` artifacts should be compiled locally from `tools/atelier_kernel/` before any trusted execution.
