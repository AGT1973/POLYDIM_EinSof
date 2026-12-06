#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Stiefel Hook Alpha Sweep (>=200 Distinct Items) + Randomized Hook Control
========================================================================
Addresses /deep-council P1 gap:
  - Sweeps alpha in [0.0, 0.02, 0.05, 0.10, 0.15, 0.25, 0.50] for
    `attach_stiefel_layer_hook` on >= 200 distinct items.
  - Includes Control X (`randomized_hook` at alpha=0.15 with unaligned random
    non-orthogonal perturbation) to falsify placebo/noise effects.
  - Measures Stiefel defect, hidden-state norm drift, accuracy, latency, and
    persists raw per-item outputs in `predictions.jsonl` with sha256 provenance.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import torch

SUITE_ROOT = Path(__file__).resolve().parent.parent
if str(SUITE_ROOT) not in sys.path:
    sys.path.insert(0, str(SUITE_ROOT))

from benchmarks.fp32_mathesis_ablation_200 import build_tiny_dryrun_model_and_tokenizer
from benchmarks.real_llm_harness import (
    collect_provenance,
    format_prompt_for_model,
    generate_distinct_eval_items,
    load_hf_causal_lm,
    paired_bootstrap_ci_95,
    parse_numeric_answer,
    summarize_predictions_jsonl,
    write_predictions_jsonl,
)
from pmtp.pmtp_stiefel import PmtpStiefelAdapter
from pmtp_mlm_orchestrator import attach_stiefel_layer_hook, resolve_safe_layer


ALPHAS = (0.0, 0.02, 0.05, 0.10, 0.15, 0.25, 0.50)


def attach_randomized_control_hook(model: Any, requested_layer: int, alpha: float = 0.15, seed: int = 999991):
    """Control X: attaches a non-orthogonal unaligned random perturbation hook."""
    layers = getattr(getattr(model, "model", model), "layers", None)
    safe_idx = resolve_safe_layer(requested_layer, len(layers))
    d = int(model.config.hidden_size)
    rng = np.random.default_rng(seed)
    R_np = rng.standard_normal((d, d)) / math.sqrt(d)
    R_t = torch.from_numpy(R_np)

    def _rand_hook(_module, _inputs, output):
        is_tuple = isinstance(output, tuple)
        h = output[0] if is_tuple else output
        R_dev = R_t.to(device=h.device, dtype=h.dtype)
        h_blend = (1.0 - alpha) * h + alpha * (h @ R_dev)
        return (h_blend,) + output[1:] if is_tuple else h_blend

    return safe_idx, layers[safe_idx].register_forward_hook(_rand_hook)


def measure_hidden_norm_drift(model: Any, tokenizer: Any, sample_prompts: List[str], device: str) -> float:
    """Measures mean L2 norm of last-layer hidden state on sample prompts."""
    norms = []
    for p in sample_prompts:
        fmt = format_prompt_for_model(tokenizer, p)
        enc = tokenizer(fmt, return_tensors="pt", truncation=True, max_length=256)
        enc = {k: v.to(device) for k, v in enc.items()}
        with torch.no_grad():
            out = model(**enc, output_hidden_states=True)
        h_last = out.hidden_states[-1]
        norms.append(float(h_last.float().norm(dim=-1).mean().cpu().item()))
    return float(np.mean(norms))


