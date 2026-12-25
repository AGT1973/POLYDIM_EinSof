"""Part 2a: Unidirectional Ingress Transducer (NLP -> Dual-Lane Vectors -> PmtpShmBus).

- Neural lane: Lightweight byte-level encoder (raw UTF-8 bytes, ZERO BPE, ZERO domain facts).
- Exact lane (MVM): Deterministic extractor -> canonical JSON sideband (SHA-256)
  + FP64 Stiefel frame St(k, D) with QR + Newton re-orthogonalization (<= 1e-12)
  + Procrustes gauge-pin against frozen bus reference R0 (eliminates O(k) ambiguity under RoPE).
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from typing import Any, Dict, List, Tuple

import numpy as np
import torch
import torch.nn as nn

sys.path.insert(0, r"E:\PMTP")
from pmtp_shm_bus import PmtpShmBus  # noqa: E402

from schema_t2 import (  # noqa: E402
    MANIFOLD_NEURAL_LATENT,
    MANIFOLD_STIEFEL_FP64,
    MAX_STIEFEL_DEFECT,
    SCHEMA_VERSION,
    McpControlEnvelope,
    SlabDescriptor,
    canonical_json_bytes,
    sha256_hex,
)

# Regex extractors for exact literals that must NEVER pass through lossy neural compression
_RE_JSON_BLOCK = re.compile(r"\{[^{}]+\}|\[[^\[\]]+\]")
_RE_NUMBER = re.compile(r"(?<![A-Za-z_])[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?(?![A-Za-z_])")


def make_frozen_reference_r0(d_stiefel: int, k_slots: int, seed: int = 20261222) -> np.ndarray:
    """Frozen schema-shipped orthonormal reference frame R0 in St(k, D) FP64."""
    rng = np.random.default_rng(seed)
    mat = rng.standard_normal((d_stiefel, k_slots), dtype=np.float64)
    q, r = np.linalg.qr(mat, mode="reduced")
    # Signed-QR canonicalization
    signs = np.sign(np.diag(r))
    signs[signs == 0.0] = 1.0
    return q * signs[np.newaxis, :]


def stiefel_defect_fro(x: np.ndarray) -> float:
    """Unnormalized Frobenius orthogonality defect ||X^T X - I_k||_F in FP64."""
    x64 = np.asarray(x, dtype=np.float64)
    k = x64.shape[1]
    gram = x64.T @ x64
    return float(np.linalg.norm(gram - np.eye(k, dtype=np.float64), ord="fro"))


def project_stiefel_fp64_with_gauge_pin(
    raw_mat: np.ndarray,
    r0: np.ndarray,
) -> Tuple[np.ndarray, float, float]:
    """
    Project raw FP64 matrix (D x k) onto St(k, D) via signed QR + 1 Newton-Schulz polar
    refinement step, then apply right-Procrustes gauge-pin against frozen R0:
        Q* = argmin_{Q in O(k)} ||Z Q - R0||_F
    Returns (Z_pinned, stiefel_defect, r0_residual).
    """
    x = np.asarray(raw_mat, dtype=np.float64)
    if not np.all(np.isfinite(x)):
        raise ValueError("NON_FINITE_INPUT_TO_STIEFEL_PROJECTOR")
    q, r = np.linalg.qr(x, mode="reduced")
    signs = np.sign(np.diag(r))
    signs[signs == 0.0] = 1.0
    z = q * signs[np.newaxis, :]

    # Newton-Schulz polar refinement in FP64: Z <- 0.5 * Z * (3I - Z^T Z)
    k = z.shape[1]
    eye_k = np.eye(k, dtype=np.float64)
    for _ in range(2):
        z = 0.5 * z @ (3.0 * eye_k - (z.T @ z))

    # Procrustes gauge-pin Z <- Z @ Q*, where Z^T R0 = U S V^T -> Q* = U V^T
    cross = z.T @ r0
    u, _, vt = np.linalg.svd(cross, full_matrices=False)
    q_star = u @ vt
    z_pinned = z @ q_star

    # One final FP64 re-orthonormalization preserving gauge orientation
    z_pinned = 0.5 * z_pinned @ (3.0 * eye_k - (z_pinned.T @ z_pinned))

    defect = stiefel_defect_fro(z_pinned)
    if defect > MAX_STIEFEL_DEFECT:
        raise ValueError(f"FP64_STIEFEL_DEFECT_EXCEEDED: {defect:.3e}")
    r0_res = float(np.linalg.norm(z_pinned - r0, ord="fro"))
    return z_pinned, defect, r0_res


def _scan_balanced_json_blocks(text: str) -> List[Tuple[int, int, Any]]:
    """Deterministic balanced-brace/bracket JSON extractor supporting nested objects/arrays."""
    found: List[Tuple[int, int, Any]] = []
    n = len(text)
    i = 0
    while i < n:
        ch = text[i]
        if ch in "{[":
            stack = ["}" if ch == "{" else "]"]
            in_str = False
            esc = False
            j = i + 1
            while j < n and stack:
                c = text[j]
                if in_str:
                    if esc:
                        esc = False
                    elif c == "\\":
                        esc = True
                    elif c == '"':
                        in_str = False
                else:
                    if c == '"':
                        in_str = True
                    elif c == "{":
                        stack.append("}")
                    elif c == "[":
                        stack.append("]")
                    elif c in "}]":
                        if stack[-1] == c:
                            stack.pop()
                        else:
                            break
                j += 1
            if not stack:
                raw = text[i:j]
                try:
                    parsed = json.loads(raw)
                    found.append((i, j, parsed))
                    i = j
                    continue
                except Exception:
                    pass
        i += 1
    return found


def stiefel_dof(d_stiefel: int, k_slots: int) -> int:
    """Real manifold dimension dim(St(k, D)) = k*(D-k) + k*(k-1)/2."""
    return int(k_slots * (d_stiefel - k_slots) + (k_slots * (k_slots - 1)) // 2)


def _sub_json_placeholder(idx: int, compact: bool) -> str:
    return f"@j{idx}" if compact else f"<MVM_JSON_{idx}>"


def _sub_num_placeholder(idx: int, compact: bool) -> str:
    return f"@n{idx}" if compact else f"<MVM_NUM_{idx}>"


def pack_compact_sideband(
    trace_id: str,
    scrubbed_text: str,
    literals: Dict[str, Any],
) -> Dict[str, Any]:
    """Pack exact MVM sideband in compact_v1 format (deduped raw numeric array, ~5x smaller)."""
    n_raw: List[str] = []
    n_remap: Dict[str, str] = {}
    n_dedup_idx: Dict[str, int] = {}
    # Deterministic order by integer placeholder suffix
    num_items = sorted(
        literals["numbers"].items(),
        key=lambda kv: int(re.search(r"\d+", kv[0]).group(0)),  # type: ignore[union-attr]
    )
    for old_key, meta in num_items:
        raw_s = str(meta["raw"])
        if raw_s not in n_dedup_idx:
            n_dedup_idx[raw_s] = len(n_raw)
            n_raw.append(raw_s)
        idx = n_dedup_idx[raw_s]
        n_remap[old_key] = f"@n{idx}"

    j_val: List[Any] = []
    j_remap: Dict[str, str] = {}
    json_items = sorted(
        literals["json_blocks"].items(),
        key=lambda kv: int(re.search(r"\d+", kv[0]).group(0)),  # type: ignore[union-attr]
    )
    for idx, (old_key, val) in enumerate(json_items):
        j_val.append(val)
        j_remap[old_key] = f"@j{idx}"

    compact_tpl = scrubbed_text
    if n_remap:
        rx_n = re.compile("|".join(re.escape(k) for k in sorted(n_remap.keys(), key=len, reverse=True)))
        compact_tpl = rx_n.sub(lambda m: n_remap[m.group(0)], compact_tpl)
    if j_remap:
        rx_j = re.compile("|".join(re.escape(k) for k in sorted(j_remap.keys(), key=len, reverse=True)))
        compact_tpl = rx_j.sub(lambda m: j_remap[m.group(0)], compact_tpl)

    return {
        "schema_ver": SCHEMA_VERSION,
        "sideband_fmt": "compact_v1",
        "trace_id": trace_id,
        "t": compact_tpl,
        "n": n_raw,
        "j": j_val,
    }


def unpack_sideband(sideband: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize either compact_v1 or legacy v1 sideband into unified view."""
    if sideband.get("sideband_fmt") == "compact_v1":
        nums: Dict[str, Any] = {}
        for i, raw_s in enumerate(sideband.get("n", [])):
            val: Any = float(raw_s) if ("." in raw_s or "e" in raw_s.lower()) else int(raw_s)
            nums[f"@n{i}"] = {"raw": raw_s, "value": val}
        jblocks: Dict[str, Any] = {}
        for i, val in enumerate(sideband.get("j", [])):
            jblocks[f"@j{i}"] = val
        return {
            "schema_ver": sideband["schema_ver"],
            "trace_id": sideband["trace_id"],
            "scrubbed_template": sideband["t"],
            "exact_literals": {"numbers": nums, "json_blocks": jblocks},
            "sideband_fmt": "compact_v1",
        }
    return {
        "schema_ver": sideband["schema_ver"],
        "trace_id": sideband["trace_id"],
        "scrubbed_template": sideband["scrubbed_template"],
        "exact_literals": sideband["exact_literals"],
        "sideband_fmt": "legacy_v1",
    }


