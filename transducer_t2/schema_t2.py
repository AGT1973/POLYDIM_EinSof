"""Exact control-plane, PmtpShmBus, and Dart SceneSpec schema for T2 Transducer."""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Literal, Optional

SCHEMA_VERSION = "pmtp.t2.v1"
MANIFOLD_STIEFEL_FP64 = "St(k,D)/fp64+procrustes_R0"
MANIFOLD_NEURAL_LATENT = "R^{m x D}/bf16_or_fp32"
MAX_STIEFEL_DEFECT = 1e-12


def canonical_json_bytes(obj: Any) -> bytes:
    """Deterministic canonical JSON serialization (sorted keys, UTF-8, no NaN/Inf)."""
    return json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def compute_model_fingerprint(
    model_id: str,
    n_layers: int,
    d_model: int,
    n_kv_heads: int,
    head_dim: int,
    rope_theta: float,
    sliding_window: Optional[int] = None,
) -> str:
    """Immutable checkpoint/cache ABI fingerprint for optional C2C/KV fast-path."""
    payload = {
        "model_id": model_id,
        "n_layers": int(n_layers),
        "d_model": int(d_model),
        "n_kv_heads": int(n_kv_heads),
        "head_dim": int(head_dim),
        "rope_theta": float(rope_theta),
        "sliding_window": sliding_window,
    }
    return sha256_hex(canonical_json_bytes(payload))[:24]


@dataclass
class SlabDescriptor:
    """MCP control-plane pointer (NO raw text or tensor arrays cross MCP)."""
    schema_ver: str
    slab_id: int
    generation: int
    lane: Literal["neural_semantic", "mvm_exact_fp64", "reasoner_y_out", "kv_fastpath"]
    dtype: str
    shape: List[int]
    byte_len: int
    manifold_id: str
    checksum_sha256: str
    stiefel_defect: Optional[float] = None
    gauge_r0_residual: Optional[float] = None
    model_fingerprint_hash: Optional[str] = None
    sideband_sha256: Optional[str] = None
    sideband_path: Optional[str] = None


@dataclass
class McpControlEnvelope:
    """Strict MCP message passing ONLY SHM handles and cryptographic verification."""
    schema_ver: str
    trace_id: str
    route: Literal["2a_to_1", "1_to_2b_dart", "1_to_2b_nlp", "1_to_2b_dual"]
    slabs: List[SlabDescriptor] = field(default_factory=list)
    kv_fastpath_allowed: bool = False
    target_model_fingerprint: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)


_FORBIDDEN_KEYS = frozenset({
    "raw_text", "tokens", "input_ids", "latent_vector",
    "tensor_data", "values", "past_key_values", "inputs_embeds",
})


def _scan_forbidden_keys(obj: Any, path: str = "$") -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in _FORBIDDEN_KEYS:
                raise ValueError(f"MCP_CONTROL_PLANE_VIOLATION: forbidden key {k!r} at {path}")
            _scan_forbidden_keys(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _scan_forbidden_keys(item, f"{path}[{idx}]")


def _is_hex64(val: Any) -> bool:
    return isinstance(val, str) and len(val) == 64 and all(c in "0123456789abcdef" for c in val)


def validate_no_raw_payload(envelope: Dict[str, Any]) -> None:
    """Fail-closed recursive guard: reject envelopes smuggling raw text or raw vectors."""
    if not isinstance(envelope, dict):
        raise ValueError("ENVELOPE_NOT_OBJECT")
    _scan_forbidden_keys(envelope)
    if envelope.get("schema_ver") != SCHEMA_VERSION:
        raise ValueError(f"SCHEMA_MISMATCH: expected {SCHEMA_VERSION}, got {envelope.get('schema_ver')}")
    for slab in envelope.get("slabs", []):
        byte_len = slab.get("byte_len")
        if isinstance(byte_len, bool) or not isinstance(byte_len, int) or byte_len <= 0:
            raise ValueError(f"INVALID_BYTE_LEN: {byte_len!r}")
        generation = slab.get("generation")
        if isinstance(generation, bool) or not isinstance(generation, int) or generation < 0:
            raise ValueError(f"INVALID_GENERATION: {generation!r}")
        if not _is_hex64(slab.get("checksum_sha256")):
            raise ValueError(f"INVALID_CHECKSUM_SHA256: {slab.get('checksum_sha256')!r}")
        if slab.get("lane") == "mvm_exact_fp64":
            defect = slab.get("stiefel_defect")
            if (
                defect is None
                or isinstance(defect, bool)
                or not isinstance(defect, (int, float))
                or not math.isfinite(defect)
                or defect < 0.0
                or defect > MAX_STIEFEL_DEFECT
            ):
                raise ValueError(f"STIEFEL_DEFECT_EXCEEDED: {defect!r} (must be in [0, {MAX_STIEFEL_DEFECT}])")
            if slab.get("dtype") != "float64":
                raise ValueError(f"MVM_DTYPE_VIOLATION: expected float64, got {slab.get('dtype')}")


def build_dart_scene_spec(
    title: str,
    series: List[Dict[str, Any]],
    exact_literals: Dict[str, Any],
    source_slab: SlabDescriptor,
    chart_type: Literal["bar", "table", "line"] = "bar",
    metrics_footer: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Build a strictly typed Dart/Flutter SceneSpec from the EXACT MVM sideband.
    NEVER injects raw neural latent coordinates into Dart widgets.
    """
    for item in series:
        val = item["value"]
        if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(float(val)):
            raise ValueError(f"INVALID_SCENE_SERIES_VALUE: {item!r}")

    spec = {
        "schema_ver": SCHEMA_VERSION,
        "kind": "typed_scene_spec",
        "chart_type": chart_type,
        "title": title,
        "source_slab_id": source_slab.slab_id,
        "source_generation": source_slab.generation,
        "source_manifold": source_slab.manifold_id,
        "source_checksum_sha256": source_slab.checksum_sha256,
        "source_stiefel_defect": source_slab.stiefel_defect,
        "series": series,
        "exact_literals": exact_literals,
        "metrics_footer": metrics_footer or {},
    }
    spec["scene_sha256"] = sha256_hex(canonical_json_bytes(spec))
    return spec
