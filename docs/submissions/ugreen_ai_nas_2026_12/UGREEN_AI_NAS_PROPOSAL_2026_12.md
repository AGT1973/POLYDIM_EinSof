# UGREEN AI NAS Hackathon 2026 — Starter Proposal & UGOS Skill Package

- **Event:** UGREEN Hackathon 2026 on AI NAS (Devpost: `https://ugreenhackathon.devpost.com/`)
- **Round 1 Deadline:** `2026-12-16` (Online; physical NAS hardware not required for Round 1)
- **Eligibility:** Independent Researcher — Argentina (eligible; team limit `<= 3`; no India/China/Russia/Ukraine residents)
- **Author:** Ariel H. García Traba (`ORCID: 0009-0001-2787-6067`) — Independent Research / POLYDIM-EinsofOS Research Initiative
- **Canonical Repo:** `https://github.com/AGT1973/POLYDIM_EinSof`

---

## 1. Project Title & One-Line Pitch

**Title:** **POLYDIM-Vault NAS: Zero-Cloud, Fail-Closed Local Vector Memory & Multi-Agent IPC Skill for UGOS AI NAS**

**One-Line Pitch:** A 100% offline UGOS AI Skill that turns any UGREEN AI NAS into a deterministic, zero-cloud vector vault and multi-agent runtime—combining standard GGUF micro-models (`trust_remote_code=False`), SipHash-authenticated shared memory (`PmtpShmBus`), and a 3-Level Geometric Admissibility Gate (`MathesisDuckVM`) with deterministic UTF-8 fallback.

---

## 2. Problem Statement on Consumer & Prosumer AI NAS

Local NAS devices store sensitive personal, academic, and SMB documents, yet AI workflows on NAS commonly fail in three ways:
1. **Cloud Dependency & Data Leakage:** Offloading RAG or agent state to external APIs breaks NAS privacy guarantees and incurs recurring token bills.
2. **Untrusted Custom Loaders:** Many open-source AI repos require `trust_remote_code=True` or heavyweight cloud orchestrators unsuitable for low-RAM NAS environments.
3. **Unchecked Latent State Drift:** Passing vectors or agent payloads without strict boundary validation silently propagates `NaN`/`Inf`, rank collapse, or cross-model subspace mismatches.

---

## 3. Proposed UGOS Skill Architecture (`skill_polydim_nas`)

```
[NAS Storage: PDFs / Docs / Notes]
        │  (Local Ingestion, 0 Cloud Egress)
        ▼
[GGUF Micro-Model (0.5B–9B, Ollama / llama.cpp, trust_remote_code=False)]
        │
        ▼
[MathesisDuckVM + 3-Level Admissibility Gate]
   ├── Gate 1: Finite / .mth schema & depth <= 16 (rejects NaN/Inf/bool/None)
   ├── Gate 2: Stiefel St(k,D) / Grassmann Gr(k,D) orthonormality check
   └── Gate 3: Canonical gauge / semantic anchor alignment
        │
        ├──[PASS]──► [PmtpShmBus Intra-NAS IPC (SipHash-2-4 + seqlock)]
        │              └─ 169.30 us p50 @ D=4096 FP64 (55.7x vs JSON/TCP)
        └──[FAIL]──► [Deterministic UTF-8 / BM25+RRF Safe Fallback]
```

### Core Capabilities for UGREEN NAS Users
- **100% Offline & $0 USD Inference:** Runs standard `GGUF`/`SafeTensors` models locally without external API calls or paid cloud endpoints.
- **Safe Boundary Transducer (`MathesisDuckVM`):** Fail-closed coercion at the JSON/Markdown boundary rejecting `NaN`, `Inf`, `bool`, `None`, ragged shapes, and deep recursion (`>16`), avoiding disk compilation overhead on NAS storage.
- **High-Speed Local IPC (`PmtpShmBus`):** Shared-memory slab bus with SipHash-2-4 authentication and seqlock synchronization for multi-skill NAS pipelines.
- **Honest Fallback:** When two local models do not share a latent subspace (verified negative bound in our cross-model audits), Gate 3 automatically falls back to deterministic UTF-8 + BM25/RRF retrieval.

---

## 4. Verified Empirical Baselines (Reproducible in Canonical Repo)

All metrics below are directly measured and audited in [`CLAIMS.md`](https://github.com/AGT1973/POLYDIM_EinSof/blob/main/CLAIMS.md) and [`AI_DISCOVERY_BENCHMARK_INDEX.json`](https://github.com/AGT1973/POLYDIM_EinSof/blob/main/AI_DISCOVERY_BENCHMARK_INDEX.json):

| Benchmark | Measured Result | Reference Script |
| :--- | :--- | :--- |
| **Intra-host IPC (`D=4096` FP64, `N=200`)** | `PmtpShmBus` + MAC/seqlock `p50 = 169.30 us` (`0.3871 GB/s`) vs JSON/TCP loopback `9438.05 us` (**`55.7x` speedup**) | [`benchmarks/benchmark_ipc_neutral.py`](https://github.com/AGT1973/POLYDIM_EinSof/blob/main/benchmarks/benchmark_ipc_neutral.py) |
| **10-Hop Orthogonal Stability (`164/164` tasks)** | QDWH Stiefel defect `8.88e-16` (`max 1.33e-15`) vs affine collapse `8.27e3` | [`benchmarks/humaneval_plus_ablation_164_real.py`](https://github.com/AGT1973/POLYDIM_EinSof/blob/main/benchmarks/humaneval_plus_ablation_164_real.py) |
| **3-Level Admissibility Gate & Counterexamples** | Rejects `St(1,2)` unaligned rotation (`basis_fixed`) & resolves `O(k)` gauge ambiguity (`Gr(k,D)`) | [`tests/test_admissibility_gate.py`](https://github.com/AGT1973/POLYDIM_EinSof/blob/main/tests/test_admissibility_gate.py) |
| **Same-Model KV Reuse vs Unaligned C2C Bound** | Homogeneous KV reuse: `-76%` to `-81%` receiver tokens (`-55%` latency); unaligned cross-model C2C rejected (`36.7%` vs `78.3%` text) | [`docs/AUDITORIA_REPRODUCCION_KAGGLE_T4_RONDAS_1_10C.md`](https://github.com/AGT1973/POLYDIM_EinSof/blob/main/docs/AUDITORIA_REPRODUCCION_KAGGLE_T4_RONDAS_1_10C.md) |

---

## 5. Round 1 Submission Checklist (`<= 2026-12-16`)

- [ ] Export this proposal to PDF (`< 1 MB`, verifying zero internal local paths and clickable GitHub/Zenodo URIs).
- [ ] Package `skill_polydim_nas/` (`skill.json`, `run_polydim_nas_vault.py`, `README.md`) into `skill_polydim_nas.zip` and verify local execution with `Exit Code 0`.
- [ ] Record short offline NAS vault walkthrough / verify Devpost form fields (`ugreenhackathon.devpost.com`).
