#!/usr/bin/env python3
"""
POLYDIM T2 Semantic Benchmark v3 (Anti-Collapse Hardened, Self-Contained)
========================================================================
Root-cause fixes over v2 (Kaggle Tesla T4 `1a38b924...`, where trained
`polar_wr` and `cocom_lora` collapsed to cos(z_i, z_j) = 0.9998):
  1. Prefix-collapse diagnostics every epoch (`prefix_cos_mean`, `rel_diff`).
  2. Diversity anti-collapse loss: L_div = mean_{i!=j} relu(cos(z_i, z_j) - 0.35)^2
     plus contrastive shuffle-margin loss: L_shuf = relu(margin - (nll_shuf - nll_true)).
  3. Teacher logit distillation (KL on answer tokens vs `text_baseline` teacher).
  4. Architecture ablation separating:
       - `byte_polar_wr_v3`: upgraded tokenizer-free multi-scale byte encoder (d=128, m=32)
       - `byte_cocom_lora_v3`: same encoder + unconstrained LoRA adapter
       - `chunk_pool_polar_wr`: target-embed chunk pooling -> frozen polar W_R (isolates
         whether failure was byte->word bottleneck vs Stiefel W_R projection)
  5. Honest paired 95% bootstrap CIs (true vs shuffled_ctx, vs no_context, vs text_baseline)
     and exact FP64 Newton-Schulz order-4 Stiefel defect reporting.
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import math
import os
import random
import re
import string
import tarfile
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F


# ---------------------------------------------------------------------------
# Reproducibility, Scoring & Stats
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


def normalize_answer(s: str) -> str:
    s = s.lower()
    s = "".join(ch for ch in s if ch not in string.punctuation)
    s = re.sub(r"\b(a|an|the)\b", " ", s)
    return " ".join(s.split())


def score_prediction(pred: str, golds: List[str]) -> Dict[str, Any]:
    pred_clean = pred.strip().split("\n")[0].strip()
    p_norm = normalize_answer(pred_clean)
    em_strict = max((1.0 if pred_clean == g.strip() else 0.0) for g in golds)
    em_norm = max((1.0 if p_norm == normalize_answer(g) else 0.0) for g in golds)
    contains = max((1.0 if normalize_answer(g) and normalize_answer(g) in p_norm else 0.0) for g in golds)
    p_toks = p_norm.split()
    best_f1 = 0.0
    for g in golds:
        g_toks = normalize_answer(g).split()
        if not p_toks and not g_toks:
            best_f1 = max(best_f1, 1.0)
            continue
        if not p_toks or not g_toks:
            continue
        common = collections.Counter(p_toks) & collections.Counter(g_toks)
        num_same = sum(common.values())
        if num_same == 0:
            continue
        prec = num_same / len(p_toks)
        rec = num_same / len(g_toks)
        best_f1 = max(best_f1, (2 * prec * rec) / (prec + rec))
    return {
        "pred_clean": pred_clean,
        "em_strict": em_strict,
        "em_norm": em_norm,
        "f1": best_f1,
        "contains_ans": contains,
    }


def bootstrap_ci(values: List[float], n_boot: int = 3000, seed: int = 20261222) -> Dict[str, float]:
    arr = np.asarray(values, dtype=np.float64)
    n = len(arr)
    if n == 0:
        return {"mean": float("nan"), "lo": float("nan"), "hi": float("nan")}
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(n_boot, n))
    means = arr[idx].mean(axis=1)
    return {
        "mean": float(arr.mean()),
        "lo": float(np.percentile(means, 2.5)),
        "hi": float(np.percentile(means, 97.5)),
    }


def paired_diff_ci(a: List[float], b: List[float], n_boot: int = 3000, seed: int = 20261222) -> Dict[str, float]:
    diff = np.asarray(a, dtype=np.float64) - np.asarray(b, dtype=np.float64)
    return bootstrap_ci(diff.tolist(), n_boot=n_boot, seed=seed)


# ---------------------------------------------------------------------------
# Frozen Polar W_R with FP64 Newton-Schulz Order-4 Polishing
# ---------------------------------------------------------------------------
def fit_frozen_polar_wr(
    embed_weight: torch.Tensor,
    d_in: int,
    seed: int = 20261222,
    polish_iters: int = 4,
) -> Tuple[torch.Tensor, Dict[str, Any]]:
    t0 = time.perf_counter()
    with torch.no_grad():
        w_emb = embed_weight.detach().to(dtype=torch.float64, device="cpu")
        _, d_model = w_emb.shape
        n_samp = min(w_emb.shape[0], 4096)
        gen = torch.Generator(device="cpu").manual_seed(seed)
        idx = torch.randperm(w_emb.shape[0], generator=gen)[:n_samp]
        x = w_emb[idx] - w_emb[idx].mean(dim=0, keepdim=True)
        _, _, vh = torch.linalg.svd(x, full_matrices=False)
        q_raw = vh[:d_in, :].T.contiguous()  # [d_model, d_in]
        ident = torch.eye(d_in, dtype=torch.float64)
        defect_svd = float(torch.linalg.matrix_norm(q_raw.T @ q_raw - ident, ord="fro").item())

        q = q_raw.clone()
        # Order-4 Newton-Schulz / polar polish: Q <- Q * (15/8 I - 10/8 G + 3/8 G^2)
        for _ in range(polish_iters):
            g = q.T @ q
            q = q @ (1.875 * ident - 1.25 * g + 0.375 * (g @ g))
        defect_pol = float(torch.linalg.matrix_norm(q.T @ q - ident, ord="fro").item())
        wr_fp32 = q.T.to(dtype=torch.float32).contiguous()  # [d_in, d_model]
        g32 = (wr_fp32 @ wr_fp32.T).to(dtype=torch.float64)
        defect_f32 = float(torch.linalg.matrix_norm(g32 - ident, ord="fro").item())
    return wr_fp32, {
        "fit_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        "d_in": int(d_in),
        "d_model": int(d_model),
        "defect_fp64_svd": defect_svd,
        "defect_fp64_polished": defect_pol,
        "defect_fp32_cast": defect_f32,
    }


# ---------------------------------------------------------------------------
# Encoders: (A) Multi-Scale Byte Encoder v3 & (B) Chunk Embed Pooler
# ---------------------------------------------------------------------------
def _sinusoidal_pos(max_len: int, dim: int) -> torch.Tensor:
    pe = torch.zeros(max_len, dim, dtype=torch.float32)
    pos = torch.arange(0, max_len, dtype=torch.float32).unsqueeze(1)
    div = torch.exp(torch.arange(0, dim, 2, dtype=torch.float32) * (-math.log(10000.0) / dim))
    pe[:, 0::2] = torch.sin(pos * div)
    pe[:, 1::2] = torch.cos(pos * div)
    return pe


class MultiScaleByteEncoderV3(nn.Module):
    """
    Upgraded tokenizer-free UTF-8 encoder with:
      - Multi-scale depthwise convolutions (k=3, 7, 15) for subword/word span capture.
      - Contiguous chunk pooling into m_slots (preserving positional order!) fused with
        learned cross-attention slot queries so slots cannot trivially collapse to a single vector.
      - 2-layer slot self-attention + FFN.
    """

    def __init__(self, d_latent: int = 128, m_slots: int = 32, max_bytes: int = 900, n_heads: int = 4) -> None:
        super().__init__()
        self.d_latent = d_latent
        self.m_slots = m_slots
        self.max_bytes = max_bytes
        self.byte_emb = nn.Embedding(256, d_latent)
        self.register_buffer("pos_enc", _sinusoidal_pos(max_bytes, d_latent), persistent=False)
        self.conv3 = nn.Conv1d(d_latent, d_latent, kernel_size=3, padding=1, groups=d_latent)
        self.conv7 = nn.Conv1d(d_latent, d_latent, kernel_size=7, padding=3, groups=d_latent)
        self.conv15 = nn.Conv1d(d_latent, d_latent, kernel_size=15, padding=7, groups=d_latent)
        self.conv_mix = nn.Linear(d_latent * 3, d_latent)
        self.norm_b = nn.LayerNorm(d_latent)
        self.slot_queries = nn.Parameter(torch.randn(m_slots, d_latent) * 0.05)
        self.attn_mix = nn.Parameter(torch.tensor(0.5))
        self.slot_attn1 = nn.MultiheadAttention(d_latent, n_heads, dropout=0.0, batch_first=True)
        self.slot_norm1 = nn.LayerNorm(d_latent)
        self.slot_ffn = nn.Sequential(
            nn.Linear(d_latent, d_latent * 2),
            nn.GELU(),
            nn.Linear(d_latent * 2, d_latent),
        )
        self.slot_norm2 = nn.LayerNorm(d_latent)
        self.out_norm = nn.LayerNorm(d_latent)

    def forward_single(self, raw_utf8_bytes: bytes, device: torch.device) -> torch.Tensor:
        if not raw_utf8_bytes:
            raw_utf8_bytes = b" "
        data = raw_utf8_bytes[: self.max_bytes]
        b_ids = torch.tensor(list(data), dtype=torch.long, device=device)
        h = self.byte_emb(b_ids) + self.pos_enc[: b_ids.shape[0]].to(device)  # [L, D]
        ht = h.transpose(0, 1).unsqueeze(0)  # [1, D, L]
        ms = torch.cat([self.conv3(ht), self.conv7(ht), self.conv15(ht)], dim=1)  # [1, 3D, L]
        h = self.norm_b(h + F.gelu(self.conv_mix(ms.squeeze(0).transpose(0, 1))))
        # Ordered adaptive chunk pool: preserves local span content inside every slot
        pooled = F.adaptive_avg_pool1d(h.transpose(0, 1).unsqueeze(0), self.m_slots).squeeze(0).transpose(0, 1)
        # Cross-attention refinement
        scores = (self.slot_queries @ h.transpose(0, 1)) / math.sqrt(self.d_latent)
        attn_slots = torch.softmax(scores, dim=-1) @ h
        alpha = torch.sigmoid(self.attn_mix)
        slots = ((1.0 - alpha) * pooled + alpha * attn_slots).unsqueeze(0)  # [1, m, D]
        s_att, _ = self.slot_attn1(slots, slots, slots, need_weights=False)
        slots = self.slot_norm1(slots + s_att)
        slots = self.slot_norm2(slots + self.slot_ffn(slots))
        return self.out_norm(slots.squeeze(0))  # [m, D]


class ChunkEmbedPoolEncoder(nn.Module):
    """
    Ablation encoder: pools the target LLM's OWN frozen token embeddings into m_slots
    and projects via a small residual adapter into d_latent (before frozen polar W_R).
    Isolates byte->word bottleneck from Stiefel projection bottleneck.
    """

    def __init__(self, embed_layer: nn.Embedding, tok, wr_init: torch.Tensor, m_slots: int = 32, max_ctx_tokens: int = 256) -> None:
        super().__init__()
        # Store read-only copy of tokens weight as non-trainable helper reference
        self.tok = tok
        self._embed_ref = [embed_layer]  # avoid duplicating full LM weights in state_dict
        self.m_slots = m_slots
        self.max_ctx_tokens = max_ctx_tokens
        d_latent, d_model = wr_init.shape
        self.d_latent = d_latent
        # Initialize projection from W_R^T (exact linear pseudoinverse on subspace!)
        self.proj = nn.Linear(d_model, d_latent, bias=False)
        with torch.no_grad():
            self.proj.weight.copy_(wr_init.float())
        self.mix = nn.Sequential(
            nn.LayerNorm(d_latent),
            nn.Linear(d_latent, d_latent * 2),
            nn.GELU(),
            nn.Linear(d_latent * 2, d_latent),
        )
        self.out_norm = nn.LayerNorm(d_latent)

    def forward_single(self, text: str, device: torch.device) -> torch.Tensor:
        with torch.no_grad():
            ids = self.tok(text, add_special_tokens=False, truncation=True, max_length=self.max_ctx_tokens, return_tensors="pt").input_ids.to(device)
            if ids.shape[1] == 0:
                ids = torch.tensor([[self.tok.eos_token_id or 0]], dtype=torch.long, device=device)
            emb = self._embed_ref[0](ids).detach()  # [1, L, d_model]
            pooled = F.adaptive_avg_pool1d(emb.transpose(1, 2), self.m_slots).transpose(1, 2).squeeze(0)  # [m, d_model]
        z = self.proj(pooled)
        z = z + 0.25 * self.mix(z)
        return self.out_norm(z)


class T2BridgeV3(nn.Module):
    def __init__(
        self,
        encoder: nn.Module,
        wr_frozen: torch.Tensor,
        ref_embed_norm: float,
        mode: str = "byte_polar_wr_v3",
        lora_rank: int = 16,
    ) -> None:
        super().__init__()
        self.encoder = encoder
        self.register_buffer("wr_frozen", wr_frozen.clone())
        self.ref_embed_norm = float(ref_embed_norm)
        self.mode = mode
        d_bus, d_model = wr_frozen.shape
        self.norm_match_scale = self.ref_embed_norm / math.sqrt(d_bus)
        self.is_text_encoder = isinstance(encoder, ChunkEmbedPoolEncoder)

        if "cocom_lora" in mode:
            self.lora_a = nn.Parameter(torch.randn(d_bus, lora_rank) * 0.02)
            self.lora_b = nn.Parameter(torch.zeros(lora_rank, d_model))
            self.cocom_gate = nn.Parameter(torch.ones(1, d_model))
            self.adapter_params = int(self.lora_a.numel() + self.lora_b.numel() + self.cocom_gate.numel())
        else:
            self.lora_a = None
            self.lora_b = None
            self.cocom_gate = None
            self.adapter_params = 0

    def encode_latent(self, context_text: str, device: torch.device) -> torch.Tensor:
        if self.is_text_encoder:
            return self.encoder.forward_single(context_text, device=device)
        return self.encoder.forward_single(context_text.encode("utf-8"), device=device)

    def project_to_embeds(self, slots: torch.Tensor) -> torch.Tensor:
        scaled = slots * self.norm_match_scale
        emb = scaled @ self.wr_frozen
        if self.lora_a is not None:
            emb = emb * self.cocom_gate + (scaled @ self.lora_a) @ self.lora_b
        return emb

    def encode_to_embeds(self, context_text: str, device: torch.device) -> Tuple[torch.Tensor, torch.Tensor]:
        slots = self.encode_latent(context_text, device=device)
        return self.project_to_embeds(slots), slots


# ---------------------------------------------------------------------------
# Diagnostics: Prefix Mode-Collapse Check
# ---------------------------------------------------------------------------
@torch.no_grad()
def measure_prefix_diversity(bridge: T2BridgeV3, contexts: List[str], device: torch.device) -> Dict[str, float]:
    bridge.eval()
    zs = [bridge.encode_latent(c, device=device).flatten().float() for c in contexts[:16]]
    if len(zs) < 2:
        return {"cos_mean": 0.0, "cos_max": 0.0, "rel_diff_mean": 0.0, "norm_mean": float(zs[0].norm()) if zs else 0.0}
    mat = torch.stack(zs, dim=0)  # [N, m*d]
    norms = mat.norm(dim=1, keepdim=True).clamp_min(1e-8)
    unit = mat / norms
    sim = unit @ unit.T
    tri = torch.triu_indices(sim.shape[0], sim.shape[1], offset=1)
    cos_vals = sim[tri[0], tri[1]]
    diffs = []
    for i in range(len(zs)):
        for j in range(i + 1, len(zs)):
            diffs.append(float((zs[i] - zs[j]).norm() / zs[i].norm().clamp_min(1e-8)))
    return {
        "cos_mean": round(float(cos_vals.mean().item()), 6),
        "cos_max": round(float(cos_vals.max().item()), 6),
        "rel_diff_mean": round(float(np.mean(diffs)), 6),
        "norm_mean": round(float(norms.mean().item()), 4),
    }


# ---------------------------------------------------------------------------
# LM Loading, Loss, Distillation, Generation
# ---------------------------------------------------------------------------
def load_causal_lm_fp32(model_id: str, device: torch.device, local_only: bool = False):
    from transformers import AutoModelForCausalLM, AutoTokenizer

    tok = AutoTokenizer.from_pretrained(model_id, trust_remote_code=False, local_files_only=local_only)
    if tok.pad_token_id is None:
        tok.pad_token_id = tok.eos_token_id
    try:
        model = AutoModelForCausalLM.from_pretrained(model_id, dtype=torch.float32, trust_remote_code=False, local_files_only=local_only)
    except TypeError:
        model = AutoModelForCausalLM.from_pretrained(model_id, torch_dtype=torch.float32, trust_remote_code=False, local_files_only=local_only)
    model.to(device)
    model.eval()
    for p in model.parameters():
        p.requires_grad_(False)
    ref_norm = float(model.get_input_embeddings().weight.detach().float().norm(dim=-1).mean().item())
    return model, tok, ref_norm


def forward_answer_logits(
    model,
    tok,
    prefix_embeds: Optional[torch.Tensor],
    prompt_text: str,
    answer_text: str,
    device: torch.device,
) -> Tuple[torch.Tensor, torch.Tensor]:
    embed_layer = model.get_input_embeddings()
    p_ids = tok(prompt_text, add_special_tokens=False, return_tensors="pt").input_ids.to(device)
    a_ids = tok(" " + answer_text.strip(), add_special_tokens=False, return_tensors="pt").input_ids.to(device)
    eos = torch.tensor([[tok.eos_token_id]], dtype=torch.long, device=device)
    a_ids = torch.cat([a_ids, eos], dim=1)
    p_emb = embed_layer(p_ids)
    a_emb = embed_layer(a_ids)
    parts = [prefix_embeds.unsqueeze(0), p_emb, a_emb] if prefix_embeds is not None else [p_emb, a_emb]
    n_prefix = prefix_embeds.shape[0] if prefix_embeds is not None else 0
    out = model(inputs_embeds=torch.cat(parts, dim=1))
    start = n_prefix + p_ids.shape[1]
    La = a_ids.shape[1]
    shift_logits = out.logits[:, start - 1 : start + La - 1, :].contiguous()
    return shift_logits.squeeze(0), a_ids.squeeze(0)


@torch.no_grad()
def greedy_generate(model, tok, prefix_embeds: Optional[torch.Tensor], prompt_text: str, max_new_tokens: int, device: torch.device) -> Tuple[str, float]:
    t0 = time.perf_counter()
    embed_layer = model.get_input_embeddings()
    p_ids = tok(prompt_text, add_special_tokens=False, return_tensors="pt").input_ids.to(device)
    p_emb = embed_layer(p_ids)
    full_emb = torch.cat([prefix_embeds.unsqueeze(0), p_emb], dim=1) if prefix_embeds is not None else p_emb
    gen_ids: List[int] = []
    past_kv = None
    cur_emb = full_emb
    for _ in range(max_new_tokens):
        out = model(inputs_embeds=cur_emb, past_key_values=past_kv, use_cache=True)
        past_kv = out.past_key_values
        next_id = int(torch.argmax(out.logits[:, -1, :], dim=-1).item())
        if next_id == tok.eos_token_id:
            break
        gen_ids.append(next_id)
        cur_emb = embed_layer(torch.tensor([[next_id]], dtype=torch.long, device=device))
    text = tok.decode(gen_ids, skip_special_tokens=True) if gen_ids else ""
    return text, (time.perf_counter() - t0) * 1000.0


# ---------------------------------------------------------------------------
# Data Loading (Dry-Run Synthetic or SQuAD)
# ---------------------------------------------------------------------------
def load_dry_run_items() -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    base = [
        ("c1", "Von Miller was the number two overall draft pick in the 2011 NFL Draft by the Denver Broncos.", "Who was the number two draft pick for 2011?", ["Von Miller"]),
        ("c2", "Philo of Byzantium wrote Pneumatica describing mechanical devices powered by air and water.", "What was the title of Philo's work?", ["Pneumatica"]),
        ("c3", "The Summer Theatre was located in the Saxon Garden in central Warsaw, Poland.", "Where was the Summer Theatre located?", ["Saxon Garden"]),
        ("c4", "The ABC provided partial funding for the twentieth anniversary special The Five Doctors in 1983.", "What did ABC contribute to the anniversary special?", ["partial funding"]),
        ("c5", "Ada Lovelace published the first algorithm intended for Charles Babbage's Analytical Engine in 1843.", "Who published the first algorithm?", ["Ada Lovelace"]),
        ("c6", "Lake Baikal in Siberia is the deepest freshwater lake on Earth reaching 1642 meters.", "How deep is Lake Baikal?", ["1642 meters"]),
        ("c7", "Project Apollo landed twelve astronauts on the Moon between 1969 and 1972.", "How many astronauts landed on the Moon?", ["twelve"]),
        ("c8", "The capital city of Slovenia is Ljubljana, situated along the Ljubljanica River.", "What is the capital of Slovenia?", ["Ljubljana"]),
    ]
    items = [{"id": i, "context": c, "question": q, "answers": a} for i, c, q, a in base]
    return items[:6], items[6:]


def load_squad_splits(n_train: int, n_eval: int, max_ctx_bytes: int, max_ans_chars: int, seed: int):
    from datasets import load_dataset

    rng = random.Random(seed)
    tr_ds = load_dataset("rajpurkar/squad", split="train")
    va_ds = load_dataset("rajpurkar/squad", split="validation")

    def filter_split(ds, target: int) -> List[Dict[str, Any]]:
        idxs = list(range(len(ds)))
        rng.shuffle(idxs)
        out = []
        for idx in idxs:
            row = ds[idx]
            ctx = row["context"].strip()
            if len(ctx.encode("utf-8")) > max_ctx_bytes or len(ctx) < 40:
                continue
            ans_list = [a.strip() for a in row["answers"]["text"] if a.strip() and len(a.strip()) <= max_ans_chars]
            if not ans_list:
                continue
            out.append({"id": row["id"], "context": ctx, "question": row["question"].strip(), "answers": ans_list})
            if len(out) >= target:
                break
        return out

    return filter_split(tr_ds, n_train), filter_split(va_ds, n_eval)


# ---------------------------------------------------------------------------
# Anti-Collapse Training Loop (CE + KL Teacher Distill + Contrastive + Diversity)
# ---------------------------------------------------------------------------
def train_bridge_v3(
    model,
    tok,
    bridge: T2BridgeV3,
    train_items: List[Dict[str, Any]],
    val_items: List[Dict[str, Any]],
    epochs: int,
    lr: float,
    grad_accum: int,
    device: torch.device,
    seed: int,
    kl_weight: float = 0.5,
    kl_temp: float = 2.0,
    div_weight: float = 1.0,
    div_cos_max: float = 0.35,
    shuf_weight: float = 0.5,
    shuf_margin: float = 0.5,
) -> Dict[str, Any]:
    set_seed(seed)
    bridge.to(device)
    trainable = [p for p in bridge.parameters() if p.requires_grad]
    n_trainable = sum(p.numel() for p in trainable)
    opt = torch.optim.AdamW(trainable, lr=lr, weight_decay=0.01)
    rng = random.Random(seed)
    t0 = time.perf_counter()

    # Precompute teacher answer log-probs on GPU/CPU (once per item, detached!)
    teacher_probs: List[Tuple[torch.Tensor, torch.Tensor, torch.Tensor]] = []
    if kl_weight > 0.0:
        with torch.no_grad():
            for it in train_items:
                t_prompt = f"Context: {it['context']}\nQuestion: {it['question']}\nAnswer:"
                t_logits, _ = forward_answer_logits(model, tok, None, t_prompt, it["answers"][0], device)
                # Store top-64 teacher distribution + exact entropy compactly on CPU
                top_v, top_i = torch.topk(t_logits.float(), k=min(64, t_logits.shape[-1]), dim=-1)
                tp = F.softmax(top_v / kl_temp, dim=-1)
                tp_logp = F.log_softmax(top_v / kl_temp, dim=-1)
                teacher_probs.append((top_i.cpu(), tp.cpu(), tp_logp.cpu()))

    val_ctxs = [x["context"] for x in val_items[:16]]
    init_div = measure_prefix_diversity(bridge, val_ctxs, device)
    print(f"  [init {bridge.mode}] val_prefix_cos={init_div['cos_mean']} rel_diff={init_div['rel_diff_mean']}", flush=True)

    epoch_logs: List[Dict[str, Any]] = []
    prev_slot_buf: List[torch.Tensor] = []

    for ep in range(epochs):
        bridge.train()
        order = list(range(len(train_items)))
        rng.shuffle(order)
        opt.zero_grad(set_to_none=True)
        tot_ce = tot_kl = tot_shuf = tot_div = 0.0
        steps_ep = 0

        for step_i, idx in enumerate(order, 1):
            it = train_items[idx]
            prompt = f"\nQuestion: {it['question']}\nAnswer:"
            prefix_t, slots_t = bridge.encode_to_embeds(it["context"], device=device)
            s_logits, a_ids = forward_answer_logits(model, tok, prefix_t, prompt, it["answers"][0], device)
            l_ce = F.cross_entropy(s_logits, a_ids)

            l_kl = torch.zeros((), device=device)
            if kl_weight > 0.0:
                top_i, top_p, top_logp = teacher_probs[idx]
                top_i = top_i.to(device)
                top_p = top_p.to(device)
                top_logp = top_logp.to(device)
                s_logp = F.log_softmax(s_logits.float() / kl_temp, dim=-1)
                s_sel = torch.gather(s_logp, dim=-1, index=top_i)
                # True forward KL(teacher || student) >= 0 (subtract teacher logp so scale matches CE)
                l_kl = (top_p * (top_logp - s_sel)).sum(dim=-1).mean() * (kl_temp * kl_temp)

            # Contrastive shuffle penalty (forces true context NLL < shuffled context NLL)
            l_shuf = torch.zeros((), device=device)
            if shuf_weight > 0.0 and len(train_items) > 1:
                shuf_idx = (idx + rng.randint(1, len(train_items) - 1)) % len(train_items)
                with torch.no_grad():
                    prefix_s, _ = bridge.encode_to_embeds(train_items[shuf_idx]["context"], device=device)
                    sh_logits, _ = forward_answer_logits(model, tok, prefix_s, prompt, it["answers"][0], device)
                    nll_shuf = F.cross_entropy(sh_logits, a_ids).detach()
                l_shuf = F.relu(shuf_margin - (nll_shuf - l_ce))

            # Diversity anti-collapse penalty against recent cached detached unit vectors
            l_div = torch.zeros((), device=device)
            z_unit = slots_t.flatten()
            z_unit = z_unit / z_unit.norm().clamp_min(1e-8)
            if div_weight > 0.0 and prev_slot_buf:
                ref_mat = torch.stack(prev_slot_buf, dim=0)  # [B, D]
                cos_v = ref_mat @ z_unit
                l_div = (F.relu(cos_v - div_cos_max) ** 2).mean()
            prev_slot_buf.append(z_unit.detach())
            if len(prev_slot_buf) > 16:
                prev_slot_buf.pop(0)

            loss = l_ce + kl_weight * l_kl + shuf_weight * l_shuf + div_weight * l_div
            if not torch.isfinite(loss):
                raise RuntimeError(f"NON_FINITE_LOSS mode={bridge.mode} ep={ep} step={step_i}")
            (loss / grad_accum).backward()

            tot_ce += float(l_ce.item())
            tot_kl += float(l_kl.item())
            tot_shuf += float(l_shuf.item())
            tot_div += float(l_div.item())
            steps_ep += 1

            if step_i % grad_accum == 0 or step_i == len(order):
                torch.nn.utils.clip_grad_norm_(trainable, 1.0)
                opt.step()
                opt.zero_grad(set_to_none=True)

        # Quick val delta_shuf + diversity check every epoch
        bridge.eval()
        div_now = measure_prefix_diversity(bridge, val_ctxs, device)
        v_true, v_shuf = [], []
        with torch.no_grad():
            for vi, vit in enumerate(val_items[: min(24, len(val_items))]):
                pr = f"\nQuestion: {vit['question']}\nAnswer:"
                pt, _ = bridge.encode_to_embeds(vit["context"], device)
                ps, _ = bridge.encode_to_embeds(val_items[(vi + 1) % len(val_items)]["context"], device)
                lt, aid = forward_answer_logits(model, tok, pt, pr, vit["answers"][0], device)
                ls, _ = forward_answer_logits(model, tok, ps, pr, vit["answers"][0], device)
                v_true.append(float(F.cross_entropy(lt, aid).item()))
                v_shuf.append(float(F.cross_entropy(ls, aid).item()))
        d_shuf = float(np.mean(v_shuf) - np.mean(v_true))
        ep_rec = {
            "epoch": ep + 1,
            "ce": round(tot_ce / max(1, steps_ep), 4),
            "kl": round(tot_kl / max(1, steps_ep), 4),
            "shuf_hinge": round(tot_shuf / max(1, steps_ep), 4),
            "div_pen": round(tot_div / max(1, steps_ep), 5),
            "val_nll_true": round(float(np.mean(v_true)), 4),
            "val_delta_shuf": round(d_shuf, 4),
            "val_prefix_cos": div_now["cos_mean"],
            "val_rel_diff": div_now["rel_diff_mean"],
        }
        epoch_logs.append(ep_rec)
        print(f"  [train {bridge.mode}] ep={ep+1}/{epochs} {ep_rec}", flush=True)

    return {
        "mode": bridge.mode,
        "trainable_params": int(n_trainable),
        "epochs": epoch_logs,
        "train_seconds": round(time.perf_counter() - t0, 2),
        "final_diversity": measure_prefix_diversity(bridge, val_ctxs, device),
    }


@torch.no_grad()
def evaluate_arm(
    arm: str,
    model,
    tok,
    eval_items: List[Dict[str, Any]],
    device: torch.device,
    max_new_tokens: int,
    bridge: Optional[T2BridgeV3] = None,
    use_text_ctx: bool = False,
    shuffle_ctx: bool = False,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    t0 = time.perf_counter()
    preds: List[Dict[str, Any]] = []
    n_items = len(eval_items)
    nlls, ems, f1s, cnts, lats, norms = [], [], [], [], [], []
    for i, it in enumerate(eval_items):
        ctx = eval_items[(i + 1) % n_items]["context"] if (shuffle_ctx and n_items > 1) else it["context"]
        if bridge is not None:
            prefix, _ = bridge.encode_to_embeds(ctx, device)
            norms.append(float(prefix.norm(dim=-1).mean().item()))
            prompt = f"\nQuestion: {it['question']}\nAnswer:"
        elif use_text_ctx:
            prefix = None
            prompt = f"Context: {ctx}\nQuestion: {it['question']}\nAnswer:"
        else:
            prefix = None
            prompt = f"\nQuestion: {it['question']}\nAnswer:"
        logits, a_ids = forward_answer_logits(model, tok, prefix, prompt, it["answers"][0], device)
        nll = float(F.cross_entropy(logits, a_ids).item())
        gen, lat_ms = greedy_generate(model, tok, prefix, prompt, max_new_tokens, device)
        sc = score_prediction(gen, it["answers"])
        nlls.append(nll)
        ems.append(sc["em_norm"])
        f1s.append(sc["f1"])
        cnts.append(sc["contains_ans"])
        lats.append(lat_ms)
        preds.append({"arm": arm, "id": it["id"], "nll": nll, "pred_clean": sc["pred_clean"], "golds": it["answers"], **sc, "latency_ms": round(lat_ms, 2)})
    summary = {
        "arm": arm,
        "n_eval": n_items,
        "nll": bootstrap_ci(nlls),
        "em_norm": bootstrap_ci(ems),
        "f1": bootstrap_ci(f1s),
        "contains_ans": bootstrap_ci(cnts),
        "latency_ms_mean": round(float(np.mean(lats)), 2),
        "mean_prefix_embed_norm": round(float(np.mean(norms)), 4) if norms else None,
        "eval_seconds": round(time.perf_counter() - t0, 2),
    }
    print(f"  [eval {arm}] n={n_items} nll={summary['nll']['mean']:.3f} em={summary['em_norm']['mean']*100:.1f}% f1={summary['f1']['mean']*100:.1f}% cnt={summary['contains_ans']['mean']*100:.1f}%", flush=True)
    return summary, preds


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model_id", default="Qwen/Qwen2.5-0.5B-Instruct")
    ap.add_argument("--d_bus", type=int, default=128)
    ap.add_argument("--m_slots", type=int, default=32)
    ap.add_argument("--n_train", type=int, default=1500)
    ap.add_argument("--n_eval", type=int, default=120)
    ap.add_argument("--max_ctx_bytes", type=int, default=900)
    ap.add_argument("--max_ans_chars", type=int, default=48)
    ap.add_argument("--epochs", type=int, default=4)
    ap.add_argument("--lr", type=float, default=1.5e-3)
    ap.add_argument("--grad_accum", type=int, default=8)
    ap.add_argument("--kl_weight", type=float, default=0.25)
    ap.add_argument("--div_weight", type=float, default=1.0)
    ap.add_argument("--shuf_weight", type=float, default=0.75)
    ap.add_argument("--max_new_tokens", type=int, default=20)
    ap.add_argument("--seed", type=int, default=20261222)
    ap.add_argument("--out_dir", default=".")
    ap.add_argument("--dry_run", action="store_true")
    args = ap.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    set_seed(args.seed)
    device = torch.device("cuda" if torch.cuda.is_available() and not args.dry_run else "cpu")
    print(f"=== POLYDIM T2 v3 | device={device} | dry_run={args.dry_run} ===", flush=True)

    started = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if args.dry_run:
        # Lightweight deterministic tiny-LM dry run (verifies anti-collapse loss + Stiefel defect on CPU)
        from transformers import GPT2Config, GPT2LMHeadModel

        class TinyTok:
            eos_token_id = 0
            pad_token_id = 0
            def __call__(self, text, add_special_tokens=False, truncation=False, max_length=256, return_tensors="pt"):
                ids = [max(1, (b % 250) + 1) for b in text.encode("utf-8")[:max_length]] or [1]
                class _Out: pass
                o = _Out()
                o.input_ids = torch.tensor([ids], dtype=torch.long)
                return o
            def decode(self, ids, skip_special_tokens=True):
                return "".join(chr(32 + (i % 90)) for i in ids)

        cfg = GPT2Config(vocab_size=256, n_embd=192, n_layer=2, n_head=4, n_positions=512)
        model = GPT2LMHeadModel(cfg).to(device).eval()
        for p in model.parameters():
            p.requires_grad_(False)
        tok = TinyTok()
        ref_norm = float(model.get_input_embeddings().weight.detach().float().norm(dim=-1).mean().item())
        train_items, eval_items = load_dry_run_items()
        d_bus = min(args.d_bus, 64)
        m_slots = 8
        epochs = 2
    else:
        model, tok, ref_norm = load_causal_lm_fp32(args.model_id, device=device)
        train_items, eval_items = load_squad_splits(args.n_train, args.n_eval, args.max_ctx_bytes, args.max_ans_chars, args.seed)
        d_bus = args.d_bus
        m_slots = args.m_slots
        epochs = args.epochs

    wr, wr_stats = fit_frozen_polar_wr(model.get_input_embeddings().weight, d_in=d_bus, seed=args.seed)
    print(f"[polar_wr] defect_fp64_polished={wr_stats['defect_fp64_polished']:.3e} defect_fp32={wr_stats['defect_fp32_cast']:.3e}", flush=True)

    summaries: Dict[str, Any] = {}
    all_preds: List[Dict[str, Any]] = []
    train_logs: Dict[str, Any] = {}

    for arm, kw in [("no_context", {}), ("text_baseline", {"use_text_ctx": True})]:
        s, p = evaluate_arm(arm, model, tok, eval_items, device, args.max_new_tokens, **kw)
        summaries[arm] = s
        all_preds.extend(p)

    # Train 3 ablation bridges: byte_polar_wr_v3, byte_cocom_lora_v3, chunk_pool_polar_wr
    configs = [
        ("byte_polar_wr_v3", lambda: T2BridgeV3(MultiScaleByteEncoderV3(d_bus, m_slots, args.max_ctx_bytes), wr, ref_norm, mode="byte_polar_wr_v3")),
        ("byte_cocom_lora_v3", lambda: T2BridgeV3(MultiScaleByteEncoderV3(d_bus, m_slots, args.max_ctx_bytes), wr, ref_norm, mode="byte_cocom_lora_v3")),
        ("chunk_pool_polar_wr", lambda: T2BridgeV3(ChunkEmbedPoolEncoder(model.get_input_embeddings(), tok, wr, m_slots=m_slots), wr, ref_norm, mode="chunk_pool_polar_wr")),
    ]
    for name, factory in configs:
        br = factory().to(device)
        tlog = train_bridge_v3(
            model, tok, br, train_items, eval_items, epochs=epochs, lr=args.lr, grad_accum=min(args.grad_accum, max(1, len(train_items))),
            device=device, seed=args.seed, kl_weight=args.kl_weight, div_weight=args.div_weight, shuf_weight=args.shuf_weight,
        )
        train_logs[name] = tlog
        s_t, p_t = evaluate_arm(name, model, tok, eval_items, device, args.max_new_tokens, bridge=br, shuffle_ctx=False)
        s_s, p_s = evaluate_arm(f"{name}_shuffled_ctx", model, tok, eval_items, device, args.max_new_tokens, bridge=br, shuffle_ctx=True)
        summaries[name] = s_t
        summaries[f"{name}_shuffled_ctx"] = s_s
        all_preds.extend(p_t + p_s)
        torch.save(br.encoder.state_dict(), os.path.join(args.out_dir, f"{name}_state.pt"))

    # Paired comparisons: true vs shuffled_ctx for EVERY trained arm (collapse proof!)
    by_arm = {}
    for r in all_preds:
        by_arm.setdefault(r["arm"], []).append(r)
    paired = {}
    for a, b in [
        ("byte_polar_wr_v3", "byte_polar_wr_v3_shuffled_ctx"),
        ("byte_cocom_lora_v3", "byte_cocom_lora_v3_shuffled_ctx"),
        ("chunk_pool_polar_wr", "chunk_pool_polar_wr_shuffled_ctx"),
        ("chunk_pool_polar_wr", "no_context"),
        ("chunk_pool_polar_wr", "text_baseline"),
        ("byte_polar_wr_v3", "no_context"),
        ("byte_polar_wr_v3", "text_baseline"),
    ]:
        paired[f"{a}__minus__{b}"] = {
            "nll": paired_diff_ci([x["nll"] for x in by_arm[a]], [x["nll"] for x in by_arm[b]]),
            "em_norm": paired_diff_ci([x["em_norm"] for x in by_arm[a]], [x["em_norm"] for x in by_arm[b]]),
            "f1": paired_diff_ci([x["f1"] for x in by_arm[a]], [x["f1"] for x in by_arm[b]]),
        }

    result = {
        "version": "t2_semantic_bench_v3",
        "provenance": {
            "script_sha256": file_sha256(__file__),
            "device": str(device),
            "gpu_name": torch.cuda.get_device_name(0) if torch.cuda.is_available() and not args.dry_run else "CPU",
            "args": vars(args),
            "started_utc": started,
            "finished_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        },
        "primary_polar_wr": {**wr_stats, "ref_embed_norm": round(ref_norm, 4)},
        "training_logs": train_logs,
        "summaries": summaries,
        "paired_comparisons_95ci": paired,
    }
    res_p = os.path.join(args.out_dir, "result_v3.json")
    pred_p = os.path.join(args.out_dir, "predictions_v3.jsonl")
    with open(res_p, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2)
    with open(pred_p, "w", encoding="utf-8") as f:
        for r in all_preds:
            f.write(json.dumps(r) + "\n")
    print(f"=== DONE v3 | wrote {res_p} ===", flush=True)


if __name__ == "__main__":
    main()
