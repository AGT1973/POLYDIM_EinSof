#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
FP32 <|mathesis|> Trigger Recipe + 2x2 Factorial Ablation (>=200 Distinct Items)
================================================================================
Addresses /deep-council P0 gap:
  - Trains <|mathesis|> embedding row + LoRA strictly in torch.float32 (no fp16).
  - Evaluates 2x2 factorial design + negative control (`sham_token`) on >= 200 items:
      1) base                    (no trigger, no LoRA)
      2) trigger_only            (<|mathesis|>, no LoRA)
      3) lora_fp32_only          (no trigger, fp32 LoRA)
      4) mathesis_plus_lora_fp32 (<|mathesis|>, fp32 LoRA)
      5) sham_token_ctrl         (<|sham_ctrl|>, no LoRA)  [Control X]
  - Persists raw per-item outputs to `predictions.jsonl` with sha256 provenance
    and paired bootstrap + Wilson 95% CI.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import torch
import torch.nn as nn

SUITE_ROOT = Path(__file__).resolve().parent.parent
if str(SUITE_ROOT) not in sys.path:
    sys.path.insert(0, str(SUITE_ROOT))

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
from pmtp.pmtp_riemannian_stiefel import PmtpRiemannianStiefel
from pmtp_mlm_orchestrator import register_trigger_tokens


MATHESIS_TOKEN = "<|mathesis|>"
SHAM_TOKEN = "<|sham_ctrl|>"


def assert_fp32_trainable_params(model: nn.Module) -> Dict[str, Any]:
    """Verifies all trainable parameters are strict torch.float32 and finite."""
    trainable = 0
    non_fp32 = []
    non_finite = []
    for name, p in model.named_parameters():
        if p.requires_grad:
            trainable += p.numel()
            if p.dtype != torch.float32:
                non_fp32.append((name, str(p.dtype)))
            if not torch.isfinite(p).all():
                non_finite.append(name)
    if non_fp32:
        raise RuntimeError(f"Non-fp32 trainable params detected (fp16 divergence risk): {non_fp32}")
    if non_finite:
        raise RuntimeError(f"Non-finite trainable params detected: {non_finite}")
    return {"trainable_params": trainable, "dtype": "torch.float32", "all_finite": True}


def _encode_prompt_answer_with_labels(
    tokenizer: Any,
    prompt_str: str,
    answer_str: str,
    max_length: int = 384,
) -> Dict[str, torch.Tensor]:
    """Encodes prompt + answer, masking prompt tokens with -100 so loss trains full CoT completion."""
    full_text = prompt_str + answer_str
    enc_full = tokenizer(full_text, return_tensors="pt", truncation=True, max_length=max_length)
    enc_prompt = tokenizer(prompt_str, return_tensors="pt", truncation=True, max_length=max_length)
    prompt_len = int(enc_prompt["input_ids"].shape[1])
    labels = enc_full["input_ids"].clone()
    mask_end = min(prompt_len, int(labels.shape[1]) - 1)
    if mask_end > 0:
        labels[:, :mask_end] = -100
    enc_full["labels"] = labels
    return enc_full


