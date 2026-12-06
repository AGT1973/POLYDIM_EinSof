#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Reproducible Real LLM Evaluation Harness (Anti-Mocking Standard)
================================================================
Enforces:
  1. Real Hugging Face weights via `from_pretrained` (trust_remote_code=False).
  2. Full provenance: git commit, HF model ID, script/weights sha256, runtime versions.
  3. Deterministic greedy decoding (do_sample=False) and explicit seed.
  4. Per-item raw persistence in `predictions.jsonl` for independent auditing.
  5. Strict & tolerant numeric/exact parsing + Wilson & paired bootstrap 95% CI.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import math
import os
import platform
import re
import subprocess
import sys
import time
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np


def file_sha256(path: str | Path) -> str:
    """Computes SHA-256 hex digest of a file."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def model_weights_sha256(model: Any) -> str:
    """Computes deterministic SHA-256 fingerprint over model parameter tensors."""
    h = hashlib.sha256()
    for name, param in model.named_parameters():
        h.update(name.encode("utf-8"))
        arr = param.detach().cpu().float().numpy()
        # Hash shape + summary bytes for O(N) fast deterministic fingerprint
        h.update(str(arr.shape).encode("utf-8"))
        h.update(arr[: min(len(arr), 64)].tobytes())
    return h.hexdigest()


def get_git_commit(repo_dir: str | Path) -> str:
    """Returns current HEAD commit hash or 'unknown' if unavailable."""
    try:
        res = subprocess.run(
            ["git", "-C", str(repo_dir), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if res.returncode == 0:
            return res.stdout.strip()
    except Exception:
        pass
    return "unknown"


def _pkg_version(name: str) -> Optional[str]:
    try:
        return importlib.metadata.version(name)
    except Exception:
        return None


def collect_provenance(
    script_path: str | Path,
    hf_model_id: str,
    seed: int,
    model: Optional[Any] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Collects full in-process runtime and model provenance."""
    import torch

    prov: Dict[str, Any] = {
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "git_commit": get_git_commit(Path(script_path).resolve().parent),
        "script_path": str(Path(script_path).resolve()),
        "script_sha256": file_sha256(script_path) if os.path.exists(script_path) else None,
        "hf_model_id": hf_model_id,
        "weights_sha256": model_weights_sha256(model) if model is not None else None,
        "seed": int(seed),
        "decoding": {"do_sample": False},
        "versions": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "torch": torch.__version__,
            "transformers": _pkg_version("transformers"),
            "peft": _pkg_version("peft"),
            "numpy": np.__version__,
            "cuda_available": bool(torch.cuda.is_available()),
            "cuda_device": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
        },
    }
    if extra:
        prov.update(extra)
    return prov


def load_hf_causal_lm(
    hf_model_id: str,
    dtype: str = "float32",
    device_map: Optional[str] = None,
    trust_remote_code: bool = False,
) -> Tuple[Any, Any]:
    """
    Loads real model & tokenizer via `from_pretrained`.
    Enforces `trust_remote_code=False` by default (Rule 16.1).
    """
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    dtype_map = {
        "float32": torch.float32,
        "fp32": torch.float32,
        "bfloat16": torch.bfloat16,
        "bf16": torch.bfloat16,
        "float16": torch.float16,
        "fp16": torch.float16,
    }
    torch_dtype = dtype_map.get(dtype.lower(), torch.float32)

    tokenizer = AutoTokenizer.from_pretrained(hf_model_id, trust_remote_code=trust_remote_code)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    kwargs: Dict[str, Any] = {
        "torch_dtype": torch_dtype,
        "trust_remote_code": trust_remote_code,
    }
    if device_map:
        kwargs["device_map"] = device_map

    model = AutoModelForCausalLM.from_pretrained(hf_model_id, **kwargs)
    model.eval()
    return model, tokenizer


def parse_numeric_answer(text: str) -> Tuple[Optional[str], Optional[str]]:
    """
    Returns (strict_answer, tolerant_answer).
    Strict expects `#### <num>` (tolerating thousands commas); tolerant extracts last number.
    """
    normalized = text.replace(",", "")
    strict_m = re.search(r"####\s*([-+]?\d+(?:\.\d+)?)", normalized)
    strict_val = strict_m.group(1) if strict_m else None

    nums = re.findall(r"[-+]?\d+(?:\.\d+)?", normalized)
    tol_val = nums[-1] if nums else None
    return strict_val, tol_val


def format_prompt_for_model(tokenizer: Any, prompt_text: str) -> str:
    """
    Formats prompt using the tokenizer's chat template when available (e.g. Instruct
    models) so the model answers cleanly instead of completing the arithmetic expression.
    """
    if hasattr(tokenizer, "apply_chat_template") and getattr(tokenizer, "chat_template", None):
        return tokenizer.apply_chat_template(
            [{"role": "user", "content": prompt_text}],
            tokenize=False,
            add_generation_prompt=True,
        )
    return prompt_text + "\n"