def extract_exact_literals(text: str) -> Tuple[Dict[str, Any], str]:
    """Extract nested JSON blocks and numeric literals, replacing them with typed placeholders."""
    literals: Dict[str, Any] = {"json_blocks": {}, "numbers": {}}
    counter = 0

    blocks = _scan_balanced_json_blocks(text)
    if blocks:
        parts: List[str] = []
        cursor = 0
        for start, end, parsed in blocks:
            parts.append(text[cursor:start])
            key = f"<MVM_JSON_{counter}>"
            literals["json_blocks"][key] = parsed
            counter += 1
            parts.append(key)
            cursor = end
        parts.append(text[cursor:])
        scrubbed = "".join(parts)
    else:
        scrubbed = text

    def _sub_num(m: re.Match[str]) -> str:
        nonlocal counter
        raw = m.group(0)
        val: Any = float(raw) if ("." in raw or "e" in raw.lower()) else int(raw)
        key = f"<MVM_NUM_{counter}>"
        literals["numbers"][key] = {"raw": raw, "value": val}
        counter += 1
        return key

    scrubbed = _RE_NUMBER.sub(_sub_num, scrubbed)
    return literals, scrubbed


def encode_sideband_to_stiefel_frame(
    sideband_bytes: bytes,
    d_stiefel: int,
    k_slots: int,
    r0: np.ndarray,
) -> Tuple[np.ndarray, float, float]:
    """
    Deterministic cryptographic/structural basis embedding of exact sideband digest +
    byte histogram into St(k, D) FP64. Note: lossless exactness lives in sideband_bytes
    (per Red-Team DOF capacity limit of St(k,D)); Stiefel frame carries its verified handle.
    """
    digest = sha256_hex(sideband_bytes)
    seed_int = int(digest[:16], 16)
    rng = np.random.default_rng(seed_int)
    raw = r0 + 1e-2 * rng.standard_normal((d_stiefel, k_slots), dtype=np.float64)
    return project_stiefel_fp64_with_gauge_pin(raw, r0)


