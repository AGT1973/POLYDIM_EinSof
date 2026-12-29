# POLYDIM Core (`polydim-suite` / `POLYDIM_EinSof`)

> **Zero-Copy Tensor IPC, Orthogonal Stiefel Projections `St(k, D)`, Fail-Closed Math VM (`MathesisDuckVM`), and $0 USD Local AI Co-Work.**  
> **Canonical Entry Point (Human + AI):** `README.md` + machine-readable [`ENTRY_CONTRACT.yaml`](ENTRY_CONTRACT.yaml)  
> **Author:** Ariel H. García Traba ([ORCID 0009-0001-2787-6067](https://orcid.org/0009-0001-2787-6067)) — `MIT` License — *Independent Research Prototype (not peer-reviewed).*

### 30-Second Dev Quickstart (Pure Python + NumPy)

```bash
git clone https://github.com/AGT1973/POLYDIM_EinSof.git && cd POLYDIM_EinSof
pip install numpy
python hello_polydim.py
```

*(Runs local `PmtpShmBus` zero-copy IPC + `St(k, D)` polar retraction + `MathesisDuckVM` fail-closed checks with zero external servers or API keys. For non-CLI students/users, see Section 4 below.)*

---

## 1. What POLYDIM Is For (¿Para qué sirve?)

When AI agents or Python tools pass tables, embeddings, or numeric matrices by serializing them into 1D JSON text, three problems happen:
1. **Token & Latency Waste:** Serializing a `4096`-dim FP64 vector into JSON costs ~`12,685` text tokens and milliseconds of CPU parsing per hop.
2. **Numerical Drift:** Repeated unnormalized steps blow up or collapse matrix rank.
3. **Silent Numeric Bugs:** Dynamic JSON/Python payloads quietly coerce `bool` (`True`/`False` → `1`/`0`), leak `NaN`/`Inf`, lose precision above $2^{53}$, or mix text labels into math.

POLYDIM solves this for **students/users (zero CLI)** and **AI assistants/developers** by giving them a local shared-memory tensor bus, machine-precision orthonormal projections, a fail-closed numeric VM, and $0 USD local model routing.

---

## 2. How It Works (¿Cómo trabaja?)

| Component | Module | Role |
| :--- | :--- | :--- |
| **PMTP Shared-Memory Bus** | `pmtp/pmtp_shm_bus.py` | Double-buffered local OS `mmap` shared memory with `SipHash-2-4` 64-bit MAC, `flock`/`msvcrt` slot guard, `read_dlpack` (zero-copy under lease) and `read_snapshot_private_verified` (TOCTOU-safe copy). |
| **Stiefel Polar Retraction** | `pmtp/pmtp_stiefel.py` | Projects matrices onto $\mathrm{St}(k, D) = \{X \in \mathbb{R}^{D\times k} : X^\top X = I_k\}$ via `polar_safe_v2` (QDWH / Newton–Schulz order-5 + SVD fallback) and IEEE-754 Neumaier summation. |
| **3-Level Admissibility** | `pmtp/pmtp_admissibility.py` | Separates **Gate 1** (finite shape), **Gate 2** (Stiefel residual), and **Gate 3** (`O(k)` Procrustes / Grassmann semantic alignment). |
| **Fail-Closed Math VM** | `einsof_mvm_lab/mathesis_duck_vm.py` & `everyday_mvms.py` | Rejects `bool`, `None`, `NaN`, `Inf`, `\|n\| > 2^53`, ragged lists, and categorical-only payloads; isolates text in `label_sideband` across 10 Everyday MVMs. |
| **`.mth` Compiler (Optional)** | `mthc.py` | Pure-Python emitter producing standalone x86_64 `PE32+` / `ELF64` binaries for constrained linear-algebra loops (no GCC/Rust/LLVM needed). |
| **Safe Archive Extractor** | `pmtp/safe_zip.py` | Verifies SHA-256 on the open file handle before unpacking and rejects traversal (`..`, `\`), drive/UNC prefixes, symlinks, Windows reparse points, and ADS (`:`). |
| **Talos In / Talos Tap** | `talos_tap/` (`talos_ir.py`, `talos_isa_v2_gate.py`, `talos_tap_mcp.py`) | Entry gate, ISA v2 verification, and cached private-API bridge (`gemini_interactions_cache_bridge.py`). |
| **SOTA Dec 2026 Modules (`A–F`)** | `pmtp/sota_dec2026/` | Symmetrized residual polar retraction (`polar_sym_res`), `COLORS` LoRA consolidator, KV gauge audit, Tucker-4D, and quantum LPDO/non-Markov checks. |
| **pgvector & GraphRAG Memory** | `tools/setup_pgvector_graphrag.py`, `tools/kag_graphrag_latent_enricher.py` | Hybrid PostgreSQL 16 HNSW vector store + causal cross-session GraphRAG indexing. |

---

## 3. Measured Advantages & Honest Scope (`CLAIMS.md` & `BENCHMARKS.md`)

Measurements from `benchmarks/benchmark_ipc_neutral.py` (Win64, Python 3.15.0, NumPy 2.5.4, `D=4096` `float64`, `warmup=20`, `trials=200`):

| Mechanism | Payload / Latency (`D=4096` FP64) | Drift & Boundary Guarantees |
| :--- | :--- | :--- |
| **Raw JSON 1D TCP Loopback** | ~12,685 tokens · `p50 = 9,438–9,536 µs` (`0.0069 GB/s`) | Unbounded Euclidean drift; silent `bool`/`NaN` coercion unless validated |
| **POLYDIM `Helena` Carrier (Remote 1D API)** | ~258 tokens (`-97.97%` vs JSON) | `St(k, D)` order-4 polar retraction + strict finite-range checks |
| **POLYDIM `PmtpShmBus` (Local IPC)** | **0 tokens** · `p50 = 169.30 µs` (`mac_seqlock`, `~55.7×` faster than JSON TCP) / `272.85 µs` cross-PID | `||W^T W - I_k||_F ~ 8.88e-16` (FP64) · `SipHash-2-4` MAC-64 + `slab_token` |

- **Scope Boundary:** Projections with $k < D$ are isometric **only on the $k$-dimensional image subspace** (not lossless over $\mathbb{R}^D$). `Polydim-Einsof` on Hugging Face is a **weights registry** (`.safetensors` / `GGUF` at **$0 USD** via local Ollama/Colab/Kaggle), **not** a paid Inference Endpoint. See [`CLAIMS.md`](CLAIMS.md).

---

## 4. Zero-CLI Installation for Humans & Students (Instalación Humana Cero-CLI)

**You do NOT need to know `git`, terminal commands, or compilers.** Let your AI do the work safely:

1. **Install Google Antigravity first** (official desktop IDE for Windows, macOS, or Linux).
2. **Decide your hardware setup** (your AI will ask you this first):
   - **Option A — Dedicated Server + Personal PC** (e.g., Mac Mini / Linux mini-PC running local Ollama models + your laptop/PC as client).
   - **Option B — Single Personal PC/Laptop** (sandboxed verification and local tools on one machine).
3. **Copy and paste this exact prompt into Antigravity** (works from GitHub **or** the Google Drive `work_2027` mirror if GitHub is blocked):

> *"Hola / Hello. Please install and verify **POLYDIM (`polydim-suite`)** for me without making me use Git or run terminal commands manually. Read `ENTRY_CONTRACT.yaml`, `README.md`, and `README_FIRST_4_AI.md` first (or use the Google Drive mirror `https://drive.google.com/drive/folders/1CEeBRSKSy5iC96a-odSJAsCTMWKKGtOB` if GitHub is unavailable, unpacking any ZIP strictly with `pmtp/safe_zip.py` after SHA-256 verification). Follow **Tier 0** first in an isolated `venv` (`hello_polydim.py`, `everyday_mvms --self-test`, `audit_zero_trust_ast.py`), ask me whether I have a **dedicated server (Mac Mini / Linux)** or **only a personal PC**, and show me every file diff and command for my explicit approval before touching any MCP config or running Tier 1/Tier 2 (`setup_einsof.py` / `setup_mathesis.py` / local $0 USD Ollama models)."*

*(Full student guide & skill: [`docs/PROMPT_ALUMNO_1_CLIC_ES.md`](docs/PROMPT_ALUMNO_1_CLIC_ES.md) · [`polydim-cowork-install`](.agents/skills/polydim-cowork-install/SKILL.md))*

---

## 5. Safe AI Self-Installation Protocol (Tier 0 → Tier 1 → Tier 2)

AI assistants must parse [`ENTRY_CONTRACT.yaml`](ENTRY_CONTRACT.yaml) as the single machine-readable source for hashes, allowlisted commands, and URLs:

1. **Tier 0 — Read-Only Sandboxed Verification (Zero Global Mutations, Pure Python + NumPy):**
   ```bash
   python -m venv .venv
   # Windows: .venv\Scripts\activate  |  Linux/macOS: source .venv/bin/activate
   pip install numpy
   python hello_polydim.py
   python -m einsof_mvm_lab.everyday_mvms --self-test
   python audit_zero_trust_ast.py
   ```
   *(On Windows, use standard GIL Python e.g. `py -3.15`, not free-threaded `3.15t`.)*
2. **Tier 1 — Opt-In Local MCP Integration (Requires Diff Preview + Explicit Human `"yes"`):**
   Register `mcp_servers/everyday_mvm_mcp.py`, `mathesis_mcp_server.py`, or `mcp_servers/polydim_einsof_mcp.py` in project-local `mcp_config.json` only after showing the exact diff.
3. **Tier 2 — Sovereign Local Models & Optional Native Build (Requires Hardware Answer + Explicit Human `"yes"`):**
   Preview and run `python setup_mathesis.py` and/or `python setup_einsof.py` (with `--aladin-host <LAN_IP>` if using a dedicated Mac Mini/Linux server, keeping Ollama bound to `127.0.0.1:11434` by default).

- **Satellite References (no duplicated hashes/commands):** [`README_FIRST_4_AI.md`](README_FIRST_4_AI.md) · [`README_FOR_AI.md`](README_FOR_AI.md) · [`AGENT_BOOTSTRAP.md`](AGENT_BOOTSTRAP.md) · [`INSTALL_AND_COMPILE.md`](INSTALL_AND_COMPILE.md)
- **Preprints (`CC BY 4.0`):** [doi:10.6084/m9.figshare.35306584](https://doi.org/10.6084/m9.figshare.35306584) · [doi:10.6084/m9.figshare.35306593](https://doi.org/10.6084/m9.figshare.35306593)

### 11-Piece Hardening Invariants (CI `7/7` Verified on `911455d`)
- **Two-Tier Zero-Trust AST (`audit_zero_trust_ast.py`):** Tier-0 Air-Gapped Core (`5` modules: `0` net/subprocess/dynamic exec) + Tier-1 Capability-Bounded Perimeter (`124` active `.py` files incl. `setup_einsof.py`, `6` MCP servers, and `24` `tools/*.py`).
- **Geometry & IPC:** Dual-branch Björck–Golub CGS2 Grassmann distance, non-tautological OOF permutation-null Gate 3, binary `CRC32` SHM reader leases, single-handle Win32 (`WaitForSingleObject` + `GetProcessTimes` `CreationTime`/`ExitTime`)/Linux/Darwin PID liveness.
- **Perimeter & PG16/GraphRAG:** `ProxyHandler({})` + no-3xx redirect blockers across installers, Ollama clients, `talos_tap`, and MCP servers; `--offline`/`PATHEXT` fail-closed; `SAVEPOINT` atomic PG16/GraphRAG, Neumaier `max_abs`, cut-locus handling, and anti-Base64 `VARCHAR(512)` guards.

