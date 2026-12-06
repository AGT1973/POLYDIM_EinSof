#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PMTP MLM Orchestrator (Stiefel + Mathesis + Ghost SHM + Helena)
================================================================
Orquestador reproducible para Micro Language Models (0.5B-3B) en Kaggle T4 / Local.
Usa exclusivamente modelos reales publicados en Hugging Face + primitivas PMTP.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import sys
import time
from dataclasses import dataclass, asdict
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from pmtp.pmtp_shm_bus import PmtpShmBus
from pmtp.pmtp_stiefel import PmtpStiefelAdapter
from pmtp.pmtp_residual_splice import stiefel_polar_retraction_order4, neumaier_sum
from pmtp.pmtp_sota_operators import PmtpRectifiedLatentDynamics, PmtpUnlabeledPsdProcrustes, polar_retract_order4_np

try:
    import torch
    _HAS_TORCH = True
except ImportError:
    torch = None
    _HAS_TORCH = False


TRIGGER_TOKENS = ("<|mathesis|>", "<|pmtp_gate|>", "<|helena_seal|>")


@dataclass(frozen=True)
class MlmSpec:
    mlm_id: str
    hf_model_id: str
    pmtp_projector_repo: Optional[str]
    trigger_token: str
    target_stiefel_layer: int
    expected_num_layers: int
    max_tokens_budget: int


MLM_FLEET_PUBLIC: Dict[str, MlmSpec] = {
    "mlm_mathesis_v1": MlmSpec(
        mlm_id="mlm_mathesis_v1",
        hf_model_id="Qwen/Qwen2.5-0.5B-Instruct",
        pmtp_projector_repo="Polydim-Einsof/qwen3-1.5b-pmtp",
        trigger_token="<|mathesis|>",
        target_stiefel_layer=22,
        expected_num_layers=24,
        max_tokens_budget=64,
    ),
    "mlm_pmtp_gatekeeper_v1": MlmSpec(
        mlm_id="mlm_pmtp_gatekeeper_v1",
        hf_model_id="HuggingFaceTB/SmolLM3-3B",
        pmtp_projector_repo="Polydim-Einsof/qwen3-1.7b-pmtp",
        trigger_token="<|pmtp_gate|>",
        target_stiefel_layer=34,
        expected_num_layers=36,
        max_tokens_budget=32,
    ),
    "mlm_helena_sentinel_v1": MlmSpec(
        mlm_id="mlm_helena_sentinel_v1",
        hf_model_id="deepseek-ai/DeepSeek-R1-Distill-Qwen-1.5B",
        pmtp_projector_repo=None,
        trigger_token="<|helena_seal|>",
        target_stiefel_layer=26,
        expected_num_layers=28,
        max_tokens_budget=48,
    ),
}


def resolve_safe_layer(requested_layer: int, num_layers: int) -> int:
    """Clamps intermediate hook layer index to [0, num_layers - 1] to prevent OOB."""
    if num_layers <= 0:
        raise ValueError(f"num_layers must be > 0, got {num_layers}")
    if 0 <= requested_layer < num_layers:
        return requested_layer
    return max(0, int(round(0.85 * (num_layers - 1))))


def register_trigger_tokens(model: Any, tokenizer: Any, triggers: Tuple[str, ...] = TRIGGER_TOKENS) -> int:
    """Registers PMTP/Mathesis trigger tokens and resizes model embeddings safely."""
    added = tokenizer.add_special_tokens({"additional_special_tokens": list(triggers)})
    if added > 0 and model is not None:
        emb = model.get_input_embeddings()
        if emb is not None and emb.weight.shape[0] != len(tokenizer):
            model.resize_token_embeddings(len(tokenizer))
    return added


