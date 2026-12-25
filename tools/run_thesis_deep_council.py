#!/usr/bin/env python3
"""Runs /deep-council Round 1 on the International Doctoral Thesis via sabios_dispatcher."""
import asyncio
import json
import pathlib
import sys

sys.path.insert(0, r"E:\POLYDIM_EINSOF\scripts")
import sabios_dispatcher

OUT_JSON = pathlib.Path(r"C:\Users\eluithi\.gemini\antigravity\brain\7a56d243-1638-4cfc-95e3-1bf07f090da0\deep_council_thesis_r1.json")

PROMPT = """/deep-council ROUND 1 — International Doctoral Thesis Readiness Gate
Evaluate whether the compiled doctoral monograph (TESIS_DOCTORAL_TOMO_COMPLETO.md -> TESIS_DOCTORAL_TOMO_COMPLETO.pdf: 64 pages, A4, MathML + 7 custom vector SVGs + 25 curated PNG/SVG figures = 32 figures across Chapters 1-8 and Appendices, 0 empty pages) meets International Doctoral Thesis & publication_deliverable_standard.md standards before sending to VIP evaluator Emilio Rasic.

Verified facts on disk:
- Structure: Cover page (International A4), Nota de Alcance y Honestidad Empirica, Dedicatoria, Agradecimientos, Resumen Ejecutivo (ES), Abstract (EN), TOC, Indice de Figuras (32 entries), Glosario, Chapters 1-8, Bibliography (40 entries), Appendices A-H, Annexes Theorems 34-37 (updated 2026-12-24).
- Hygiene: Duplicate heading 7.8 fixed to 7.9; local Windows E:\\ paths replaced with canonical repo-relative paths.
- Known gap detected in PDF check: External URIs in PDF links = 0 (plain-text URLs in cover/bibliography/body are not wrapped as clickable <a href> hyperlinks yet), and Appendix D is skipped (goes C -> E).

Vote explicitly ONE of:
- OPTION_A: READY_AFTER_MINOR_FIXES (make URLs clickable in PDF, fix Appendix C->D->E or note, add List of Tables/Theorems if needed, verify PDF links > 0)
- OPTION_B: NEEDS_MAJOR_REVISION (state exact missing mathematical/empirical/structural item)

Provide concise technical justification (<=120 words)."""

async def main():
    res = await sabios_dispatcher.run_sabios_fanout(PROMPT, max_tokens=280, include_local=True, allow_paid=True)
    OUT_JSON.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved {OUT_JSON} | keys={list(res.keys()) if isinstance(res, dict) else type(res)}")
    results = res.get("results", res) if isinstance(res, dict) else res
    if isinstance(results, list):
        for r in results:
            name = r.get("sage") or r.get("model") or r.get("provider")
            ok = r.get("ok", not r.get("error"))
            txt = (r.get("response") or r.get("text") or r.get("error") or "")[:220].replace("\n", " ")
            print(f"  - {name} [ok={ok}]: {txt}")
    elif isinstance(results, dict):
        for k, v in results.items():
            txt = str(v)[:200].replace("\n", " ")
            print(f"  - {k}: {txt}")

if __name__ == "__main__":
    asyncio.run(main())