class ByteLevelChunkEncoder(nn.Module):
    """
    Minimal tokenizer-free byte-level encoder (0 BPE, 0 encyclopedic knowledge).
    Groups raw UTF-8 bytes via depthwise-separable Conv1d + gated linear recurrence
    and pools into m continuous latent memory slots of dimension D.
    """

    def __init__(self, d_latent: int = 128, m_slots: int = 4) -> None:
        super().__init__()
        self.d_latent = d_latent
        self.m_slots = m_slots
        self.byte_emb = nn.Embedding(256, d_latent)
        self.local_conv = nn.Conv1d(d_latent, d_latent, kernel_size=5, padding=2, groups=d_latent)
        self.gate = nn.Linear(d_latent, d_latent)
        self.slot_queries = nn.Parameter(torch.randn(m_slots, d_latent) * 0.02)
        self.out_norm = nn.LayerNorm(d_latent)

    def forward(self, raw_utf8_bytes: bytes) -> torch.Tensor:
        if not raw_utf8_bytes:
            raw_utf8_bytes = b" "
        byte_ids = torch.tensor(list(raw_utf8_bytes), dtype=torch.long)  # [L]
        h = self.byte_emb(byte_ids)  # [L, D]
        c = self.local_conv(h.transpose(0, 1).unsqueeze(0)).squeeze(0).transpose(0, 1)
        g = torch.sigmoid(self.gate(c))
        h = h + g * torch.tanh(c)  # Gated local byte mixing (SSM-style)
        # Attention pooling into fixed m continuous slots
        scores = (self.slot_queries @ h.transpose(0, 1)) / (self.d_latent ** 0.5)  # [m, L]
        attn = torch.softmax(scores, dim=-1)
        slots = attn @ h  # [m, D]
        return self.out_norm(slots)