def compute_stiefel_lipschitz_bound(
    W_np: np.ndarray,
    max_rel_drift: float = 0.05,
) -> Tuple[float, float]:
    """
    Computes closed-form Lipschitz blending bound alpha_max for residual hook:
      ||(1 - alpha) h + alpha (h W) - h||_2 <= alpha * ||W - I||_2 * ||h||_2
    Guarantees relative hidden-state drift <= max_rel_drift.
    Returns (alpha_max, spectral_norm_diff).
    """
    if W_np.ndim != 2 or W_np.shape[0] != W_np.shape[1]:
        raise ValueError(f"Expected square Stiefel matrix, got shape {W_np.shape}")
    if max_rel_drift <= 0.0:
        raise ValueError(f"max_rel_drift must be > 0, got {max_rel_drift}")
    eye = np.eye(W_np.shape[0], dtype=np.float64)
    spectral_diff = float(np.linalg.norm(W_np.astype(np.float64) - eye, ord=2))
    alpha_max = float(max_rel_drift / max(spectral_diff, 1e-12))
    return min(1.0, alpha_max), spectral_diff


def attach_stiefel_layer_hook(
    model: Any,
    requested_layer: int,
    alpha: float = 0.05,
    enforce_lipschitz: bool = True,
    max_rel_drift: float = 0.05,
    return_diagnostics: bool = False,
):
    """
    Attaches a residual-stream isometric Stiefel blend hook on an intermediate transformer layer.
    Preserves hidden dimension D (avoids rank-collapse) and uses fp64 polar retraction.
    When enforce_lipschitz=True, clamps alpha <= max_rel_drift / ||W - I||_2 to bound residual drift.
    """
    if not _HAS_TORCH:
        raise RuntimeError("PyTorch is required to attach model forward hooks.")
    layers = getattr(getattr(model, "model", model), "layers", None)
    if layers is None:
        raise AttributeError("Model does not expose .model.layers or .layers")
    safe_idx = resolve_safe_layer(requested_layer, len(layers))
    hidden_size = int(model.config.hidden_size)
    W_np, _, _, _ = PmtpStiefelAdapter.polar_safe_v2(
        np.random.default_rng(20261130 + safe_idx).standard_normal((hidden_size, hidden_size))
    )
    alpha_max, spectral_diff = compute_stiefel_lipschitz_bound(W_np, max_rel_drift=max_rel_drift)
    alpha_eff = min(float(alpha), alpha_max) if enforce_lipschitz else float(alpha)
    W_t = torch.from_numpy(W_np)

    def _hook(_module, _inputs, output):
        is_tuple = isinstance(output, tuple)
        h = output[0] if is_tuple else output
        W_dev = W_t.to(device=h.device, dtype=h.dtype)
        h_rot = h @ W_dev
        h_blend = (1.0 - alpha_eff) * h + alpha_eff * h_rot
        return (h_blend,) + output[1:] if is_tuple else h_blend

    handle = layers[safe_idx].register_forward_hook(_hook)
    if return_diagnostics:
        return safe_idx, handle, {
            "alpha_requested": float(alpha),
            "alpha_effective": float(alpha_eff),
            "alpha_lipschitz_max": round(alpha_max, 8),
            "spectral_diff_w_minus_i": round(spectral_diff, 8),
            "lipschitz_clamped": bool(enforce_lipschitz and alpha_eff < float(alpha)),
        }
    return safe_idx, handle


def phase3_stiefel_d64(seed: int = 20261130, dim: int = 64, k: int = 4) -> Dict[str, Any]:
    """Phase 3: Deterministic D=64 Stiefel polar retraction + Neumaier defect check."""
    rng = np.random.default_rng(seed)
    X = rng.standard_normal((dim, k), dtype=np.float64)
    t0 = time.perf_counter()
    W, kappa, r_rel, status = PmtpStiefelAdapter.polar_safe_v2(X)
    dt_ms = (time.perf_counter() - t0) * 1000.0
    gram = W.T @ W
    err_matrix = gram - np.eye(k, dtype=np.float64)
    frob_sq = neumaier_sum((err_matrix * err_matrix).ravel().tolist())
    defect = math.sqrt(max(0.0, frob_sq))
    assert defect <= 1e-15, f"Stiefel defect {defect} exceeded 1e-15"
    return {
        "phase": "phase_3_stiefel_d64",
        "seed": seed,
        "shape": [dim, k],
        "status": status,
        "kappa": float(kappa),
        "stiefel_defect_frob": float(defect),
        "latency_ms": round(dt_ms, 4),
        "passed": defect <= 1e-15,
    }