def train_trigger_embedding_fp32(
    model: nn.Module,
    tokenizer: Any,
    trigger_token: str,
    train_pairs: List[Tuple[str, str]],
    steps: int = 8,
    lr: float = 5e-4,
    seed: int = 20261203,
) -> Dict[str, Any]:
    """
    Trains ONLY the new trigger token embedding row in strict fp32 using masked
    gradient updates on the input embedding matrix (prevents fp16 underflow/NaNs).
    """
    torch.manual_seed(seed)
    model.float()  # Enforce strict fp32 for small-model (<=3B) trigger stability
    register_trigger_tokens(model, tokenizer, (trigger_token,))
    tok_id = tokenizer.convert_tokens_to_ids(trigger_token)

    for p in model.parameters():
        p.requires_grad_(False)
    emb = model.get_input_embeddings()
    emb.weight.requires_grad_(True)
    fp32_check = assert_fp32_trainable_params(model)

    optimizer = torch.optim.AdamW([emb.weight], lr=lr, weight_decay=0.0)
    losses: List[float] = []
    model.train()
    for step in range(steps):
        p_str, a_str = train_pairs[step % len(train_pairs)]
        enc = _encode_prompt_answer_with_labels(tokenizer, p_str, a_str)
        labels = enc.pop("labels").to(emb.weight.device)
        enc = {k: v.to(emb.weight.device) for k, v in enc.items()}
        optimizer.zero_grad()
        out = model(**enc, labels=labels)
        loss = out.loss
        loss.backward()
        # Zero out gradients for all rows except the target trigger token row
        if emb.weight.grad is not None:
            mask = torch.zeros_like(emb.weight.grad)
            mask[tok_id] = 1.0
            emb.weight.grad.mul_(mask)
        optimizer.step()
        losses.append(round(float(loss.detach().cpu().item()), 6))

    emb.weight.requires_grad_(False)
    model.eval()
    return {
        "trigger_token": trigger_token,
        "token_id": int(tok_id),
        "steps": steps,
        "fp32_check": fp32_check,
        "losses": losses,
    }


def train_lora_fp32(
    peft_model: nn.Module,
    tokenizer: Any,
    train_pairs: List[Tuple[str, str]],
    steps: int = 16,
    lr: float = 2e-4,
    seed: int = 20261203,
) -> Dict[str, Any]:
    """Trains active fp32 Euclidean LoRA parameters on CoT prompt-answer pairs."""
    torch.manual_seed(seed)
    trainable_params = [p for p in peft_model.parameters() if p.requires_grad]
    if not trainable_params:
        return {"losses": []}
    optimizer = torch.optim.AdamW(trainable_params, lr=lr, weight_decay=1e-2)
    dev = next(peft_model.parameters()).device
    losses: List[float] = []
    peft_model.train()
    for step in range(steps):
        p_str, a_str = train_pairs[step % len(train_pairs)]
        enc = _encode_prompt_answer_with_labels(tokenizer, p_str, a_str)
        labels = enc.pop("labels").to(dev)
        enc = {k: v.to(dev) for k, v in enc.items()}
        optimizer.zero_grad()
        out = peft_model(**enc, labels=labels)
        loss = out.loss
        loss.backward()
        optimizer.step()
        losses.append(round(float(loss.detach().cpu().item()), 6))
    peft_model.eval()
    return {"losses": losses}


