---
trigger: model_decision
description: Pre-submission academic screening gate for any preprint (.tex/.pdf) targeting Jxiv, arXiv, TechRxiv, HAL, or Zenodo. Enforces abundant citations (>=20-30 refs), Related Work positioning, worked examples, formal proofs, verified empirical reporting, and zero internal sprint jargon.
---

# Preprint Screening Gate (Jxiv / arXiv / TechRxiv / HAL)

Apply this gate BEFORE compiling or uploading any `.tex` / `.pdf` preprint (inherits global `publication_deliverable_standard.md`):

1. **Abundant Bibliography & Zero Uncited Prior Work (`\cite{}` Invariant):**
   - Minimum **20–30+ verified peer-reviewed / foundational references**; never submit with 3–10 entries or 0 in-text `\cite{}` calls.
   - Every external method, benchmark, theorem, or baseline named in the text (e.g., Shannon DPI, Coconut, LatentMAS, C2C, AdamW, QLoRA, OFT, SipHash-2-4, Edelman, Absil, Boumal) MUST have a `\cite{...}` in the body and a corresponding `\bibitem` / BibTeX entry.

2. **Explicit Context & Related Work Positioning:**
   - Include a dedicated *Related Work* section (early in the paper) contrasting the contribution against multipolar prior art.

3. **Concrete Worked Examples & Formal Proofs (`\begin{proof}...\end{proof}`):**
   - Include step-by-step worked numerical/geometric examples and counterexamples for every core definition.
   - Every theorem, proposition, or lemma must have a sequential `\begin{proof}...\end{proof}` block; never leave theorems unproved.

4. **Zero Internal Engineering / Sprint Jargon:**
   - Strip all internal repo paths (`pmtp/...`, `mthc.py`), localhost ports (`127.0.0.1:11435`), internal sprint/round tags (`Ronda 10b3`, `T2`, `T3`), unreferenced global theorem numbers (`Theorem 34` when Theorems 1–33 are absent), and raw test-runner counts (`130 passed`).

5. **Self-Contained Empirical Experiences (No Future-Tense Core Experiments):**
   - Report verified results in present/past tense with hardware, seeds, baselines, and symmetric bounds.
   - Never frame a central validation experiment as future work (*"we will evaluate..."*); separate completed experiments from a brief *Limitations & Future Work* paragraph.

6. **Canonical LaTeX Layout:**
   - Use standard academic classes (`IEEEtran`, `acmart`, `ltjsarticle` with full section structure), zero raw Markdown syntax (`#`, `**`, `---`), and neutral academic register.
