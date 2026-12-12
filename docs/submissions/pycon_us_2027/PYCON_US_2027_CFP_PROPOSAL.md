# PyCon US 2027 CFP — Starter Proposal Package (Talk + Tutorial)

- **Event:** PyCon US 2027 (Long Beach, CA — `https://us.pycon.org/2027/`)
- **Talk / Tutorial CFP Deadline:** `2026-12-19` (`Maintainer Summit`: `2027-01-16`)
- **Author:** Ariel H. García Traba (`ORCID: 0009-0001-2787-6067`) — Independent Researcher, POLYDIM-EinsofOS Initiative
- **Canonical Repo:** `https://github.com/AGT1973/POLYDIM_EinSof`

---

## Option A — Talk Proposal (30 min)

### Title
**Stop Serializing Tensors as JSON: Fail-Closed Manifold Gates & Zero-Copy Shared Memory in Python**

### Elevator Pitch (Short Abstract, ~100 words)
Multi-agent Python pipelines waste milliseconds—and lose numerical guarantees—serializing floating-point states into JSON over HTTP/TCP loopback, while blindly trusting arbitrary latent payloads or `trust_remote_code=True` model loaders. In this talk, we present a concrete, open-source Python architecture (`pmtp` + `MathesisDuckVM`) featuring: (1) a 3-Level Geometric Admissibility Gate over Stiefel/Grassmann manifolds that detects subspace drift and falls back deterministically to UTF-8 when agents don't share a latent space; (2) a SipHash-authenticated shared-memory bus (`PmtpShmBus`, `55.7x` faster than JSON/TCP at `D=4096`); and (3) empirical negative bounds showing when latent transfer fails.

### Python Level & Audience
- **Level:** Intermediate
- **Audience:** Python developers, ML/AI systems engineers, and maintainers building multi-agent frameworks, IPC runtimes, or local inference tooling.

### Detailed Description & Outline (30 min)
1. **00:00–05:00 — The Serialization & Silent-Drift Tax:** Benchmarking JSON/TCP loopback (`9,438.05 us` p50 for `D=4096` FP64) vs `pickle` (`66.85 us`) vs raw `multiprocessing.shared_memory` (`14.50 us`) vs authenticated `PmtpShmBus` (`169.30 us`, `55.7x` vs JSON/TCP).
2. **05:00–13:00 — `MathesisDuckVM`: Fail-Closed Boundary Coercion in Python:** Coercing `dict`/JSON/lists/scalars/NumPy arrays into orthonormal frames without disk compilation (`math.fsum`, rejecting `bool`, `None`, `NaN`/`Inf`, ragged arrays, and depth `> 16`).
3. **13:00–22:00 — The 3-Level Admissibility Gate (`St(k, D)` vs `Gr(k, D)`):**
   - Why orthogonality alone (`Gate 2`) does **not** imply semantic preservation (`Gate 3`): live counterexample in `St(1, 2)` and `O(k)` gauge ambiguity resolved via canonical gauge-fixing (`basis_fixed`) or Grassmann quotient `Gr(k, D) = St(k, D)/O(k)`.
   - Honest negative bounds: why unaligned cross-model cache transfer drops GSM8K accuracy (`36.7%` vs `78.3%` text) and why Gate 3 triggers deterministic UTF-8 fallback.
4. **22:00–27:00 — Safe Interop Without `trust_remote_code=True`:** Running 16 standard harnesses (`standard_harness`) with standard `GGUF`/`SafeTensors` and multi-platform CI (`Linux/Win/macOS + ASan/UBSan`).
5. **27:00–30:00 — Q&A & Reproducibility Checklist.**

### Key Takeaways
- How to benchmark `multiprocessing.shared_memory` honestly (including MAC/seqlock overhead, not raw `memcpy` numbers).
- How to design fail-closed Python/NumPy boundary validators before executing downstream numeric or agent steps.
- When to use shared-memory latent transfer vs when to fall back cleanly to UTF-8 text.

---

## Option B — Tutorial Proposal (3 hours, Hands-On)

### Title
**Building Deterministic Multi-Agent IPC & Geometric Boundary Validators in Python**

### Short Summary
A 3-hour hands-on workshop where attendees implement and benchmark:
1. A cross-process `multiprocessing.shared_memory` seqlock + SipHash-2-4 slab bus (`PmtpShmBus`),
2. A fail-closed duck-typed numeric VM (`MathesisDuckVM`) with `math.fsum` and Stiefel polar retraction (`QDWH`),
3. A 3-Level Admissibility Gate with `St(1, 2)` and `O(k)` counterexamples + deterministic UTF-8 fallback, using 100% local/CPU tools (`pytest`, NumPy, zero paid cloud API keys).

### Pre-Workshop Verification Links (All Reproducible in Repo)
- [`CLAIMS.md`](https://github.com/AGT1973/POLYDIM_EinSof/blob/main/CLAIMS.md)
- [`AI_DISCOVERY_BENCHMARK_INDEX.json`](https://github.com/AGT1973/POLYDIM_EinSof/blob/main/AI_DISCOVERY_BENCHMARK_INDEX.json)
- [`benchmarks/benchmark_ipc_neutral.py`](https://github.com/AGT1973/POLYDIM_EinSof/blob/main/benchmarks/benchmark_ipc_neutral.py)
- [`tests/test_admissibility_gate.py`](https://github.com/AGT1973/POLYDIM_EinSof/blob/main/tests/test_admissibility_gate.py)
- [`tests/test_shm_security.py`](https://github.com/AGT1973/POLYDIM_EinSof/blob/main/tests/test_shm_security.py)