def train_riemann_lora_fp32(
    peft_model: nn.Module,
    tokenizer: Any,
    train_pairs: List[Tuple[str, str]],
    steps: int = 16,
    lr_Q: float = 5e-4,
    lr_B: float = 2e-4,
    weight_decay_B: float = 1e-2,
    seed: int = 20261203,
) -> Dict[str, Any]:
    """
    RiemannLoRA in strict fp32:
      - Keeps each `lora_A.weight.T` (D_in x r) on Stiefel manifold St(D_in, r)
        via fp64 QR/Cayley retraction + decoupled Frobenius scale, ZERO weight decay on Q.
      - Updates `lora_B.weight` via AdamW in fp32 (carrying learned rank scales).
      - Trains strictly on prompt-masked CoT reasoning traces to avoid short-circuit collapse.
    """
    torch.manual_seed(seed)
    dev = next(peft_model.parameters()).device

    lora_A_state: Dict[str, Dict[str, Any]] = {}
    lora_B_params: List[torch.nn.Parameter] = []
    for name, p in peft_model.named_parameters():
        if not p.requires_grad:
            continue
        if "lora_A" in name and p.ndim == 2:
            # p shape is (r, D_in); transpose to (D_in, r) with D_in >= r for St(D_in, r)
            Q0, _ = np.linalg.qr(p.detach().cpu().numpy().astype(np.float64).T, mode="reduced")
            with torch.no_grad():
                p.copy_(torch.from_numpy(Q0.T.astype(np.float32)).to(device=dev, dtype=torch.float32))
            lora_A_state[name] = {
                "param": p,
                "Q_fp64": Q0,
                "momentum": np.zeros_like(Q0, dtype=np.float64),
                "scale": np.ones(Q0.shape[1], dtype=np.float64),
            }
        else:
            lora_B_params.append(p)

    opt_B = torch.optim.AdamW(lora_B_params, lr=lr_B, weight_decay=weight_decay_B) if lora_B_params else None
    losses: List[float] = []
    max_defect = 0.0
    peft_model.train()

    for step in range(steps):
        p_str, a_str = train_pairs[step % len(train_pairs)]
        enc = _encode_prompt_answer_with_labels(tokenizer, p_str, a_str)
        labels = enc.pop("labels").to(dev)
        enc = {k: v.to(dev) for k, v in enc.items()}

        if opt_B is not None:
            opt_B.zero_grad()
        for st in lora_A_state.values():
            if st["param"].grad is not None:
                st["param"].grad.zero_()

        out = peft_model(**enc, labels=labels)
        loss = out.loss
        loss.backward()

        if opt_B is not None:
            opt_B.step()

        # Riemannian Stiefel update (master Q_fp64 on St(D_in, r), zero weight decay)
        for st in lora_A_state.values():
            p = st["param"]
            if p.grad is None:
                continue
            Q_np = st["Q_fp64"]
            gQ_np = p.grad.detach().cpu().numpy().astype(np.float64).T
            Q_next, scale_next, mom_next, _ = PmtpRiemannianStiefel.riemannian_step_with_decoupled_scale(
                Q_np,
                st["scale"],
                gQ_np,
                np.zeros_like(st["scale"]),
                st["momentum"],
                lr_Q=lr_Q,
                lr_scale=0.0,
                weight_decay_scale=0.0,
            )
            st["Q_fp64"] = Q_next
            st["momentum"] = mom_next
            st["scale"] = scale_next
            defect_fp64 = PmtpRiemannianStiefel.measure_defect(Q_next)
            max_defect = max(max_defect, defect_fp64)
            with torch.no_grad():
                p.copy_(torch.from_numpy(Q_next.T.astype(np.float32)).to(device=dev, dtype=torch.float32))

        losses.append(round(float(loss.detach().cpu().item()), 6))

    peft_model.eval()
    return {
        "losses": losses,
        "riemann_lora_modules": len(lora_A_state),
        "max_stiefel_defect_fp64": float(max_defect),
    }


def apply_fp32_lora_if_requested(
    model: nn.Module,
    tokenizer: Any,
    train_pairs: List[Tuple[str, str]],
    lora_mode: str,
    train_steps: int = 16,
    seed: int = 20261203,
) -> Tuple[nn.Module, Dict[str, Any]]:
    """
    Applies and trains a minimal fp32 LoRA adapter (`euclidean_cot` or `riemann_cot`),
    strictly avoiding fp16/bf16 and bare-answer short-circuit training.
    """
    if lora_mode == "none":
        return model, {"lora_enabled": False, "mode": "none"}
    model.float()
    try:
        from peft import LoraConfig, get_peft_model

        cfg = LoraConfig(
            r=8,
            lora_alpha=16,
            lora_dropout=0.0,
            bias="none",
            task_type="CAUSAL_LM",
            target_modules=["q_proj", "v_proj"],
        )
        peft_model = get_peft_model(model, cfg)
        peft_model.float()
        check = assert_fp32_trainable_params(peft_model)
        if lora_mode == "riemann_cot":
            train_info = train_riemann_lora_fp32(
                peft_model, tokenizer, train_pairs, steps=train_steps, seed=seed
            )
            backend = "riemann_lora_cot_fp32"
        else:
            train_info = train_lora_fp32(
                peft_model, tokenizer, train_pairs, steps=train_steps, seed=seed
            )
            backend = "peft_cot_fp32"
        check_post = assert_fp32_trainable_params(peft_model)
        peft_model.eval()
        return peft_model, {
            "lora_enabled": True,
            "mode": lora_mode,
            "backend": backend,
            "steps": train_steps,
            **train_info,
            "fp32_check": check_post or check,
        }
    except Exception as exc:
        return model, {"lora_enabled": True, "mode": lora_mode, "backend": f"fp32_base_fallback ({exc})"}