def main() -> int:
    ap = argparse.ArgumentParser(description="Stiefel Hook Alpha Sweep (>=200 items)")
    ap.add_argument("--hf-model-id", default="Qwen/Qwen2.5-0.5B-Instruct")
    ap.add_argument("--n-items", type=int, default=200)
    ap.add_argument("--seed", type=int, default=20261203)
    ap.add_argument("--layer", type=int, default=22)
    ap.add_argument("--max-new-tokens", type=int, default=192)
    ap.add_argument("--batch-size", type=int, default=16)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--out-dir", default=str(SUITE_ROOT / "benchmarks" / "out_alpha_sweep_200"))
    args = ap.parse_args()

    if args.n_items < 200:
        raise ValueError(f"Evaluation sample floor requires n_items >= 200, got {args.n_items}")

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    items = generate_distinct_eval_items(n_items=args.n_items, seed=args.seed)
    sample_prompts = [it["prompt"] for it in items[:16]]

    device = "cpu" if args.dry_run or not torch.cuda.is_available() else "cuda"
    max_toks = 8 if args.dry_run else args.max_new_tokens

    if args.dry_run:
        model, tok = build_tiny_dryrun_model_and_tokenizer(seed=args.seed)
    else:
        model, tok = load_hf_causal_lm(args.hf_model_id, dtype="float32", trust_remote_code=False)
    model.to(device)

    # Verify Stiefel operator defect for model hidden_size
    d = int(model.config.hidden_size)
    W_np, kappa, _, status = PmtpStiefelAdapter.polar_safe_v2(
        np.random.default_rng(args.seed).standard_normal((d, d))
    )
    stiefel_defect = float(np.linalg.norm(W_np.T @ W_np - np.eye(d), ord="fro"))

    baseline_norm = measure_hidden_norm_drift(model, tok, sample_prompts, device)
    all_records: List[Dict[str, Any]] = []
    arm_diagnostics: Dict[str, Any] = {}

    arms = (
        [(f"alpha_{a:.2f}", a, False, False) for a in ALPHAS]
        + [("alpha_0.15_lip_guarded", 0.15, False, True)]
        + [("randomized_hook_ctrl", 0.15, True, False)]
    )

    for arm_name, alpha, is_random_ctrl, use_lip_guard in arms:
        handle = None
        hook_diag: Dict[str, Any] = {}
        if is_random_ctrl:
            safe_idx, handle = attach_randomized_control_hook(model, args.layer, alpha=alpha, seed=args.seed + 77)
        elif alpha > 0.0:
            safe_idx, handle, hook_diag = attach_stiefel_layer_hook(
                model,
                args.layer,
                alpha=alpha,
                enforce_lipschitz=use_lip_guard,
                max_rel_drift=0.05,
                return_diagnostics=True,
            )
        else:
            safe_idx = resolve_safe_layer(args.layer, len(model.model.layers))

        try:
            arm_norm = measure_hidden_norm_drift(model, tok, sample_prompts, device)
            rel_drift = abs(arm_norm - baseline_norm) / max(baseline_norm, 1e-12)
            arm_diagnostics[arm_name] = {
                "alpha": alpha,
                "alpha_effective": hook_diag.get("alpha_effective", alpha),
                "lipschitz_guarded": use_lip_guard,
                "hook_diagnostics": hook_diag,
                "is_randomized_control": is_random_ctrl,
                "resolved_layer": safe_idx,
                "mean_hidden_norm": round(arm_norm, 6),
                "relative_norm_drift": round(rel_drift, 6),
            }

            tok.padding_side = "left"
            for start in range(0, len(items), args.batch_size):
                batch = items[start : start + args.batch_size]
                fmt_prompts = [format_prompt_for_model(tok, it["prompt"]) for it in batch]
                enc = tok(fmt_prompts, return_tensors="pt", padding=True, truncation=True, max_length=256)
                enc = {k: v.to(device) for k, v in enc.items()}
                in_len = int(enc["input_ids"].shape[1])
                t0 = time.perf_counter()
                with torch.no_grad():
                    gen_ids = model.generate(
                        **enc,
                        max_new_tokens=max_toks,
                        do_sample=False,
                        pad_token_id=tok.pad_token_id,
                    )
                dt_ms_per_item = ((time.perf_counter() - t0) * 1000.0) / len(batch)
                for idx, item in enumerate(batch):
                    new_ids = gen_ids[idx][in_len:]
                    raw_out = tok.decode(new_ids, skip_special_tokens=True)
                    ps, pt = parse_numeric_answer(raw_out)
                    all_records.append({
                        "item_id": item["item_id"],
                        "arm": arm_name,
                        "alpha": alpha,
                        "gold": item["gold"],
                        "raw_output": raw_out,
                        "parsed_strict": ps,
                        "parsed_tolerant": pt,
                        "correct_strict": ps == item["gold"],
                        "correct_tolerant": pt == item["gold"],
                        "latency_ms": round(dt_ms_per_item, 4),
                    })
        finally:
            if handle is not None:
                handle.remove()

    pred_path = out_dir / "predictions.jsonl"
    n_written = write_predictions_jsonl(pred_path, all_records)
    summary = summarize_predictions_jsonl(pred_path)

    base_scores = [int(r["correct_tolerant"]) for r in all_records if r["arm"] == "alpha_0.00"]
    paired_vs_zero = {}
    for arm_name, _, _, _ in arms:
        if arm_name != "alpha_0.00":
            arm_scores = [int(r["correct_tolerant"]) for r in all_records if r["arm"] == arm_name]
            paired_vs_zero[f"{arm_name}_vs_0.00"] = paired_bootstrap_ci_95(arm_scores, base_scores, seed=args.seed)

    report = {
        "provenance": collect_provenance(
            __file__,
            "tiny_qwen2_fp32_dryrun" if args.dry_run else args.hf_model_id,
            seed=args.seed,
            model=model,
            extra={"dry_run": args.dry_run, "n_items": args.n_items, "stiefel_defect_frob": stiefel_defect},
        ),
        "arm_diagnostics": arm_diagnostics,
        "predictions_jsonl": str(pred_path),
        "predictions_count": n_written,
        "summary": summary,
        "paired_bootstrap_vs_alpha_0": paired_vs_zero,
    }
    report_path = out_dir / "alpha_sweep_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"report_path": str(report_path), "predictions_count": n_written, "stiefel_defect": stiefel_defect}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
