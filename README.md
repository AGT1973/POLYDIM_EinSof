# POLYDIM Core (`polydim-suite`) — Zero-Copy Tensor IPC & Deterministic Fail-Closed Math VM for AI Agents

**Stop paying 10x–50x token overhead serializing matrices, tables, and embeddings into 1D JSON.**  
POLYDIM gives AI agents (Claude, Gemini, GPT, Ollama, or local micro-models) three lightweight, verifiable primitives:

1. **Shared-Memory IPC (`PMTP` / `PmtpShmBus`) — True Zero-Copy DLPack vs Verified Private Snapshot:** Pass NumPy/DLPack tensors via `read_dlpack` / `PmtpLeasedArray.__dlpack__` (**zero-copy** under active lease + SipHash-2-4 MAC-64 verification on release) or `read_snapshot_private_verified` (explicit TOCTOU-safe `.copy()` under seqlock + MAC-64) at **0 tokens** and sub-millisecond latency via `mmap` (plus HMAC-BLAKE2s capability tokens in MCP servers, or compact 258-token `Helena` carriers across remote 1D APIs, cutting payload tokens by **93%–98%**).
2. **Orthogonal Stability (`St(k, D)` Polar Retraction):** Prevents floating-point norm explosion and rank collapse in multi-step agent pipelines (`||W^T W - I_k||_F ~ 1e-15` in FP64).
3. **Fail-Closed Numeric Boundary (`MathesisDuckVM` + `MVM`):** Rejects `bool`, `None`, `NaN`, `Inf`, `|n| > 2^53`, ragged lists, and categorical-only payloads before execution, isolating label strings in a separate `label_sideband`.

---

## 15-Second Sandboxed Verification (Zero System Changes, Pure Python + NumPy)

Verify every claim locally in an isolated virtual environment before touching any IDE or MCP config:

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate  |  Linux/macOS: source .venv/bin/activate
pip install numpy
python hello_polydim.py
```

Expected verified output (`Exit Code 0`):
- `Solver=ACCEPTED_QDWH_POLAR`
- Orthogonality defect `||W^T W - I|| ~ 8.88e-16`
- `DLPack=ZeroCopy`

Run the fail-closed MVM boundary self-test (10 micro-models/specs, 0 inter-MVM tokens):

```bash
python -m einsof_mvm_lab.everyday_mvms
```

---

## Why Use POLYDIM Instead of Raw JSON?

| Mechanism | 4096-dim FP64 Vector Transfer | Drift Control | Boundary Safety |
| :--- | :--- | :--- | :--- |
| **Raw JSON 1D Array** | ~12,685 tokens / transfer | Unbounded Euclidean drift | Silent `bool`/`NaN` coercion bugs |
| **POLYDIM `Helena` Carrier (Remote API)** | ~258 tokens (-97.97%) | Stiefel Polar Retraction Order 4 | Strict type & finite-range checks |
| **POLYDIM `PmtpShmBus` (Local IPC)** | **0 tokens** (sub-ms `mmap`) | Machine-precision `St(k, D)` | Capability `slab_token` + TTL leases |

---

## Safe MCP Integration (Opt-In Only)

POLYDIM exposes standard `stdio` JSON-RPC 2.0 MCP servers without mutating global IDE settings unless you explicitly register them:
- `mcp_servers/everyday_mvm_mcp.py` — `mvm_ingest_md`, `mvm_ingest_json`, `mvm_duck_eval_mth`, `mvm_relay_slab`, `mvm_list_specs`
- `mathesis_mcp_server.py` — `stiefel_project_and_verify`, `lindblad_trex_inversion`, `compile_and_run_mathesis`, `pmtp_mcp_peer_exchange`

See [`README_FIRST_4_AI.md`](README_FIRST_4_AI.md) for the 3-tier sandboxed verification protocol for AI assistants and [`INSTALL_AND_COMPILE.md`](INSTALL_AND_COMPILE.md) for optional native C++/Rust builds.

---

## Architecture & Research Provenance

- **Author:** Ariel H. García Traba ([ORCID 0009-0001-2787-6067](https://orcid.org/0009-0001-2787-6067)) — MIT License.
- **Core Modules:** `src/pmtp_stiefel.py`, `pmtp/pmtp_shm_bus.py`, `pmtp/pmtp_admissibility.py`, `einsof_mvm_lab/mathesis_duck_vm.py`, `einsof_mvm_lab/everyday_mvms.py`, `mthc.py`.
- **Research Monographs & Preprints:** Self-archived preprints and thesis documentation are cataloged in `llms.txt` and `CLAIMS.md` with explicit empirical boundaries (independent research preprints, not institutional peer-reviewed endorsements):
  - **Preprint #1 (Figshare Crossref DOI):** *Dimension Is All You Need: Eliminating the 1D Serialization Bottleneck via Native Manifold Computing on the Stiefel Manifold* — [doi:10.6084/m9.figshare.35306584](https://doi.org/10.6084/m9.figshare.35306584) (`CC BY 4.0`).
  - **Preprint #2 (Figshare Crossref DOI):** *Three-Level Admissibility Gating in Distributed Micro-Vector Communication: Unifying St(k,D) Geometry, Gauge Resolution, and Zero-Copy Shared Memory* — [doi:10.6084/m9.figshare.35306593](https://doi.org/10.6084/m9.figshare.35306593) (`CC BY 4.0`).