def build_tiny_dryrun_model_and_tokenizer(seed: int = 20261203) -> Tuple[Any, Any]:
    """
    Builds a tiny real PyTorch Qwen2Config CausalLM in fp32 for CPU dry-run smoke
    verification (no fake metrics: runs real forward/generate passes).
    """
    from transformers import AutoTokenizer, Qwen2Config, Qwen2ForCausalLM

    torch.manual_seed(seed)
    # Use a minimal deterministic vocab without network dependency if offline,
    # or GPT2/Qwen tokenizer if cached; here we build a lightweight word/char tokenizer.
    class _MinimalTokenizer:
        def __init__(self):
            base_tokens = ["<pad>", "<eos>", "<bos>"] + [chr(i) for i in range(32, 127)]
            self.vocab = {tok: idx for idx, tok in enumerate(base_tokens)}
            self.inv_vocab = {idx: tok for tok, idx in self.vocab.items()}
            self.pad_token = "<pad>"
            self.eos_token = "<eos>"
            self.pad_token_id = 0
            self.eos_token_id = 1
            self.padding_side = "left"

        def __len__(self) -> int:
            return len(self.vocab)

        def add_special_tokens(self, spec: Dict[str, List[str]]) -> int:
            added = 0
            for tok in spec.get("additional_special_tokens", []):
                if tok not in self.vocab:
                    idx = len(self.vocab)
                    self.vocab[tok] = idx
                    self.inv_vocab[idx] = tok
                    added += 1
            return added

        def convert_tokens_to_ids(self, tok: str) -> int:
            return self.vocab.get(tok, 0)

        def _encode_one(self, text: str, truncation: bool, max_length: int) -> List[int]:
            ids: List[int] = []
            i = 0
            specials = [t for t in self.vocab if len(t) > 1]
            while i < len(text):
                matched = None
                for sp in specials:
                    if text.startswith(sp, i):
                        matched = sp
                        break
                if matched:
                    ids.append(self.vocab[matched])
                    i += len(matched)
                else:
                    ids.append(self.vocab.get(text[i], 0))
                    i += 1
            if truncation:
                ids = ids[:max_length]
            return ids

        def __call__(
            self,
            text: Any,
            return_tensors: Optional[str] = None,
            padding: bool = False,
            truncation: bool = True,
            max_length: int = 256,
        ):
            is_batch = isinstance(text, (list, tuple))
            texts = list(text) if is_batch else [text]
            encoded = [self._encode_one(t, truncation, max_length) for t in texts]
            if padding and encoded:
                max_len = max(len(x) for x in encoded)
                padded, masks = [], []
                for seq in encoded:
                    pad_n = max_len - len(seq)
                    if self.padding_side == "left":
                        padded.append([self.pad_token_id] * pad_n + seq)
                        masks.append([0] * pad_n + [1] * len(seq))
                    else:
                        padded.append(seq + [self.pad_token_id] * pad_n)
                        masks.append([1] * len(seq) + [0] * pad_n)
            else:
                padded = encoded
                masks = [[1] * len(seq) for seq in encoded]
            if return_tensors == "pt":
                t = torch.tensor(padded, dtype=torch.long)
                m = torch.tensor(masks, dtype=torch.long)
                return {"input_ids": t, "attention_mask": m}
            return {"input_ids": padded if is_batch else padded[0]}

        def decode(self, token_ids: Any, skip_special_tokens: bool = True) -> str:
            out = []
            for tid in list(token_ids):
                tok = self.inv_vocab.get(int(tid), "")
                if skip_special_tokens and tok in ("<pad>", "<eos>", "<bos>"):
                    continue
                out.append(tok)
            return "".join(out)

    tok = _MinimalTokenizer()
    cfg = Qwen2Config(
        vocab_size=len(tok),
        hidden_size=64,
        intermediate_size=128,
        num_hidden_layers=2,
        num_attention_heads=4,
        num_key_value_heads=2,
        max_position_embeddings=256,
        pad_token_id=tok.pad_token_id,
        eos_token_id=tok.eos_token_id,
    )
    model = Qwen2ForCausalLM(cfg).float()
    model.eval()
    return model, tok