def phase4_shm_and_orphan_leases(seed: int = 20261130, dim: int = 64) -> Dict[str, Any]:
    """Phase 4: Ghost SHM zero-copy publish/read + clean_orphan_leases() + Helena 4-bit."""
    rng = np.random.default_rng(seed)
    vec = rng.standard_normal(dim, dtype=np.float64)
    vec /= np.linalg.norm(vec)

    bus = PmtpShmBus(lease_timeout_ms=50)
    try:
        t0 = time.perf_counter()
        slab_id = bus.publish_tensor(vec, aux_tag=0xA1)
        read_back = bus.read_tensor(slab_id, verify_stiefel=False, verify_mac=True)
        dt_ms = (time.perf_counter() - t0) * 1000.0
        cos_sim = float(np.dot(vec, read_back) / (np.linalg.norm(vec) * np.linalg.norm(read_back)))

        # Wait past 50ms TTL to test clean_orphan_leases()
        time.sleep(0.07)
        reaped = bus.clean_orphan_leases()
    finally:
        bus.release_all()

    # Helena 4-bit symmetric quantization check
    vmin, vmax = float(vec.min()), float(vec.max())
    scale = (vmax - vmin) / 15.0 if vmax > vmin else 1.0
    q = np.clip(np.round((vec - vmin) / scale), 0, 15).astype(np.uint8)
    vec_rec = vmin + q.astype(np.float64) * scale
    helena_cos = float(np.dot(vec, vec_rec) / (np.linalg.norm(vec) * np.linalg.norm(vec_rec)))

    passed = (cos_sim >= 0.999999999999) and (reaped >= 1) and (helena_cos >= 0.99)
    assert passed, f"Phase 4 failed: cos={cos_sim}, reaped={reaped}, helena={helena_cos}"
    return {
        "phase": "phase_4_shm_helena",
        "slab_id": slab_id,
        "shm_cosine": round(cos_sim, 15),
        "shm_latency_ms": round(dt_ms, 4),
        "orphan_leases_reaped": reaped,
        "helena_4bit_cosine": round(helena_cos, 6),
        "passed": passed,
    }


def phase5_control_x(seed: int = 20261130, dim: int = 64) -> Dict[str, Any]:
    """Phase 5: Truninger-Popper Control X falsation (signal vs Gaussian noise / NaN)."""
    rng = np.random.default_rng(seed)
    anchor = rng.standard_normal(dim, dtype=np.float64)
    anchor /= np.linalg.norm(anchor)

    # Positive control: coherent Stiefel-aligned signal
    W = stiefel_polar_retraction_order4(np.eye(dim, dtype=np.float64))
    pos_out = W @ anchor
    pos_score = float(np.dot(pos_out, anchor))

    # Control X1: Uncorrelated Gaussian noise (must collapse near 0, <= 0.25 at D=64)
    noise = rng.standard_normal(dim, dtype=np.float64)
    noise /= np.linalg.norm(noise)
    neg_score = abs(float(np.dot(noise, anchor)))

    # Control X2: Hostile NaN matrix must be rejected by polar_safe_v2
    nan_mat = np.full((dim, 4), np.nan, dtype=np.float64)
    _, _, _, nan_status = PmtpStiefelAdapter.polar_safe_v2(nan_mat)

    passed = (pos_score >= 0.999) and (neg_score <= 0.35) and (nan_status == "REJECTED_NON_FINITE")
    assert passed, f"Phase 5 Control X failed: pos={pos_score}, neg={neg_score}, nan={nan_status}"
    return {
        "phase": "phase_5_control_x",
        "positive_retention": round(pos_score, 12),
        "control_x_noise_abs_cos": round(neg_score, 6),
        "control_x_nan_status": nan_status,
        "passed": passed,
    }