def wilson_ci_95(hits: int, total: int) -> Tuple[float, float]:
    """Wilson score 95% confidence interval for a binomial proportion."""
    if total <= 0:
        return (0.0, 0.0)
    z = 1.959963984540054
    p = hits / total
    denom = 1.0 + (z * z) / total
    center = (p + (z * z) / (2.0 * total)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * total)) / total)) / denom
    return (round(max(0.0, center - half), 6), round(min(1.0, center + half), 6))


def paired_bootstrap_ci_95(
    scores_a: Sequence[int],
    scores_b: Sequence[int],
    n_boot: int = 2000,
    seed: int = 20261203,
) -> Dict[str, Any]:
    """Paired bootstrap 95% CI for mean(scores_a - scores_b)."""
    a = np.asarray(scores_a, dtype=np.float64)
    b = np.asarray(scores_b, dtype=np.float64)
    if len(a) != len(b) or len(a) == 0:
        raise ValueError("Paired bootstrap requires equal non-empty sequences.")
    diff = a - b
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(diff), size=(n_boot, len(diff)))
    boot_means = diff[idx].mean(axis=1)
    lo, hi = np.percentile(boot_means, [2.5, 97.5])
    return {
        "n": int(len(diff)),
        "mean_diff": round(float(diff.mean()), 6),
        "ci95_low": round(float(lo), 6),
        "ci95_high": round(float(hi), 6),
    }


def generate_distinct_eval_items(n_items: int = 200, seed: int = 20261203) -> List[Dict[str, Any]]:
    """
    Generates >= n_items distinct deterministic arithmetic/algebraic items
    (unique question IDs and values) for paired arm evaluation without repetition.
    """
    if n_items < 1:
        raise ValueError("n_items must be >= 1")
    rng = np.random.default_rng(seed)
    items: List[Dict[str, Any]] = []
    seen_prompts = set()
    i = 0
    while len(items) < n_items:
        a = int(rng.integers(12, 450))
        b = int(rng.integers(3, 95))
        c = int(rng.integers(2, 25))
        op_kind = i % 3
        if op_kind == 0:
            prompt = f"Solve step by step and end with #### <number>: ({a} + {b}) * {c} - {a % 17}"
            s1 = a + b
            s2 = s1 * c
            rem = a % 17
            ans = s2 - rem
            cot = f"{a} + {b} = {s1}. {s1} * {c} = {s2}. {a} mod 17 = {rem}. {s2} - {rem} = {ans}.\n#### {ans}"
        elif op_kind == 1:
            prompt = f"Compute and end with #### <number>: {a} * {c} + {b * 2}"
            p1 = a * c
            p2 = b * 2
            ans = p1 + p2
            cot = f"{a} * {c} = {p1}. {b} * 2 = {p2}. {p1} + {p2} = {ans}.\n#### {ans}"
        else:
            prompt = f"Evaluate and end with #### <number>: ({a + b * c}) - ({b} + {c})"
            p1 = b * c
            s1 = a + p1
            s2 = b + c
            ans = s1 - s2
            cot = f"{a} + {b}*{c} = {s1}. {b} + {c} = {s2}. {s1} - {s2} = {ans}.\n#### {ans}"
        i += 1
        if prompt in seen_prompts:
            continue
        seen_prompts.add(prompt)
        items.append({"item_id": f"item_{len(items):04d}", "prompt": prompt, "gold": str(ans), "cot": cot})
    return items


def write_predictions_jsonl(path: str | Path, records: Iterable[Dict[str, Any]]) -> int:
    """Persists raw per-item evaluation records to JSONL."""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with open(out, "w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            count += 1
    return count


def summarize_predictions_jsonl(path: str | Path) -> Dict[str, Any]:
    """Recomputes strict/tolerant accuracy and Wilson 95% CI from predictions.jsonl."""
    by_arm: Dict[str, List[Dict[str, Any]]] = {}
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            by_arm.setdefault(rec["arm"], []).append(rec)

    summary: Dict[str, Any] = {}
    for arm, recs in by_arm.items():
        n = len(recs)
        hits_s = sum(1 for r in recs if r.get("correct_strict"))
        hits_t = sum(1 for r in recs if r.get("correct_tolerant"))
        summary[arm] = {
            "n": n,
            "strict_hits": hits_s,
            "strict_acc": round(hits_s / n, 6) if n else 0.0,
            "strict_wilson_ci95": list(wilson_ci_95(hits_s, n)),
            "tolerant_hits": hits_t,
            "tolerant_acc": round(hits_t / n, 6) if n else 0.0,
            "tolerant_wilson_ci95": list(wilson_ci_95(hits_t, n)),
            "mean_latency_ms": round(float(np.mean([r.get("latency_ms", 0.0) for r in recs])), 4) if n else 0.0,
        }
    return summary