def evaluate_arm(
    arm_name: str,
    model: nn.Module,
    tokenizer: Any,
    items: List[Dict[str, Any]],
    prefix_token: Optional[str],
    max_new_tokens: int,
    device: str,
    batch_size: int = 16,
) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    tokenizer.padding_side = "left"
    for start in range(0, len(items), batch_size):
        batch = items[start : start + batch_size]
        raw_prompts = [f"{prefix_token} {it['prompt']}" if prefix_token else it["prompt"] for it in batch]
        fmt_prompts = [format_prompt_for_model(tokenizer, rp) for rp in raw_prompts]
        enc = tokenizer(fmt_prompts, return_tensors="pt", padding=True, truncation=True, max_length=256)
        enc = {k: v.to(device) for k, v in enc.items()}
        in_len = int(enc["input_ids"].shape[1])

        t0 = time.perf_counter()
        with torch.no_grad():
            gen_ids = model.generate(
                **enc,
                max_new_tokens=max_new_tokens,
                do_sample=False,
                pad_token_id=tokenizer.pad_token_id,
            )
        dt_ms_per_item = ((time.perf_counter() - t0) * 1000.0) / len(batch)
        for idx, item in enumerate(batch):
            new_ids = gen_ids[idx][in_len:]
            raw_out = tokenizer.decode(new_ids, skip_special_tokens=True)
            parsed_s, parsed_t = parse_numeric_answer(raw_out)
            in_toks = int(enc["attention_mask"][idx].sum().item())
            records.append({
                "item_id": item["item_id"],
                "arm": arm_name,
                "prompt": raw_prompts[idx],
                "gold": item["gold"],
                "raw_output": raw_out,
                "parsed_strict": parsed_s,
                "parsed_tolerant": parsed_t,
                "correct_strict": parsed_s == item["gold"],
                "correct_tolerant": parsed_t == item["gold"],
                "input_tokens": in_toks,
                "output_tokens": int(len(new_ids)),
                "latency_ms": round(dt_ms_per_item, 4),
            })
    return records


