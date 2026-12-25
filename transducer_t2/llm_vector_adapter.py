"""Part 1: Vector-Native LLM Adapter (inputs_embeds <-> Y_out over PmtpShmBus).

Compares two adapter strategies discovered in the Sages brainstorm:
  (A) polar_wr (Grok 4.7 4th idea): Frozen polar map W_r: D -> d_model fit ONCE to
      the target LLM's embed_tokens covariance. 0 LoRA params -> instant LLM swap.
  (B) cocom_lora (Opt 2): Learned COCOM memory-slot gating + low-rank LoRA residual.

Also enforces the strict model_fingerprint_hash guard for optional C2C/KV fast-path.
"""
from __future__ import annotations

import sys
import time
from typing import Dict, Literal, Optional, Tuple

import numpy as np
import torch
import torch.nn as nn

sys.path.insert(0, r"E:\PMTP")
from pmtp_shm_bus import PmtpShmBus  # noqa: E402

from schema_t2 import (  # noqa: E402
    MANIFOLD_NEURAL_LATENT,
    SCHEMA_VERSION,
    McpControlEnvelope,
    SlabDescriptor,
    compute_model_fingerprint,
    sha256_hex,
    validate_no_raw_payload,
)


def fit_frozen_polar_wr(
    d_in: int,
    d_model: int,
    embed_weight: torch.Tensor,
    ns_polish_steps: int = 2,
) -> Tuple[torch.Tensor, torch.Tensor]:
    """
    Compute isometric polar projection W_r in R^{d_in x d_model} aligned to the
    top principal subspace of target LLM embed_tokens (W_r W_r^T = I if d_in <= d_model).
    Applies order-4 Newton-Schulz polish in FP64 to push Stiefel defect to ~1e-15.
    Returns (wr_fp64, wr_fp32_view) to avoid FP32 cast corrupting FP64 certification.
    """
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
        # Polar orthonormalization + order-4 Newton-Schulz polish in FP64
        u, _, vt = torch.linalg.svd(out, full_matrices=False)
        wr_fp64 = u @ vt
        eye = torch.eye(top_k, dtype=torch.float64)
        for _ in range(ns_polish_steps):
            if d_in <= d_model:
                g = wr_fp64 @ wr_fp64.T
                step = 1.875 * eye - 1.25 * g + 0.375 * (g @ g)
                wr_fp64 = step @ wr_fp64
            else:
                g = wr_fp64.T @ wr_fp64
                step = 1.875 * eye - 1.25 * g + 0.375 * (g @ g)
                wr_fp64 = wr_fp64 @ step
        wr_fp32 = wr_fp64.to(torch.float32)
    return wr_fp64, wr_fp32


class MicroTransformerReasoner(nn.Module):
    """Minimal self-contained PyTorch Transformer proxy for reproducible CPU silicon tests."""

    def __init__(self, vocab_size: int = 512, d_model: int = 192, n_heads: int = 6, n_layers: int = 2) -> None:
        super().__init__()
        self.vocab_size = vocab_size
        self.d_model = d_model
        self.n_heads = n_heads
        self.n_layers = n_layers
        self.embed_tokens = nn.Embedding(vocab_size, d_model)
        layer = nn.TransformerEncoderLayer(
            d_model=d_model, nhead=n_heads, dim_feedforward=d_model * 2,
            batch_first=True, norm_first=True, dropout=0.0,
        )
        self.blocks = nn.TransformerEncoder(layer, num_layers=n_layers)
        self.norm = nn.LayerNorm(d_model)

    def forward_embeds(self, inputs_embeds: torch.Tensor) -> torch.Tensor:
        """Accepts continuous vectors directly — ZERO BPE tokenization."""
        return self.norm(self.blocks(inputs_embeds))