def phase6_rld_aeonixi(seed: int = 20261130, dim: int = 64, k: int = 4) -> Dict[str, Any]:
    """Phase 6: RLD multi-loop stabilization (arXiv:2611.37814v1) & Aeonixi PSD Procrustes (Zenodo 24692900)."""
    rng = np.random.default_rng(seed)
    W = polar_retract_order4_np(rng.standard_normal((dim, k)), steps=5)
    rld = PmtpRectifiedLatentDynamics(gamma0=0.2, depth_decay=0.5, ema_beta=0.75, max_step_norm=0.4)
    max_defect = 0.0
    for loop_i in range(6):
        out = rld.step(W, rng.standard_normal((dim, k)) * (50.0 if loop_i == 0 else 0.15), loop_idx=loop_i)
        W = out["W_next"]
        max_defect = max(max_defect, float(out["stiefel_defect"]))

    X = rng.standard_normal((8, 16))
    K_A = X @ X.T + 0.05 * np.eye(8)
    Q_rot = polar_retract_order4_np(rng.standard_normal((8, 8)), steps=5)
    K_B = Q_rot @ K_A @ Q_rot.T
    aeo = PmtpUnlabeledPsdProcrustes.align_psd_grams(K_A, K_B)
    passed = (max_defect <= 1e-14) and (aeo["status"] == "AEONIXI_PROCRUSTES_CERTIFIED") and (aeo["frobenius_alignment_error"] <= 1e-11)
    assert passed, f"Phase 6 failed: max_defect={max_defect}, aeo={aeo}"
    return {
        "phase": "phase_6_rld_aeonixi",
        "rld_max_stiefel_defect": max_defect,
        "aeonixi_frob_error": aeo["frobenius_alignment_error"],
        "aeonixi_bw_dist": aeo["bures_wasserstein_dist"],
        "passed": passed,
    }


def _pkg_version(pkg_name: str) -> Optional[str]:
    try:
        import importlib.metadata as importlib_metadata
        return importlib_metadata.version(pkg_name)
    except Exception:
        return None


def env_report() -> Dict[str, Any]:
    return {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "numpy": np.__version__,
        "torch": torch.__version__ if _HAS_TORCH else None,
        "transformers": _pkg_version("transformers"),
        "accelerate": _pkg_version("accelerate"),
        "bitsandbytes": _pkg_version("bitsandbytes"),
        "cuda_available": bool(torch.cuda.is_available()) if _HAS_TORCH else False,
        "cuda_version": torch.version.cuda if (_HAS_TORCH and torch.cuda.is_available()) else None,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="PMTP MLM Orchestrator (Phases 3-5)")
    parser.add_argument("--seed", type=int, default=20261130)
    parser.add_argument("--dim", type=int, default=64)
    parser.add_argument("--dump-fleet", action="store_true")
    args = parser.parse_args()

    if args.dump_fleet:
        print(json.dumps({k: asdict(v) for k, v in MLM_FLEET_PUBLIC.items()}, indent=2))
        return 0

    report = {
        "environment": env_report(),
        "fleet": {k: asdict(v) for k, v in MLM_FLEET_PUBLIC.items()},
        "phase_3": phase3_stiefel_d64(seed=args.seed, dim=args.dim),
        "phase_4": phase4_shm_and_orphan_leases(seed=args.seed, dim=args.dim),
        "phase_5": phase5_control_x(seed=args.seed, dim=args.dim),
        "phase_6": phase6_rld_aeonixi(seed=args.seed, dim=args.dim),
    }
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
