# Mathesis (`.mth`) & Lean 4.34.1 PCC — Bilingual Technical Summary (ES / EN)

> **Transparency note / Nota de transparencia:** This technical summary was structured and audited with AI assistance (multi-model technical review) and verified against local Lean 4.34.1 compilation (`RC=0`), exact rational arithmetic, and GitHub Actions run `50864814325` (`7/7` jobs green on commit `70d7489`).  
> Este resumen técnico se redactó y auditó con apoyo de IA (revisión técnica multimodelo) y se verificó contra compilación local Lean 4.34.1 (`RC=0`), aritmética racional exacta y GitHub Actions `50864814325` (`7/7` jobs en verde en `70d7489`).

---

## 1. Resumen corto (ES)

- **Qué hace:** Mathesis (`.mth`) define tuberías tensoriales sobre la variedad de Stiefel $St(k, D)$. Trabaja con un intérprete RAM (`MathesisDuckVM`) y un emisor AOT (`win64`/`elf64`) con `--emit-proof`.
- **Qué prueba hoy Lean 4 (sin Mathlib):** invariantes discretos, combinatorios y algebraicos escalados en enteros, además de disjunción de bloques de memoria (`Nat`).
- **Qué no prueba hoy Lean 4:** no formaliza todavía números reales ($\mathbb{R}$) ni redondeo IEEE-754 FP64, ni certifica de extremo a extremo el código máquina nativo `win64`/`elf64` o el puente FFI.
- **Dónde están las pruebas:** `polydim/Core.lean` corre en CI (`50864814325`, `success`). `polydim/pmtp_v4_axioms.lean` compila limpio en local con Lean `4.34.1` (`RC=0`), aunque todavía no tiene un paso CI separado.
- **Resultado empírico en silicio:** las pruebas C++20/Rust/AVX2 (y CI `50864814325`) reportan defecto FP64 $\le 10^{-15}$. Es evidencia empírica, separada de las pruebas formales en Lean.

## 2. Short Summary (EN)

- **What it does:** Mathesis (`.mth`) defines tensor pipelines on the Stiefel manifold $St(k, D)$. It pairs a fail-closed RAM interpreter (`MathesisDuckVM`) with an AOT emitter (`win64`/`elf64`) offering `--emit-proof`.
- **What Lean 4 proves today (Mathlib-free):** discrete, combinatorial, and integer-scaled algebraic invariants, plus shared-memory slab disjointness over `Nat`.
- **What Lean 4 does not prove today:** it does not formalize real-valued ($\mathbb{R}$) analysis or IEEE-754 FP64 rounding, and it does not end-to-end certify generated `win64`/`elf64` machine code or FFI boundaries.
- **Where checks run:** `polydim/Core.lean` is checked in CI (`50864814325`, `success`). `polydim/pmtp_v4_axioms.lean` compiles cleanly locally on Lean `4.34.1` (`RC=0`), though it does not yet have its own named CI job.
- **Empirical silicon check:** C++20/Rust/AVX2 tests (CI `50864814325`) report empirical FP64 Stiefel retraction defect $\le 10^{-15}$. This is empirical test evidence, distinct from formal Lean proofs.

---

## 3. Cuadro comparativo honesto / Honest Verification Matrix

| Capa / Layer | Artefactos / Artifacts | Estado verificado y límite / Verified Status & Boundary |
| :--- | :--- | :--- |
| **Lean 4 Core Skeleton** | `polydim/Core.lean`, `polydim/pmtp_v4_axioms.lean` | Lean `4.34.1` standalone, sin Mathlib, `0 sorry` (tácticas), `0` axiomas propios. `Core.lean` verificado en CI `50864814325` (`7/7` jobs en verde); `pmtp_v4_axioms.lean` compilado en local (`RC=0`, pendiente de job CI propio). **No formaliza $\mathbb{R}$ ni redondeo IEEE-754 FP64.** |
| **Mathesis Language & Compiler** | `mthc.py`, `mcp_servers/mathesis_mcp_server.py` | Ejecución dual: intérprete RAM fail-closed (`MathesisDuckVM`) + emisor AOT (`win64`/`elf64`). `--emit-proof` emite certificados PCC discretos; **no certifica de extremo a extremo la corrección del código máquina nativo generado.** |
| **3-Level Admissibility Gate** | `pmtp/pmtp_admissibility.py` | Verifica precondiciones de admisibilidad: Gate 1 (finitud / `.mth`), Gate 2 (isometría $St(k, D)$), Gate 3 (alineación semántica vía `basis_fixed` o `grassmann_quotient` $Gr(k, D)$). **No certifica por sí solo la solidez del compilador ni del puente FFI.** |
| **Native Silicon Kernels** | Suite C++20 / Rust / AVX2 (CI `50864814325` en `70d7489`) | Defecto empírico FP64 de retracción Stiefel $\le 10^{-15}$ medido en silicio/CI. **Evidencia empírica, independiente de las pruebas formales en Lean 4.** |

---

## 4. Snippet verificable en Lean 4.34.1 / Standalone Verifiable Snippet

Compiles standalone in Lean `4.34.1` (`x86_64-w64-windows-gnu`, `RC=0`, zero warnings, Mathlib-free):