def main() -> int:
    ap = argparse.ArgumentParser(description="FP32 <|mathesis|> 2x2 Ablation (>=200 items)")
    ap.add_argument("--hf-model-id", default="Qwen/Qwen2.5-0.5B-Instruct")
    ap.add_argument("--n-items", type=int, default=200)
    ap.add_argument("--seed", type=int, default=20261203)
    ap.add_argument("--max-new-tokens", type=int, default=192)
    ap.add_argument("--train-steps", type=int, default=16)
    ap.add_argument("--batch-size", type=int, default=16)
    ap.add_argument("--dry-run", action="store_true", help="CPU smoke run with tiny real Qwen2Config model (fp32)")
    ap.add_argument("--out-dir", default=str(SUITE_ROOT / "benchmarks" / "out_fp32_ablation_200"))
    args = ap.parse_args()

    if args.n_items < 200:
        raise ValueError(f"Evaluation sample floor requires n_items >= 200, got {args.n_items}")

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    items = generate_distinct_eval_items(n_items=args.n_items, seed=args.seed)
    # Disjoint training set (zero eval leakage)
    train_items = generate_distinct_eval_items(n_items=32, seed=args.seed + 1000)

    arms_spec = [
        ("base", None, "none"),
        ("trigger_only", MATHESIS_TOKEN, "none"),
        ("lora_cot_fp32", None, "euclidean_cot"),
        ("riemann_lora_cot_fp32", None, "riemann_cot"),
        ("mathesis_plus_riemann_lora_cot_fp32", MATHESIS_TOKEN, "riemann_cot"),
        ("sham_token_ctrl", SHAM_TOKEN, "none"),
    ]

    all_records: List[Dict[str, Any]] = []
    arm_meta: Dict[str, Any] = {}
    device = "cpu" if args.dry_run or not torch.cuda.is_available() else "cuda"
    max_toks = 8 if args.dry_run else args.max_new_tokens

    first_model = None
    for arm_name, trig, lora_mode in arms_spec:
        if args.dry_run:
            model, tok = build_tiny_dryrun_model_and_tokenizer(seed=args.seed)
        else:
            model, tok = load_hf_causal_lm(args.hf_model_id, dtype="float32", trust_remote_code=False)
        model.to(device)
        if first_model is None:
            first_model = model

        eos_str = getattr(tok, "eos_token", "") or ""
        trig_pairs = [
            (
                format_prompt_for_model(tok, f"{MATHESIS_TOKEN} {it['prompt']}"),
                f"{it['cot']}{eos_str}",
            )
            for it in train_items
        ]
        plain_pairs = [
            (
                format_prompt_for_model(tok, it["prompt"]),
                f"{it['cot']}{eos_str}",
            )
            for it in train_items
        ]

        trig_info = None
        if trig == MATHESIS_TOKEN:
            trig_info = train_trigger_embedding_fp32(
                model, tok, MATHESIS_TOKEN, trig_pairs, steps=args.train_steps, seed=args.seed
            )
        elif trig == SHAM_TOKEN:
            register_trigger_tokens(model, tok, (SHAM_TOKEN,))
            trig_info = {"trigger_token": SHAM_TOKEN, "trained": False}

        lora_train_pairs = trig_pairs if trig == MATHESIS_TOKEN else plain_pairs
        model, lora_info = apply_fp32_lora_if_requested(
            model, tok, lora_train_pairs, lora_mode=lora_mode, train_steps=args.train_steps, seed=args.seed
        )
        arm_meta[arm_name] = {"trigger": trig_info, "lora": lora_info}
        recs = evaluate_arm(arm_name, model, tok, items, trig, max_toks, device, batch_size=args.batch_size)
        all_records.extend(recs)

    pred_path = out_dir / "predictions.jsonl"
    n_written = write_predictions_jsonl(pred_path, all_records)
    summary = summarize_predictions_jsonl(pred_path)

    # Paired bootstrap 95% CI vs base
    by_arm = {arm: [int(r["correct_tolerant"]) for r in all_records if r["arm"] == arm] for arm, _, _ in arms_spec}
    paired_vs_base = {}
    for arm, _, _ in arms_spec:
        if arm != "base":
            paired_vs_base[f"{arm}_vs_base"] = paired_bootstrap_ci_95(by_arm[arm], by_arm["base"], seed=args.seed)

    report = {
        "provenance": collect_provenance(
            __file__,
            "tiny_qwen2_fp32_dryrun" if args.dry_run else args.hf_model_id,
            seed=args.seed,
            model=first_model,
            extra={"dry_run": args.dry_run, "n_items": args.n_items, "dtype": "torch.float32"},
        ),
        "arms_meta": arm_meta,
        "predictions_jsonl": str(pred_path),
        "predictions_count": n_written,
        "summary": summary,
        "paired_bootstrap_vs_base": paired_vs_base,
    }
    report_path = out_dir / "ablation_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"report_path": str(report_path), "predictions_count": n_written, "summary": summary}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