class LlmVectorAdapterPart1:
    """Part 1 adapter attached directly to the open-weights reasoning LLM."""

    def __init__(
        self,
        bus: PmtpShmBus,
        model: MicroTransformerReasoner,
        model_id: str,
        d_bus: int = 128,
        mode: Literal["polar_wr", "cocom_lora"] = "polar_wr",
        lora_rank: int = 8,
        rope_theta: float = 500000.0,
        seed: int = 20261222,
    ) -> None:
        torch.manual_seed(seed)
        self.bus = bus
        self.model = model
        self.model.eval()
        self.mode = mode
        self.d_bus = d_bus
        self.d_model = model.d_model
        self.fingerprint = compute_model_fingerprint(
            model_id=model_id,
            n_layers=model.n_layers,
            d_model=model.d_model,
            n_kv_heads=model.n_heads,
            head_dim=model.d_model // model.n_heads,
            rope_theta=rope_theta,
        )

        # Polar map W_r fit once to target embed_tokens covariance (authoritative FP64 + FP32 forward view)
        self.wr_fp64, self.wr_frozen = fit_frozen_polar_wr(d_bus, self.d_model, model.embed_tokens.weight)
        eye_k = torch.eye(min(d_bus, self.d_model), dtype=torch.float64)
        self.wr_defect_fp64 = float(
            torch.linalg.norm(self.wr_fp64 @ self.wr_fp64.T - eye_k, ord="fro").item()
        )
        self.wr_defect_fp32_cast = float(
            torch.linalg.norm(self.wr_frozen.double() @ self.wr_frozen.double().T - eye_k, ord="fro").item()
        )
        self.wr_defect = self.wr_defect_fp64

        if mode == "cocom_lora":
            self.lora_a = nn.Parameter(torch.randn(d_bus, lora_rank) * 0.02)
            self.lora_b = nn.Parameter(torch.randn(lora_rank, self.d_model) * 0.02)
            self.cocom_gate = nn.Parameter(torch.ones(1, 1, self.d_model) * 0.5)
            self.adapter_params = int(self.lora_a.numel() + self.lora_b.numel() + self.cocom_gate.numel())
        else:
            self.lora_a = None
            self.lora_b = None
            self.cocom_gate = None
            self.adapter_params = 0

    def _allocate_or_rotate_slab(
        self,
        requested_slab_id: int,
        num_elements: int,
        dtype: np.dtype | type,
    ) -> Tuple[int, Optional[int]]:
        """
        Avoid Windows SHM BufferError during model hot-swap when an already-mapped
        slab_id is smaller than the new model's output tensor (or has mismatched dtype).
        Rotates to the next free/compatible slab_id in [requested_slab_id..max_slabs-1].
        """
        np_dt = np.dtype(dtype)
        needed_payload = num_elements * np_dt.itemsize
        max_slabs = getattr(self.bus, "max_slabs", 16)
        existing = getattr(self.bus, "slabs", {})
        for cand_id in range(requested_slab_id, max_slabs):
            info = existing.get(cand_id)
            if info is None:
                self.bus.allocate_tensor_slab(cand_id, num_elements, dtype=dtype)
                return cand_id, (requested_slab_id if cand_id != requested_slab_id else None)
            if info.get("payload_bytes", 0) >= needed_payload and np.dtype(info.get("dtype", np.float32)) == np_dt:
                self.bus.allocate_tensor_slab(cand_id, num_elements, dtype=dtype)
                return cand_id, (requested_slab_id if cand_id != requested_slab_id else None)
        raise BufferError(
            f"SHM_SLAB_POOL_EXHAUSTED: no slab >= {needed_payload}B ({np_dt}) in [{requested_slab_id}..{max_slabs - 1}]"
        )

    def run_from_envelope(
        self,
        envelope: McpControlEnvelope,
        slab_id_out: int = 3,
        latent_thought_steps: int = 1,
        requested_kv_fingerprint: Optional[str] = None,
    ) -> Tuple[McpControlEnvelope, Dict[str, float]]:
        env_dict = envelope.to_dict()
        validate_no_raw_payload(env_dict)

        # Strict C2C / KV-cache fast-path guard
        kv_allowed = (
            requested_kv_fingerprint is not None
            and requested_kv_fingerprint == self.fingerprint
        )

        neu_desc = next(s for s in envelope.slabs if s.lane == "neural_semantic")
        mvm_desc = next(s for s in envelope.slabs if s.lane == "mvm_exact_fp64")

        t0 = time.perf_counter()
        # Zero-copy leased read from PmtpShmBus
        neu_flat, _ = self.bus.read_snapshot_leased(neu_desc.slab_id)
        mvm_flat, _ = self.bus.read_snapshot_leased(mvm_desc.slab_id)

        # Cryptographic integrity check
        if sha256_hex(neu_flat.tobytes()) != neu_desc.checksum_sha256:
            raise ValueError("NEURAL_SLAB_CHECKSUM_MISMATCH")
        if sha256_hex(mvm_flat.tobytes()) != mvm_desc.checksum_sha256:
            raise ValueError("MVM_SLAB_CHECKSUM_MISMATCH")

        slots = torch.from_numpy(neu_flat.reshape(neu_desc.shape).copy()).to(torch.float32)  # [m, d_bus]
        # Map bus latent slots -> LLM inputs_embeds
        with torch.no_grad():
            emb = slots @ self.wr_frozen  # [m, d_model]
            if self.mode == "cocom_lora":
                delta = (slots @ self.lora_a) @ self.lora_b
                emb = emb + self.cocom_gate.squeeze(0) * delta
            x_in = emb.unsqueeze(0)  # [1, m, d_model]

            # Continuous latent thought loop (COCONUT-style, optional T>=1)
            h = x_in
            for _ in range(max(1, latent_thought_steps)):
                h = self.model.forward_embeds(h)

            y_out = h.squeeze(0)  # [m, d_model]

        # Scale alignment norm check vs embed_tokens
        ref_norm = float(self.model.embed_tokens.weight.detach().norm(dim=-1).mean().item())
        out_norm = float(y_out.norm(dim=-1).mean().item())
        out_arr = np.ascontiguousarray(y_out.numpy().astype(np.float32).reshape(-1), dtype=np.float32)

        actual_slab_id, rotated_from = self._allocate_or_rotate_slab(
            requested_slab_id=slab_id_out,
            num_elements=out_arr.size,
            dtype=np.float32,
        )
        if not self.bus.publish_snapshot_atomic(actual_slab_id, out_arr):
            raise RuntimeError(f"SHM_PUBLISH_FAILED slab_id={actual_slab_id}")
        hdr_out = self.bus.read_header(actual_slab_id)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        out_env = McpControlEnvelope(
            schema_ver=SCHEMA_VERSION,
            trace_id=envelope.trace_id,
            route="1_to_2b_dual",
            kv_fastpath_allowed=kv_allowed,
            target_model_fingerprint=self.fingerprint,
            slabs=[
                mvm_desc,  # Preserve EXACT MVM lane untouched through Part 1!
                SlabDescriptor(
                    schema_ver=SCHEMA_VERSION,
                    slab_id=actual_slab_id,
                    generation=int(hdr_out.generation),
                    lane="reasoner_y_out",
                    dtype="float32",
                    shape=[int(y_out.shape[0]), int(y_out.shape[1])],
                    byte_len=int(out_arr.nbytes),
                    manifold_id=MANIFOLD_NEURAL_LATENT,
                    checksum_sha256=sha256_hex(out_arr.tobytes()),
                    model_fingerprint_hash=self.fingerprint,
                ),
            ],
        )
        metrics = {
            "mode": self.mode,
            "part1_ms": round(elapsed_ms, 3),
            "slab_id_out": actual_slab_id,
            "slab_rotated_from": rotated_from,
            "trainable_adapter_params": self.adapter_params,
            "wr_isometry_defect_fp64": self.wr_defect_fp64,
            "wr_isometry_defect_fp32_cast": self.wr_defect_fp32_cast,
            "y_out_mean_norm": round(out_norm, 5),
            "ref_embed_norm": round(ref_norm, 5),
            "kv_fastpath_allowed": kv_allowed,
            "fingerprint": self.fingerprint,
        }
        return out_env, metrics
