"""Reproducible T2 Semantic Training & Evaluation Benchmark (Part 2a + Part 1).

Tests real open-weight LLM comprehension via continuous `inputs_embeds` slots
produced by a tokenizer-free `ByteLevelChunkEncoder` (Part 2a), comparing:
  - no_context: Question only (lower-bound control; proves context is needed)
  - text_baseline: Full BPE-tokenized context + question (upper-bound oracle)
  - untrained_polar_wr: Untrained ByteLevelChunkEncoder + frozen polar W_r
  - trained_polar_wr: Trained ByteLevelChunkEncoder + frozen polar W_r (0 LLM params)
  - trained_polar_wr_shuffled_ctx: Shuffled-context control (isolates soft-prompt effect vs real passage info)
  - trained_cocom_lora: Trained ByteLevelChunkEncoder + LoRA + COCOM gate
  - trained_cocom_lora_shuffled_ctx: Shuffled-context control for cocom_lora
  - swap_same_fam: Zero-retraining transfer to Qwen/Qwen2.5-1.5B-Instruct (d_model=896->1536, polar W_r only)
  - swap_cross_fam: Zero-retraining transfer to HuggingFaceTB/SmolLM2-360M-Instruct (d_model=960, polar W_r only)

Follows reproducible-gpu-benchmarking protocol:
  - fp32 weights & adapter training (prevents fp16 divergence for <= 3B models)
  - Deterministic seed + greedy decoding (do_sample=False)
  - Exact provenance (versions, script sha256, model revision/config)
  - Per-item raw outputs in predictions.jsonl + paired bootstrap 95% CI
  - Compact output bundle: result.json, predictions.jsonl, results.tar.gz
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import random
import re
import string
import tarfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F


# ---------------------------------------------------------------------------
# Determinism & Provenance
# ---------------------------------------------------------------------------
def set_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# SQuAD Normalization, EM, F1 & Paired Bootstrap CI
# ---------------------------------------------------------------------------
_ARTICLES_RE = re.compile(r"\b(a|an|the)\b", re.UNICODE)
_PUNC_TABLE = str.maketrans("", "", string.punctuation)


def normalize_answer(s: str) -> str:
    s = s.lower().strip()
    s = s.translate(_PUNC_TABLE)
    s = _ARTICLES_RE.sub(" ", s)
    return " ".join(s.split())


def score_prediction(pred: str, golds: List[str]) -> Dict[str, Any]:
    pred_clean = pred.split("\n")[0].strip()
    pred_norm = normalize_answer(pred_clean)
    best_strict = 0.0
    best_em = 0.0
    best_f1 = 0.0
    best_contains = 0.0
    for g in golds:
        g_clean = g.strip()
        g_norm = normalize_answer(g_clean)
        if pred_clean == g_clean:
            best_strict = 1.0
        if pred_norm == g_norm and g_norm != "":
            best_em = 1.0
        if g_norm and g_norm in pred_norm:
            best_contains = 1.0
        pt = pred_norm.split()
        gt = g_norm.split()
        if not pt or not gt:
            f1 = 1.0 if pt == gt else 0.0
        else:
            common = 0
            g_counts: Dict[str, int] = {}
            for t in gt:
                g_counts[t] = g_counts.get(t, 0) + 1
            for t in pt:
                c = g_counts.get(t, 0)
                if c > 0:
                    common += 1
                    g_counts[t] = c - 1
            if common == 0:
                f1 = 0.0
            else:
                prec = common / len(pt)
                rec = common / len(gt)
                f1 = 2 * prec * rec / (prec + rec)
        if f1 > best_f1:
            best_f1 = f1
    return {
        "pred_clean": pred_clean,
        "em_strict": best_strict,
        "em_norm": best_em,
        "f1": best_f1,
        "contains_ans": best_contains,
    }


def bootstrap_ci(values: List[float], n_boot: int = 5000, seed: int = 20261222) -> Dict[str, float]:
    arr = np.asarray(values, dtype=np.float64)
    if arr.size == 0:
        return {"mean": 0.0, "lo": 0.0, "hi": 0.0}
    if arr.size == 1:
        v = float(arr[0])
        return {"mean": v, "lo": v, "hi": v}
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, arr.size, size=(n_boot, arr.size))
    means = arr[idx].mean(axis=1)
    return {
        "mean": float(arr.mean()),
        "lo": float(np.quantile(means, 0.025)),
        "hi": float(np.quantile(means, 0.975)),
    }


def paired_diff_ci(a: List[float], b: List[float], n_boot: int = 5000, seed: int = 20261222) -> Dict[str, float]:
    diffs = [float(x - y) for x, y in zip(a, b)]
    return bootstrap_ci(diffs, n_boot=n_boot, seed=seed)


# ---------------------------------------------------------------------------
# Frozen Polar Projection W_r in FP64 with Order-4 Newton-Schulz Polish
# ---------------------------------------------------------------------------
def fit_frozen_polar_wr(
    d_in: int,
    d_model: int,
    embed_weight: torch.Tensor,
    ns_polish_steps: int = 2,
) -> Tuple[torch.Tensor, Dict[str, float]]:
    """
    Compute orthonormal W_r in R^{d_in x d_model} aligned to top principal subspace
    of target LLM embed_tokens (W_r W_r^T = I if d_in <= d_model).
    Applies order-4 Newton-Schulz polish in FP64 to push defect down to ~1e-15.
    """
    t0 = time.perf_counter()
    with torch.no_grad():
        compute_dev = embed_weight.device if embed_weight.is_cuda else torch.device("cpu")
        w = embed_weight.detach().to(device=compute_dev, dtype=torch.float64)
        w = w - w.mean(dim=0, keepdim=True)
        cov = ((w.T @ w) / max(1, w.shape[0] - 1)).to(device="cpu", dtype=torch.float64)
        _, eigvecs = torch.linalg.eigh(cov)
        top_k = min(d_in, d_model)
        principal = eigvecs[:, -top_k:].flip(dims=[1]).T  # [top_k, d_model]
        out = torch.zeros((d_in, d_model), dtype=torch.float64)
        out[:top_k, :] = principal
        u, _, vt = torch.linalg.svd(out, full_matrices=False)
        wr64 = u @ vt
        eye = torch.eye(top_k, dtype=torch.float64)
        gram = (wr64 @ wr64.T) if d_in <= d_model else (wr64.T @ wr64)
        defect_svd = float(torch.linalg.norm(gram - eye, ord="fro").item())

        # Order-4 polar polish (Stiefel retraction in FP64)
        for _ in range(ns_polish_steps):
            if d_in <= d_model:
                g = wr64 @ wr64.T
                step = 1.875 * eye - 1.25 * g + 0.375 * (g @ g)
                wr64 = step @ wr64
            else:
                g = wr64.T @ wr64
                step = 1.875 * eye - 1.25 * g + 0.375 * (g @ g)
                wr64 = wr64 @ step
        gram_after = (wr64 @ wr64.T) if d_in <= d_model else (wr64.T @ wr64)
        defect_after = float(torch.linalg.norm(gram_after - eye, ord="fro").item())
        wr32 = wr64.to(torch.float32)
        defect_fp32_cast = float(
            torch.linalg.norm(
                ((wr32.double() @ wr32.double().T) if d_in <= d_model else (wr32.double().T @ wr32.double())) - eye,
                ord="fro",
            ).item()
        )
    ms = (time.perf_counter() - t0) * 1000.0
    stats = {
        "fit_ms": round(ms, 2),
        "defect_fp64_svd": defect_svd,
        "defect_fp64_polished": defect_after,
        "defect_fp32_cast": defect_fp32_cast,
        "d_in": d_in,
        "d_model": d_model,
    }
    return wr32, stats


# ---------------------------------------------------------------------------
# Part 2a: Tokenizer-Free Byte-Level Chunk Encoder (0 BPE)
# ---------------------------------------------------------------------------
def _sinusoidal_pos(max_len: int, dim: int) -> torch.Tensor:
    pos = torch.arange(max_len, dtype=torch.float32).unsqueeze(1)
    div = torch.exp(torch.arange(0, dim, 2, dtype=torch.float32) * (-math.log(10000.0) / dim))
    pe = torch.zeros(max_len, dim, dtype=torch.float32)
    pe[:, 0::2] = torch.sin(pos * div)
    pe[:, 1::2] = torch.cos(pos * div)
    return pe


class ByteLevelChunkEncoder(nn.Module):
    """
    Tokenizer-free UTF-8 byte encoder compressing raw text bytes into `m_slots`
    continuous latent vectors of dimension `d_latent`.
    """

    def __init__(
        self,
        d_latent: int = 128,
        m_slots: int = 16,
        max_bytes: int = 1024,
        n_conv_layers: int = 2,
        n_slot_heads: int = 4,
    ) -> None:
        super().__init__()
        self.d_latent = d_latent
        self.m_slots = m_slots
        self.max_bytes = max_bytes
        self.byte_emb = nn.Embedding(256, d_latent)
        self.register_buffer("pos_enc", _sinusoidal_pos(max_bytes, d_latent), persistent=False)
        self.convs = nn.ModuleList([
            nn.Conv1d(d_latent, d_latent, kernel_size=7, padding=3, groups=d_latent)
            for _ in range(n_conv_layers)
        ])
        self.gates = nn.ModuleList([nn.Linear(d_latent, d_latent) for _ in range(n_conv_layers)])
        self.byte_norms = nn.ModuleList([nn.LayerNorm(d_latent) for _ in range(n_conv_layers)])
        self.slot_queries = nn.Parameter(torch.randn(m_slots, d_latent) * 0.02)
        self.slot_attn = nn.MultiheadAttention(d_latent, n_slot_heads, dropout=0.0, batch_first=True)
        self.slot_ffn = nn.Sequential(
            nn.Linear(d_latent, d_latent * 2),
            nn.GELU(),
            nn.Linear(d_latent * 2, d_latent),
        )
        self.slot_norm1 = nn.LayerNorm(d_latent)
        self.slot_norm2 = nn.LayerNorm(d_latent)
        self.out_norm = nn.LayerNorm(d_latent)

    def forward_single(self, raw_utf8_bytes: bytes, device: torch.device) -> torch.Tensor:
        if not raw_utf8_bytes:
            raw_utf8_bytes = b" "
        data = raw_utf8_bytes[: self.max_bytes]
        byte_ids = torch.tensor(list(data), dtype=torch.long, device=device)  # [L]
        h = self.byte_emb(byte_ids) + self.pos_enc[: byte_ids.shape[0]].to(device)  # [L, D]
        for conv, gate, norm in zip(self.convs, self.gates, self.byte_norms):
            c = conv(h.transpose(0, 1).unsqueeze(0)).squeeze(0).transpose(0, 1)
            g = torch.sigmoid(gate(c))
            h = norm(h + g * torch.tanh(c))
        scores = (self.slot_queries @ h.transpose(0, 1)) / math.sqrt(self.d_latent)  # [m, L]
        attn = torch.softmax(scores, dim=-1)
        slots = (attn @ h).unsqueeze(0)  # [1, m, D]
        s_att, _ = self.slot_attn(slots, slots, slots, need_weights=False)
        slots = self.slot_norm1(slots + s_att)
        slots = self.slot_norm2(slots + self.slot_ffn(slots))
        return self.out_norm(slots.squeeze(0))  # [m, D]


# ---------------------------------------------------------------------------
# Part 1 Adapter Wrapper (Norm-Matched polar_wr vs cocom_lora)
# ---------------------------------------------------------------------------
class T2LatentBridge(nn.Module):
    def __init__(
        self,
        encoder: ByteLevelChunkEncoder,
        wr_frozen: torch.Tensor,
        ref_embed_norm: float,
        mode: str = "polar_wr",
        lora_rank: int = 16,
    ) -> None:
        super().__init__()
        self.encoder = encoder
        self.register_buffer("wr_frozen", wr_frozen.clone())  # [d_bus, d_model]
        self.ref_embed_norm = float(ref_embed_norm)
        self.mode = mode
        d_bus, d_model = wr_frozen.shape
        self.d_bus = d_bus
        self.d_model = d_model
        # Note: scale_factor matches LayerNorm slot norm sqrt(d_bus) -> embed_tokens mean L2 norm
        self.norm_match_scale = self.ref_embed_norm / math.sqrt(d_bus)

        if mode == "cocom_lora":
            self.lora_a = nn.Parameter(torch.randn(d_bus, lora_rank) * 0.02)
            self.lora_b = nn.Parameter(torch.zeros(lora_rank, d_model))
            self.cocom_gate = nn.Parameter(torch.ones(1, d_model) * 1.0)
            self.adapter_params = int(self.lora_a.numel() + self.lora_b.numel() + self.cocom_gate.numel())
        elif mode == "polar_wr":
            self.lora_a = None
            self.lora_b = None
            self.cocom_gate = None
            self.adapter_params = 0
        else:
            raise ValueError(f"Unknown mode: {mode}")

    def encode_to_embeds(self, context_text: str, device: torch.device) -> torch.Tensor:
        slots = self.encoder.forward_single(context_text.encode("utf-8"), device=device)  # [m, d_bus]
        scaled = slots * self.norm_match_scale
        emb = scaled @ self.wr_frozen  # [m, d_model]
        if self.mode == "cocom_lora":
            delta = (scaled @ self.lora_a) @ self.lora_b
            emb = emb * self.cocom_gate + delta
        return emb  # [m, d_model]


# ---------------------------------------------------------------------------
# Model Loading & Forward/Generation Helpers
# ---------------------------------------------------------------------------
def load_causal_lm_fp32(model_id: str, device: torch.device, local_only: bool = False):
    from transformers import AutoModelForCausalLM, AutoTokenizer

    tok = AutoTokenizer.from_pretrained(model_id, trust_remote_code=False, local_files_only=local_only)
    if tok.pad_token_id is None:
        tok.pad_token = tok.eos_token
    try:
        model = AutoModelForCausalLM.from_pretrained(
            model_id, dtype=torch.float32, trust_remote_code=False, local_files_only=local_only
        )
    except TypeError:
        model = AutoModelForCausalLM.from_pretrained(
            model_id, torch_dtype=torch.float32, trust_remote_code=False, local_files_only=local_only
        )
    model.to(device)
    model.eval()
    for p in model.parameters():
        p.requires_grad_(False)
    ref_norm = float(model.get_input_embeddings().weight.detach().float().norm(dim=-1).mean().item())
    return model, tok, ref_norm


def compute_answer_loss(
    model,
    tok,
    prefix_embeds: Optional[torch.Tensor],  # [m, d_model] or None
    prompt_text: str,
    answer_text: str,
    device: torch.device,
) -> Tuple[torch.Tensor, int]:
    embed_layer = model.get_input_embeddings()
    p_ids = tok(prompt_text, add_special_tokens=False, return_tensors="pt").input_ids.to(device)
    a_ids = tok(" " + answer_text.strip(), add_special_tokens=False, return_tensors="pt").input_ids.to(device)
    eos = torch.tensor([[tok.eos_token_id]], dtype=torch.long, device=device)
    a_ids = torch.cat([a_ids, eos], dim=1)
    if a_ids.shape[1] == 0:
        a_ids = eos
    p_emb = embed_layer(p_ids)  # [1, Lp, d]
    a_emb = embed_layer(a_ids)  # [1, La, d]
    parts = []
    n_prefix = 0
    if prefix_embeds is not None:
        parts.append(prefix_embeds.unsqueeze(0))
        n_prefix = prefix_embeds.shape[0]
    parts.extend([p_emb, a_emb])
    full_emb = torch.cat(parts, dim=1)  # [1, T, d]
    out = model(inputs_embeds=full_emb)
    logits = out.logits  # [1, T, V]
    start = n_prefix + p_ids.shape[1]
    La = a_ids.shape[1]
    shift_logits = logits[:, start - 1 : start + La - 1, :].contiguous()
    loss = F.cross_entropy(shift_logits.view(-1, shift_logits.size(-1)), a_ids.view(-1))
    return loss, La


@torch.no_grad()
def greedy_generate(
    model,
    tok,
    prefix_embeds: Optional[torch.Tensor],
    prompt_text: str,
    max_new_tokens: int,
    device: torch.device,
) -> Tuple[str, float]:
    embed_layer = model.get_input_embeddings()
    p_ids = tok(prompt_text, add_special_tokens=False, return_tensors="pt").input_ids.to(device)
    p_emb = embed_layer(p_ids)
    if prefix_embeds is not None:
        full_emb = torch.cat([prefix_embeds.unsqueeze(0), p_emb], dim=1)
    else:
        full_emb = p_emb
    t0 = time.perf_counter()
    gen_ids = model.generate(
        inputs_embeds=full_emb,
        max_new_tokens=max_new_tokens,
        do_sample=False,
        pad_token_id=tok.pad_token_id,
        eos_token_id=tok.eos_token_id,
        attention_mask=torch.ones(full_emb.shape[:2], dtype=torch.long, device=device),
    )
    lat_ms = (time.perf_counter() - t0) * 1000.0
    # Transformers returns only newly generated tokens when inputs_embeds is passed
    text = tok.decode(gen_ids[0], skip_special_tokens=True)
    return text, lat_ms


# ---------------------------------------------------------------------------
# Dataset Loading (Disjoint SQuAD Train/Val or Offline Dry-Run Fixtures)
# ---------------------------------------------------------------------------
def load_dry_run_items() -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    train = [
        {
            "id": "dry_tr_1",
            "context": "In 1998, Maria moved to Cordoba to build a solar telemetry lab powered by three batteries.",
            "question": "Which city did Maria move to?",
            "answers": ["Cordoba"],
        },
        {
            "id": "dry_tr_2",
            "context": "The archival bridge in Valencia opened on July 14 and carries two narrow rail tracks.",
            "question": "How many rail tracks does the bridge carry?",
            "answers": ["two"],
        },
    ]
    val = [
        {
            "id": "dry_va_1",
            "context": "Dr. Sato installed the cryogenic sensor inside Building 7 in Osaka during October.",
            "question": "In which city was the sensor installed?",
            "answers": ["Osaka"],
        },
        {
            "id": "dry_va_2",
            "context": "The copper satellite antenna weighs 42 kilograms and was painted bright amber.",
            "question": "What color was the antenna painted?",
            "answers": ["bright amber", "amber"],
        },
    ]
    return train, val


def load_squad_splits(
    n_train: int,
    n_eval: int,
    max_ctx_bytes: int,
    max_ans_chars: int,
    seed: int,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    from datasets import load_dataset

    ds_tr = load_dataset("rajpurkar/squad", split="train")
    ds_va = load_dataset("rajpurkar/squad", split="validation")

    def _filter(ds, limit: int, unique_ctx: bool) -> List[Dict[str, Any]]:
        idxs = list(range(len(ds)))
        rng = random.Random(seed + (0 if unique_ctx else 7))
        rng.shuffle(idxs)
        items: List[Dict[str, Any]] = []
        seen_ctx = set()
        for i in idxs:
            row = ds[i]
            ctx = row["context"].strip()
            ans_list = [a.strip() for a in row["answers"]["text"] if a.strip()]
            if not ans_list:
                continue
            if len(ctx.encode("utf-8")) > max_ctx_bytes:
                continue
            if len(ans_list[0]) > max_ans_chars:
                continue
            if unique_ctx and ctx in seen_ctx:
                continue
            seen_ctx.add(ctx)
            items.append({
                "id": row["id"],
                "context": ctx,
                "question": row["question"].strip(),
                "answers": ans_list,
            })
            if len(items) >= limit:
                break
        return items

    tr_items = _filter(ds_tr, n_train, unique_ctx=False)
    va_items = _filter(ds_va, n_eval, unique_ctx=True)
    # Enforce zero exact context overlap between train and validation
    tr_ctx = {x["context"] for x in tr_items}
    va_items = [x for x in va_items if x["context"] not in tr_ctx]
    return tr_items, va_items


# ---------------------------------------------------------------------------
# Training & Evaluation Loops
# ---------------------------------------------------------------------------
def train_bridge(
    model,
    tok,
    bridge: T2LatentBridge,
    train_items: List[Dict[str, Any]],
    epochs: int,
    lr: float,
    grad_accum: int,
    device: torch.device,
    seed: int,
) -> Dict[str, Any]:
    set_seed(seed)
    bridge.to(device)
    bridge.train()
    trainable = [p for p in bridge.parameters() if p.requires_grad]
    n_trainable = sum(p.numel() for p in trainable)
    opt = torch.optim.AdamW(trainable, lr=lr, weight_decay=0.01)
    rng = random.Random(seed)
    t0 = time.perf_counter()
    epoch_losses: List[float] = []
    grad_norm_first = None

    for ep in range(epochs):
        order = list(range(len(train_items)))
        rng.shuffle(order)
        opt.zero_grad(set_to_none=True)
        running = 0.0
        steps_in_ep = 0
        for step_i, idx in enumerate(order, 1):
            it = train_items[idx]
            prompt = f"\nQuestion: {it['question']}\nAnswer:"
            prefix = bridge.encode_to_embeds(it["context"], device=device)
            loss, _ = compute_answer_loss(model, tok, prefix, prompt, it["answers"][0], device=device)
            if not torch.isfinite(loss):
                raise RuntimeError(f"NON_FINITE_LOSS at ep={ep} step={step_i} mode={bridge.mode}")
            (loss / grad_accum).backward()
            running += float(loss.item())
            steps_in_ep += 1
            if step_i % grad_accum == 0 or step_i == len(order):
                gn = float(torch.nn.utils.clip_grad_norm_(trainable, 1.0).item())
                if grad_norm_first is None:
                    grad_norm_first = gn
                opt.step()
                opt.zero_grad(set_to_none=True)
        ep_loss = running / max(1, steps_in_ep)
        epoch_losses.append(round(ep_loss, 5))
        print(f"  [train {bridge.mode}] ep={ep+1}/{epochs} loss={ep_loss:.4f} (elapsed={time.perf_counter()-t0:.1f}s)", flush=True)

    bridge.eval()
    return {
        "mode": bridge.mode,
        "encoder_params": int(sum(p.numel() for p in bridge.encoder.parameters())),
        "adapter_params": int(bridge.adapter_params),
        "total_trainable_params": int(n_trainable),
        "epochs": epochs,
        "lr": lr,
        "grad_accum": grad_accum,
        "grad_norm_first": round(grad_norm_first or 0.0, 6),
        "epoch_losses": epoch_losses,
        "train_seconds": round(time.perf_counter() - t0, 2),
    }


def evaluate_arm(
    arm_name: str,
    model,
    tok,
    eval_items: List[Dict[str, Any]],
    bridge: Optional[T2LatentBridge],
    use_text_context: bool,
    max_new_tokens: int,
    device: torch.device,
    shuffle_context: bool = False,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    t0 = time.perf_counter()
    records: List[Dict[str, Any]] = []
    nlls, ems_s, ems_n, f1s, conts, lats, ctx_toks = [], [], [], [], [], [], []
    slot_norms = []
    n_items = len(eval_items)
    for idx, it in enumerate(eval_items):
        ctx_text = eval_items[(idx + 1) % n_items]["context"] if (shuffle_context and n_items > 1) else it["context"]
        if use_text_context:
            prompt = f"Context: {ctx_text}\nQuestion: {it['question']}\nAnswer:"
            prefix = None
        else:
            prompt = f"\nQuestion: {it['question']}\nAnswer:"
            prefix = None
            if bridge is not None:
                with torch.no_grad():
                    prefix = bridge.encode_to_embeds(ctx_text, device=device)
                    slot_norms.append(float(prefix.norm(dim=-1).mean().item()))

        c_tok = len(tok(ctx_text, add_special_tokens=False).input_ids)
        ctx_toks.append(c_tok)
        with torch.no_grad():
            nll, _ = compute_answer_loss(model, tok, prefix, prompt, it["answers"][0], device=device)
            nll_val = float(nll.item())
        pred_raw, lat_ms = greedy_generate(model, tok, prefix, prompt, max_new_tokens, device=device)
        sc = score_prediction(pred_raw, it["answers"])
        nlls.append(nll_val)
        ems_s.append(sc["em_strict"])
        ems_n.append(sc["em_norm"])
        f1s.append(sc["f1"])
        conts.append(sc["contains_ans"])
        lats.append(lat_ms)
        records.append({
            "arm": arm_name,
            "id": it["id"],
            "question": it["question"],
            "golds": it["answers"],
            "pred_raw": pred_raw,
            "pred_clean": sc["pred_clean"],
            "nll": round(nll_val, 5),
            "em_strict": sc["em_strict"],
            "em_norm": sc["em_norm"],
            "f1": round(sc["f1"], 5),
            "contains_ans": sc["contains_ans"],
            "latency_ms": round(lat_ms, 2),
            "bpe_ctx_tokens": c_tok,
        })

    mean_ctx_tok = float(np.mean(ctx_toks)) if ctx_toks else 0.0
    m_slots = bridge.encoder.m_slots if bridge is not None else 0
    summary = {
        "arm": arm_name,
        "n_eval": len(eval_items),
        "nll": bootstrap_ci(nlls),
        "em_strict": bootstrap_ci(ems_s),
        "em_norm": bootstrap_ci(ems_n),
        "f1": bootstrap_ci(f1s),
        "contains_ans": bootstrap_ci(conts),
        "latency_ms_mean": round(float(np.mean(lats)), 2),
        "latency_ms_median": round(float(np.median(lats)), 2),
        "mean_bpe_ctx_tokens": round(mean_ctx_tok, 2),
        "latent_slots": m_slots,
        "ctx_compression_ratio": round(mean_ctx_tok / m_slots, 2) if m_slots > 0 else 1.0,
        "mean_prefix_embed_norm": round(float(np.mean(slot_norms)), 4) if slot_norms else None,
        "eval_seconds": round(time.perf_counter() - t0, 2),
    }
    print(
        f"  [eval {arm_name}] n={len(eval_items)} nll={summary['nll']['mean']:.3f} "
        f"em={summary['em_norm']['mean']*100:.1f}% f1={summary['f1']['mean']*100:.1f}% "
        f"contains={summary['contains_ans']['mean']*100:.1f}% lat={summary['latency_ms_mean']:.1f}ms",
        flush=True,
    )
    return summary, records


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model-id", default="Qwen/Qwen2.5-0.5B-Instruct")
    ap.add_argument("--swap-same-fam", default="Qwen/Qwen2.5-1.5B-Instruct")
    ap.add_argument("--swap-cross-fam", default="HuggingFaceTB/SmolLM2-360M-Instruct")
    ap.add_argument("--skip-swap", action="store_true")
    ap.add_argument("--d-bus", type=int, default=128)
    ap.add_argument("--m-slots", type=int, default=16)
    ap.add_argument("--lora-rank", type=int, default=16)
    ap.add_argument("--n-train", type=int, default=1500)
    ap.add_argument("--n-eval", type=int, default=120)
    ap.add_argument("--max-ctx-bytes", type=int, default=900)
    ap.add_argument("--max-ans-chars", type=int, default=48)
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--grad-accum", type=int, default=8)
    ap.add_argument("--max-new-tokens", type=int, default=20)
    ap.add_argument("--seed", type=int, default=20261222)
    ap.add_argument("--out-dir", default=".")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    set_seed(args.seed)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    device = torch.device("cuda" if torch.cuda.is_available() and not args.dry_run else "cpu")

    import transformers
    provenance = {
        "script_path": os.path.abspath(__file__),
        "script_sha256": file_sha256(__file__),
        "python": platform.python_version(),
        "torch": torch.__version__,
        "transformers": transformers.__version__,
        "numpy": np.__version__,
        "device": str(device),
        "gpu_name": torch.cuda.get_device_name(0) if device.type == "cuda" else None,
        "dtype": "float32",
        "decoding": "greedy (do_sample=False)",
        "args": vars(args),
        "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    print("=== T2 SEMANTIC BENCHMARK PROVENANCE ===", flush=True)
    print(json.dumps(provenance, indent=2), flush=True)

    # Load datasets
    if args.dry_run:
        train_items, eval_items = load_dry_run_items()
        args.n_train = len(train_items)
        args.n_eval = len(eval_items)
    else:
        train_items, eval_items = load_squad_splits(
            n_train=args.n_train,
            n_eval=args.n_eval,
            max_ctx_bytes=args.max_ctx_bytes,
            max_ans_chars=args.max_ans_chars,
            seed=args.seed,
        )
    print(f"Loaded train={len(train_items)} eval={len(eval_items)} (disjoint contexts)", flush=True)

    # Load primary open-weight LLM (fp32)
    model, tok, ref_norm = load_causal_lm_fp32(args.model_id, device=device, local_only=args.dry_run)
    emb_w = model.get_input_embeddings().weight
    wr32, wr_stats = fit_frozen_polar_wr(args.d_bus, emb_w.shape[1], emb_w, ns_polish_steps=2)
    print(f"Primary model ref_embed_norm={ref_norm:.4f} | polar_wr={wr_stats}", flush=True)

    all_records: List[Dict[str, Any]] = []
    summaries: Dict[str, Dict[str, Any]] = {}
    training_logs: Dict[str, Any] = {}

    def _run_eval(name: str, m, t, br, use_txt: bool, shuffle_ctx: bool = False):
        s, recs = evaluate_arm(name, m, t, eval_items, br, use_txt, args.max_new_tokens, device, shuffle_context=shuffle_ctx)
        summaries[name] = s
        all_records.extend(recs)

    # Arm 0 & 1: Baselines
    _run_eval("no_context", model, tok, None, False)
    _run_eval("text_baseline", model, tok, None, True)

    # Arm 2: Untrained polar_wr (negative control)
    set_seed(args.seed)
    enc_untrained = ByteLevelChunkEncoder(d_latent=args.d_bus, m_slots=args.m_slots)
    br_untrained = T2LatentBridge(enc_untrained, wr32, ref_norm, mode="polar_wr").to(device)
    br_untrained.eval()
    _run_eval("untrained_polar_wr", model, tok, br_untrained, False)

    # Arm 3: Trained polar_wr (0 LLM-side params — instant swap) + shuffled-context control
    set_seed(args.seed)
    enc_polar = ByteLevelChunkEncoder(d_latent=args.d_bus, m_slots=args.m_slots)
    br_polar = T2LatentBridge(enc_polar, wr32, ref_norm, mode="polar_wr")
    training_logs["trained_polar_wr"] = train_bridge(
        model, tok, br_polar, train_items, args.epochs, args.lr, args.grad_accum, device, args.seed
    )
    _run_eval("trained_polar_wr", model, tok, br_polar, False)
    _run_eval("trained_polar_wr_shuffled_ctx", model, tok, br_polar, False, shuffle_ctx=True)

    # Arm 4: Trained cocom_lora (LoRA residual + COCOM gate) + shuffled-context control
    set_seed(args.seed)
    enc_cocom = ByteLevelChunkEncoder(d_latent=args.d_bus, m_slots=args.m_slots)
    br_cocom = T2LatentBridge(enc_cocom, wr32, ref_norm, mode="cocom_lora", lora_rank=args.lora_rank)
    training_logs["trained_cocom_lora"] = train_bridge(
        model, tok, br_cocom, train_items, args.epochs, args.lr, args.grad_accum, device, args.seed
    )
    _run_eval("trained_cocom_lora", model, tok, br_cocom, False)
    _run_eval("trained_cocom_lora_shuffled_ctx", model, tok, br_cocom, False, shuffle_ctx=True)

    # Save trained polar encoder state before swap tests
    polar_enc_state = {k: v.detach().cpu().clone() for k, v in br_polar.encoder.state_dict().items()}
    enc_pt_path = out_dir / "polar_encoder_state.pt"
    torch.save(polar_enc_state, enc_pt_path)

    # Free primary model memory before loading swap models
    swap_stats: Dict[str, Any] = {}
    if not args.skip_swap and not args.dry_run:
        del model, tok
        if device.type == "cuda":
            torch.cuda.empty_cache()

        for swap_key, swap_id in [
            ("swap_same_fam", args.swap_same_fam),
            ("swap_cross_fam", args.swap_cross_fam),
        ]:
            if not swap_id:
                continue
            print(f"\n=== HOT-SWAP ZERO-RETRAINING TEST: {swap_key} ({swap_id}) ===", flush=True)
            try:
                m_sw, t_sw, rn_sw = load_causal_lm_fp32(swap_id, device=device, local_only=False)
                wr_sw, wr_sw_stats = fit_frozen_polar_wr(args.d_bus, m_sw.get_input_embeddings().weight.shape[1], m_sw.get_input_embeddings().weight, ns_polish_steps=2)
                swap_stats[swap_key] = {"model_id": swap_id, "ref_embed_norm": round(rn_sw, 4), "polar_wr": wr_sw_stats}
                _run_eval(f"{swap_key}_no_context", m_sw, t_sw, None, False)
                _run_eval(f"{swap_key}_text_baseline", m_sw, t_sw, None, True)
                enc_sw = ByteLevelChunkEncoder(d_latent=args.d_bus, m_slots=args.m_slots)
                enc_sw.load_state_dict(polar_enc_state)
                br_sw = T2LatentBridge(enc_sw, wr_sw, rn_sw, mode="polar_wr").to(device)
                br_sw.eval()
                _run_eval(f"{swap_key}_polar_wr_zero_retrain", m_sw, t_sw, br_sw, False)
                _run_eval(f"{swap_key}_polar_wr_shuffled_ctx", m_sw, t_sw, br_sw, False, shuffle_ctx=True)
                del m_sw, t_sw, br_sw
                if device.type == "cuda":
                    torch.cuda.empty_cache()
            except Exception as e:
                print(f"  [swap {swap_key}] ERROR: {e}", flush=True)
                swap_stats[swap_key] = {"model_id": swap_id, "error": str(e)}

    # Paired Bootstrap 95% CIs (F1, EM_norm, NLL)
    by_arm: Dict[str, List[Dict[str, Any]]] = {}
    for r in all_records:
        by_arm.setdefault(r["arm"], []).append(r)

    def _pair(a: str, b: str, metric: str) -> Optional[Dict[str, float]]:
        if a not in by_arm or b not in by_arm:
            return None
        va = [x[metric] for x in by_arm[a]]
        vb = [x[metric] for x in by_arm[b]]
        return paired_diff_ci(va, vb, seed=args.seed)

    paired_comparisons = {}
    for a, b in [
        ("trained_polar_wr", "untrained_polar_wr"),
        ("trained_polar_wr", "no_context"),
        ("trained_polar_wr", "trained_polar_wr_shuffled_ctx"),
        ("trained_cocom_lora", "trained_polar_wr"),
        ("trained_cocom_lora", "untrained_polar_wr"),
        ("trained_cocom_lora", "trained_cocom_lora_shuffled_ctx"),
        ("trained_polar_wr", "text_baseline"),
        ("trained_cocom_lora", "text_baseline"),
        ("swap_same_fam_polar_wr_zero_retrain", "swap_same_fam_no_context"),
        ("swap_same_fam_polar_wr_zero_retrain", "swap_same_fam_polar_wr_shuffled_ctx"),
        ("swap_cross_fam_polar_wr_zero_retrain", "swap_cross_fam_no_context"),
        ("swap_cross_fam_polar_wr_zero_retrain", "swap_cross_fam_polar_wr_shuffled_ctx"),
    ]:
        if a in by_arm and b in by_arm:
            paired_comparisons[f"{a}__minus__{b}"] = {
                "nll": _pair(a, b, "nll"),
                "em_norm": _pair(a, b, "em_norm"),
                "f1": _pair(a, b, "f1"),
                "contains_ans": _pair(a, b, "contains_ans"),
            }

    # Save compact outputs
    pred_path = out_dir / "predictions.jsonl"
    with open(pred_path, "w", encoding="utf-8") as f:
        for r in all_records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    result = {
        "provenance": provenance,
        "primary_polar_wr": {"ref_embed_norm": round(ref_norm, 4), **wr_stats},
        "training_logs": training_logs,
        "summaries": summaries,
        "swap_stats": swap_stats,
        "paired_comparisons_95ci": paired_comparisons,
        "finished_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    res_path = out_dir / "result.json"
    res_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")

    # Compact tarball
    tar_path = out_dir / "results.tar.gz"
    with tarfile.open(tar_path, "w:gz") as tf:
        tf.add(res_path, arcname="result.json")
        tf.add(pred_path, arcname="predictions.jsonl")
        if enc_pt_path.exists():
            tf.add(enc_pt_path, arcname="polar_encoder_state.pt")

    print("\n=== DONE ===", flush=True)
    print(f"Wrote: {res_path} ({res_path.stat().st_size} B), {pred_path} ({pred_path.stat().st_size} B), {tar_path} ({tar_path.stat().st_size} B)", flush=True)


if __name__ == "__main__":
    main()