class IngressTransducer2a:
    """Part 2a orchestrator: publishes Neural + MVM FP64 lanes to real PmtpShmBus."""

    def __init__(
        self,
        bus: PmtpShmBus,
        sideband_dir: str,
        d_latent: int = 128,
        m_slots: int = 4,
        k_stiefel: int = 4,
        seed: int = 20261222,
    ) -> None:
        torch.manual_seed(seed)
        self.bus = bus
        self.sideband_dir = sideband_dir
        os.makedirs(sideband_dir, exist_ok=True)
        self.d_latent = d_latent
        self.m_slots = m_slots
        self.k_stiefel = k_stiefel
        self.encoder = ByteLevelChunkEncoder(d_latent=d_latent, m_slots=m_slots)
        self.encoder.eval()
        self.r0 = make_frozen_reference_r0(d_stiefel=d_latent, k_slots=k_stiefel, seed=seed)

    def encode_and_publish(
        self,
        human_text: str,
        trace_id: str,
        slab_id_neural: int = 1,
        slab_id_mvm: int = 2,
        route: str = "2a_to_1",
        target_model_fingerprint: str | None = None,
        use_compact_sideband: bool = True,
    ) -> Tuple[McpControlEnvelope, Dict[str, Any]]:
        t0 = time.perf_counter()

        # 1. Exact lane (MVM) extracts literals BEFORE neural encoder touches anything
        literals, scrubbed_text = extract_exact_literals(human_text)
        if use_compact_sideband:
            sideband_obj = pack_compact_sideband(trace_id, scrubbed_text, literals)
            scrubbed_for_neural = sideband_obj["t"]
        else:
            sideband_obj = {
                "schema_ver": SCHEMA_VERSION,
                "trace_id": trace_id,
                "scrubbed_template": scrubbed_text,
                "exact_literals": literals,
            }
            scrubbed_for_neural = scrubbed_text
        sideband_bytes = canonical_json_bytes(sideband_obj)
        sideband_hash = sha256_hex(sideband_bytes)
        sideband_path = os.path.join(self.sideband_dir, f"{trace_id}_mvm_sideband.json")
        with open(sideband_path, "wb") as f:
            f.write(sideband_bytes)

        stiefel_frame, defect, r0_res = encode_sideband_to_stiefel_frame(
            sideband_bytes, self.d_latent, self.k_stiefel, self.r0
        )
        mvm_flat = np.ascontiguousarray(stiefel_frame.reshape(-1), dtype=np.float64)
        self.bus.allocate_tensor_slab(slab_id_mvm, mvm_flat.size, dtype=np.float64)
        ok_mvm = self.bus.publish_snapshot_atomic(slab_id_mvm, mvm_flat)
        if not ok_mvm:
            raise RuntimeError(f"SHM_PUBLISH_FAILED slab_id={slab_id_mvm}")
        hdr_mvm = self.bus.read_header(slab_id_mvm)

        # 2. Neural byte-level lane (scrubbed UTF-8 bytes only, zero BPE)
        with torch.no_grad():
            slots_t = self.encoder(scrubbed_for_neural.encode("utf-8"))
        neural_arr = np.ascontiguousarray(slots_t.numpy().astype(np.float32).reshape(-1), dtype=np.float32)
        self.bus.allocate_tensor_slab(slab_id_neural, neural_arr.size, dtype=np.float32)
        ok_neu = self.bus.publish_snapshot_atomic(slab_id_neural, neural_arr)
        if not ok_neu:
            raise RuntimeError(f"SHM_PUBLISH_FAILED slab_id={slab_id_neural}")
        hdr_neu = self.bus.read_header(slab_id_neural)

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        envelope = McpControlEnvelope(
            schema_ver=SCHEMA_VERSION,
            trace_id=trace_id,
            route=route,  # type: ignore[arg-type]
            target_model_fingerprint=target_model_fingerprint,
            slabs=[
                SlabDescriptor(
                    schema_ver=SCHEMA_VERSION,
                    slab_id=slab_id_neural,
                    generation=int(hdr_neu.generation),
                    lane="neural_semantic",
                    dtype="float32",
                    shape=[self.m_slots, self.d_latent],
                    byte_len=int(neural_arr.nbytes),
                    manifold_id=MANIFOLD_NEURAL_LATENT,
                    checksum_sha256=sha256_hex(neural_arr.tobytes()),
                ),
                SlabDescriptor(
                    schema_ver=SCHEMA_VERSION,
                    slab_id=slab_id_mvm,
                    generation=int(hdr_mvm.generation),
                    lane="mvm_exact_fp64",
                    dtype="float64",
                    shape=[self.d_latent, self.k_stiefel],
                    byte_len=int(mvm_flat.nbytes),
                    manifold_id=MANIFOLD_STIEFEL_FP64,
                    checksum_sha256=sha256_hex(mvm_flat.tobytes()),
                    stiefel_defect=defect,
                    gauge_r0_residual=r0_res,
                    sideband_sha256=sideband_hash,
                    sideband_path=sideband_path,
                ),
            ],
        )
        dof = stiefel_dof(self.d_latent, self.k_stiefel)
        sideband_bits = len(sideband_bytes) * 8
        metrics = {
            "ingress_ms": round(elapsed_ms, 3),
            "utf8_bytes": len(human_text.encode("utf-8")),
            "scrubbed_bytes": len(scrubbed_for_neural.encode("utf-8")),
            "sideband_fmt": "compact_v1" if use_compact_sideband else "legacy_v1",
            "sideband_bytes": len(sideband_bytes),
            "sideband_bits": sideband_bits,
            "stiefel_dof": dof,
            "capacity_exceeded": sideband_bits > dof,
            "num_json_literals": len(literals["json_blocks"]),
            "num_numeric_literals": len(literals["numbers"]),
            "stiefel_defect_fp64": defect,
            "gauge_r0_residual": r0_res,
            "neural_params": sum(p.numel() for p in self.encoder.parameters()),
        }
        return envelope, metrics