```lean
namespace Mathesis.PCC

/-- Disjoint shared-memory slabs cannot alias at any valid in-bounds offset. -/
theorem slab_disjoint_no_alias
    (base1 len1 base2 len2 off1 off2 : Nat)
    (h_disj : base1 + len1 ≤ base2 ∨ base2 + len2 ≤ base1)
    (h1 : off1 < len1)
    (h2 : off2 < len2) :
    base1 + off1 ≠ base2 + off2 := by
  cases h_disj with
  | inl h => omega
  | inr h => omega

/-- Scaled 2D Givens/orthogonal step: if a^2 + b^2 = s^2, the rotated vector preserves s^2 * (x^2 + y^2). -/
theorem scaled_rot2d_norm_sq
    (a b s x y : Int)
    (h_orth : a * a + b * b = s * s) :
    (a * x - b * y) * (a * x - b * y) + (b * x + a * y) * (b * x + a * y)
      = (s * s) * (x * x + y * y) := by
  grind

#print axioms slab_disjoint_no_alias
#print axioms scaled_rot2d_norm_sq

end Mathesis.PCC
```

Literal output verified locally (`RC=0`):

```text
'Mathesis.PCC.slab_disjoint_no_alias' depends on axioms: [propext, Quot.sound]
'Mathesis.PCC.scaled_rot2d_norm_sq' depends on axioms: [propext, Classical.choice, Quot.sound]
```

---

## 5. Dos preguntas abiertas / Two Open Technical Questions

### Q1 — Polar Retraction Order in Mathlib (ES / EN)
Exact rational expansion for $G = W_n^\top W_n = I + E$:
- **Cubic (order 3):** $W_{n+1} = W_n(15I - 10G + 3G^2)/8 \implies E_{n+1} = \frac{5}{8} E^3 - \frac{15}{64} E^4 + \frac{9}{64} E^5$.
- **Quartic (order 4):** $W_{n+1} = W_n(35I - 35G + 21G^2 - 5G^3)/16 \implies E_{n+1} = -\frac{35}{64} E^4 + \frac{7}{32} E^5 - \frac{35}{256} E^6 + \frac{25}{256} E^7$.

- **ES:** ¿Cuál es el camino más limpio en Mathlib actual para formalizar el radio de convergencia y la cota de error de la iteración polar cúbica/cuártica sobre $St(k, D) \subset \mathbb{R}^{D \times k}$ (separando identidad algebraica exacta del error de redondeo IEEE-754) sin cargar Mathlib dentro del verificador PCC liviano?
- **EN:** What is the cleanest path in current Mathlib to formalize the convergence radius and error bound for the cubic/quartic polar iterations above on $St(k, D) \subset \mathbb{R}^{D \times k}$ (keeping exact algebraic identities separate from IEEE-754 rounding error) without adding Mathlib overhead to the lightweight PCC checker?

### Q2 — Sound FFI / Native Kernel Boundary (ES / EN)
- **ES:** Las pruebas de no-aliasing actuales razonan sobre offsets `Nat` abstractos, no sobre procedencia de punteros C++/Rust, alineación AVX2 ni comportamiento indefinido (UB). Considerando las limitaciones de solidez de `@[csimp]` y `@[asm_extern]`, ¿qué práctica actual recomiendan para vincular esas precondiciones verificadas en Lean con kernels externos C++20/Rust?
- **EN:** Current no-aliasing proofs reason over abstract `Nat` offsets rather than C++/Rust pointer provenance, AVX2 alignment, aliasing rules, or UB. Given `@[csimp]` and `@[asm_extern]` soundness caveats, what current best practice would you recommend to connect Lean-verified preconditions to external C++20/Rust AVX2 kernels?

---

## 6. Links & Verification References
- **Canonical repo:** <https://github.com/AGT1973/POLYDIM_EinSof>
- **CI run (`70d7489`, 7/7 `success`):** <https://github.com/AGT1973/POLYDIM_EinSof/actions/runs/50864814325>
- **Related Discussion (`#7`):** <https://github.com/AGT1973/POLYDIM_EinSof/discussions/7>
- **Author:** Ariel H. García Traba — *Independent Research / POLYDIM-EinsofOS Research Initiative*

---

## 7. Ecosystem Watchlist (Lean 4 Zulip & ALADIN, Dec 2026)

Passive technical monitoring references from `LEAN4_ZULIP` / `ALADIN_SOTA_MULTIPOLLAR` (all external interactions on `leanprover.zulipchat.com` and `github.com/leanprover*` remain strictly **translation-only** per `active_vault.LEAN_ZULIP_GITHUB_TRANSLATION_ONLY_POLICY`):

- **`lean-hardware-float`** (`https://github.com/kim-em/lean-hardware-float`, Kim Morrison, `#Project announcements`, Dec 2026): Lean 4 specification of IEEE-754 floating-point semantics as executed by x86-64 (SSE, FMA3, x87) and AArch64. Directly complementary to auditing `neumaier_sum_norm_fp64` and Q1 above.
- **`#mathlib4 > RFC: refactor manifolds`** (Yury G. Kudryashov, draft PR `#47649`, Dec 2026): API-drift watch item before formalizing `St(k, D)` / `Gr(k, D)` directly on Mathlib manifolds.
- **`#general > Discussion: SciLean revived`** (Tomas Skrivan, Dec 2026): tracked for potential future differentiable PDE / manifold verification synergy.
- **`#general > PaperLib`** (Google formalized textbook math/CS modules, Dec 2026): reference for background textbook formalization reuse.
- **New Python modules implemented in this repo (`2026-12-22`):** [`pmtp/pmtp_sota_20261222.py`](../pmtp/pmtp_sota_20261222.py) (`StrideKVCacheController`, `StiefelHuperMetricBounds`, `RetractionFreeStiefelLoRA`) and [`tests/test_aladin_zulip_sota_20261222.py`](../tests/test_aladin_zulip_sota_20261222.py).
