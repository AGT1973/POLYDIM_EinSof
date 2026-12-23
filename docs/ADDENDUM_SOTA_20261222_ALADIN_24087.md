# Addendum SOTA 2026-12-22 — ALADIN `ID=24087`

---

## Addendum SOTA 2026-12-22 — ALADIN Sync `ID=24087` (Evaluación Técnica y Bibliográfica)

### Dictamen de Valor ("¿Vale la pena actualizar?")
- **Software productivo (`libpmtp_core.dll`, `pmtp_c_abi.cpp`):** **NO reemplazar directamente** hasta correr benchmark comparativo AVX2 local contra la multiplicación actual `W^T W`. Sí queda aprobado como referencia de código auditable bajo licencia MIT (`zenodo.25544503`, `fast_matmul_4x4_48.h`) y BSD-3-Clause (`zenodo.25543613`, `tmech-v1.3.0`).
- **Teoría / Paper / Whitebook / Tesis:** **SÍ vale la pena actualizar (*Related Work* + metodología de verificación)** porque aporta citas multipolares verificables, un estándar comparable de verificación Lean 4 sin `sorry`, y un contraste directo entre optimización Riemanniana libre de proyección / atención geodésica Fisher-Rao y retracción polar Stiefel de orden 4.

### Evidencia verificada localmente en silicio (`zenodo.25544503`)
- **Fuente:** Kias Henry, *Improved Alternative-Basis Circuits, Exact Walsh-Hadamard Stability Equilibration, and 2-Adic Obstructions for `<4x4x4 : 48>` Matrix Multiplication*, Zenodo `10.5281/zenodo.25544503` (código MIT / paper CC-BY-4.0).
- **Auditoría estática (`fast_matmul_world_records_bundle.zip`, SHA-256 `953d07a303a9df96...`):**
  - `verify_all.py` (`580` líneas, biblioteca estándar pura): `RISKY_PATTERNS: NONE`.
  - `8` archivos `.lean`: `172` teoremas/lemas, `0` `sorry`, `0` `axiom`, `0` `admit`, `0` `unsafe`, `0` `@[extern]`, `0` `@[implemented_by]`. **Actualización verificada en Nodo 1 (`2026-12-22`):** `lake +leanprover/lean4:v4.38.0-rc2 build` -> `LAKE_RC: 0`, `Build completed successfully (19 jobs).` Axiomas verificados por `#print axioms`: únicamente `[propext, Classical.choice, Quot.sound]`.
- **Verificación matemática clean-room (`py -3.15 verify_all.py`):** `VERIFY_RC: 0` — `10/10` checks `[PASS]` (WR #1 `d=16` `168` res + `38` conv, WR #2 `d=(18,18,32)` `112` res + `115` conv, WR #3A/3B estabilidad exacta en `Q(sqrt2)`, Teorema 4 obstrucción 2-ádica simbólica en `Q[t,t^-1]`, Teorema 5 `3x3:23`).

### Referencias integrables a Paper / Whitebook / Tesis
1. **Compresión y certificación de KV-cache:**
   - `EmbedKV: Scalable KV Cache Compression via Embedded Transform Coding` (`arXiv:2612.30841`, Nordics) — baseline comparable frente a `HELENA_FP64_4BIT_QUANT` / `PmtpShmBus`.
   - `Loose Bounds Move Bytes: Certifying Quantized KV Cache Reads` (`openalex.org/W7253927995`, Global) — fundamento para cotas fail-closed de lectura cuantizada en `MathesisDuckVM` y `pmtp_admissibility.py`.
   - `NVFP4-DiT` (`doi:10.21203/rs.3.rs-12166810/v1`, APAC) — cuantización 4-bit por bloques aprendibles.
2. **Geometría diferencial, Stiefel y atención geodésica:**
   - `Fisher-Rao Geodesic Attention: Spherical and Hyperbolic Attention from Information Geometry` (`arXiv:2611.36027`, LatAm).
   - `Curvature, Scaling, and Complexity in Riemannian Projection-Free Optimization` (`Semantic Scholar:228dc4c1a32b0692755ae4dd4057aff02b8b7b5a`).
   - `Latent Semantic Manifolds in Large Language Models` (`Semantic Scholar:b3ea2b48c2c67063e3fd68a17b162b0bad48e334`).
   - `Katok's Entropy Rigidity Conjecture Holds for All Closed Anosov Manifolds Without Curvature Assumptions` (`doi:10.5281/zenodo.25544513`).
3. **Kernels C++20 y verificación simbólica:**
   - `tmech: A C++ header-only library for compile-time tensor algebra with symbolic differentiation` (`doi:10.5281/zenodo.25543613`, BSD-3-Clause, `191` headers).
4. **Marco cuántico (Quantum Geometric Tensor, QGT):**
   - Clúster de `7` referencias PRL/PRB/PRL/Nature/Nature Physics (QGT Abeliano, no-Abeliano, PT-simétrico y medición experimental) para contextualizar geometría de Hilbert y desacople termodinámico TREX / Pauli-Lindblad.
