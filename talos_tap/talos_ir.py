"""TALOS-IR (talos.ir.v1): single canonical, provider-agnostic latent+sideband contract.

Reuses canonical serialization and checkpoint fingerprinting from
E:\\PMTP\\transducer_t2\\schema_t2.py (zero duplication).
"""
from __future__ import annotations

import hashlib
import math
import struct
import sys
import zlib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

# Reuse canonical primitives from transducer_t2/schema_t2.py
_PMTP_ROOT = Path(__file__).resolve().parent.parent
if str(_PMTP_ROOT) not in sys.path:
    sys.path.insert(0, str(_PMTP_ROOT))

from transducer_t2.schema_t2 import (
    MANIFOLD_STIEFEL_FP64,
    MAX_STIEFEL_DEFECT as _T2_MAX_DEFECT,
    canonical_json_bytes,
    compute_model_fingerprint,
    sha256_hex,
)

TALOS_IR_SCHEMA = "talos.ir.v1"
MAX_STIEFEL_DEFECT = _T2_MAX_DEFECT  # 1e-12 fail-closed ceiling (FP64 target <= 1e-15)


def blake2s_hex(data: bytes, digest_size: int = 16) -> str:
    return hashlib.blake2s(data, digest_size=digest_size).hexdigest()


def stiefel_defect_frobenius(X: np.ndarray) -> float:
    """Unnormalized Frobenius Stiefel defect ||X^T X - I_k||_F computed in FP64.

    Accepts X of shape (D, k) with D >= k (column-orthonormal).
    Rejects non-finite entries fail-closed.
    """
    arr = np.asarray(X, dtype=np.float64)
    if arr.ndim != 2:
        raise ValueError(f"Expected 2D matrix (D, k), got shape={arr.shape}")
    if not np.all(np.isfinite(arr)):
        raise ValueError("Non-finite values (NaN/Inf) detected in Stiefel matrix")
    d, k = arr.shape
    if k == 0 or d < k:
        raise ValueError(f"Invalid Stiefel dimensions (D={d}, k={k}); require D >= k >= 1")
    gram = arr.T @ arr
    diff = gram - np.eye(k, dtype=np.float64)
    # Compensated summation via math.fsum on squared entries
    return math.sqrt(math.fsum(float(v) * float(v) for v in diff.ravel()))


def polar_retract_order4(X: np.ndarray, max_iter: int = 12, tol: float = 1e-15) -> Tuple[np.ndarray, float]:
    """Order-4 Newton-Schulz / polar retraction onto St(k, D) in FP64.

    Returns (Q, defect_frobenius).
    """
    arr = np.asarray(X, dtype=np.float64)
    if arr.ndim != 2 or not np.all(np.isfinite(arr)):
        raise ValueError("Input must be finite 2D array")
    d, k = arr.shape
    if d < k or k == 0:
        raise ValueError(f"Invalid Stiefel shape ({d}, {k})")
    # Seed via thin QR for guaranteed convergence near manifold
    q, _ = np.linalg.qr(arr, mode="reduced")
    eye = np.eye(k, dtype=np.float64)
    for _ in range(max_iter):
        g = q.T @ q
        err = eye - g
        defect = math.sqrt(math.fsum(float(v) * float(v) for v in err.ravel()))
        if defect <= tol:
            return q, defect
        # Order-4 polar update: Q <- Q (I + 1/2 E + 3/8 E^2 + 5/16 E^3)
        e2 = err @ err
        e3 = e2 @ err
        q = q @ (eye + 0.5 * err + 0.375 * e2 + 0.3125 * e3)
    return q, stiefel_defect_frobenius(q)


@dataclass(frozen=True)
class SidebandEnvelope:
    """Lossless Gate-1 sideband carrying exact UTF-8 byte provenance."""
    raw_len_bytes: int
    raw_sha256: str
    raw_blake2s: str
    exact_literals: Tuple[str, ...] = ()
    encoding: str = "utf-8"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class TalosIR:
    """Single canonical intermediate representation produced by TALOS-IN."""
    schema: str
    ir_id: str
    slab_id: str
    manifold: str
    shape: Tuple[int, int]  # (D, k)
    dtype: str
    stiefel_defect: float
    sideband: SidebandEnvelope
    mth_source: Optional[str] = None
    source_model_fingerprint: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def canonical_digest(self) -> str:
        payload = {
            "schema": self.schema,
            "ir_id": self.ir_id,
            "slab_id": self.slab_id,
            "manifold": self.manifold,
            "shape": list(self.shape),
            "dtype": self.dtype,
            "stiefel_defect": self.stiefel_defect,
            "sideband": self.sideband.to_dict(),
            "mth_source": self.mth_source,
            "source_model_fingerprint": self.source_model_fingerprint,
            "metadata": self.metadata,
        }
        return sha256_hex(canonical_json_bytes(payload))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema": self.schema,
            "ir_id": self.ir_id,
            "slab_id": self.slab_id,
            "manifold": self.manifold,
            "shape": list(self.shape),
            "dtype": self.dtype,
            "stiefel_defect": self.stiefel_defect,
            "sideband": self.sideband.to_dict(),
            "mth_source": self.mth_source,
            "source_model_fingerprint": self.source_model_fingerprint,
            "metadata": dict(self.metadata),
            "canonical_sha256": self.canonical_digest(),
        }


def build_talos_ir(
    raw_utf8: bytes,
    latent_matrix: np.ndarray,
    slab_id: str,
    *,
    exact_literals: Optional[List[str]] = None,
    mth_source: Optional[str] = None,
    source_model_fingerprint: Optional[str] = None,
    retract: bool = True,
    max_defect: float = MAX_STIEFEL_DEFECT,
    metadata: Optional[Dict[str, Any]] = None,
) -> Tuple[TalosIR, np.ndarray]:
    """Build and fail-closed validate a canonical TalosIR + FP64 St(k,D) tensor."""
    if not isinstance(raw_utf8, (bytes, bytearray)):
        raise TypeError("raw_utf8 must be bytes")
    raw_bytes = bytes(raw_utf8)
    mat = np.asarray(latent_matrix, dtype=np.float64)
    if retract:
        mat, defect = polar_retract_order4(mat)
    else:
        defect = stiefel_defect_frobenius(mat)
    if not math.isfinite(defect) or defect > max_defect:
        raise ValueError(f"Stiefel defect {defect:.3e} exceeds ceiling {max_defect:.3e}")

    raw_sha = sha256_hex(raw_bytes)
    raw_b2 = blake2s_hex(raw_bytes)
    sideband = SidebandEnvelope(
        raw_len_bytes=len(raw_bytes),
        raw_sha256=raw_sha,
        raw_blake2s=raw_b2,
        exact_literals=tuple(exact_literals or ()),
    )
    ir_id = f"talos_{blake2s_hex((slab_id + ':' + raw_sha).encode('utf-8'), digest_size=8)}"
    ir = TalosIR(
        schema=TALOS_IR_SCHEMA,
        ir_id=ir_id,
        slab_id=slab_id,
        manifold=MANIFOLD_STIEFEL_FP64,
        shape=(int(mat.shape[0]), int(mat.shape[1])),
        dtype="float64",
        stiefel_defect=float(defect),
        sideband=sideband,
        mth_source=mth_source,
        source_model_fingerprint=source_model_fingerprint,
        metadata=dict(metadata or {}),
    )
    validate_talos_ir(ir, raw_bytes=raw_bytes, latent_matrix=mat, max_defect=max_defect)
    return ir, mat


def validate_talos_ir(
    ir: TalosIR,
    *,
    raw_bytes: Optional[bytes] = None,
    latent_matrix: Optional[np.ndarray] = None,
    max_defect: float = MAX_STIEFEL_DEFECT,
) -> bool:
    """Fail-closed Gate 1 + Gate 2 verifier for TalosIR."""
    if ir.schema != TALOS_IR_SCHEMA:
        raise ValueError(f"Invalid schema: {ir.schema!r} != {TALOS_IR_SCHEMA!r}")
    if not ir.slab_id or not isinstance(ir.slab_id, str):
        raise ValueError("slab_id must be a non-empty string")
    d, k = ir.shape
    if d < k or k <= 0:
        raise ValueError(f"Invalid shape {ir.shape}; require D >= k >= 1")
    if not math.isfinite(ir.stiefel_defect) or ir.stiefel_defect > max_defect:
        raise ValueError(f"Recorded Stiefel defect {ir.stiefel_defect} violates <= {max_defect}")
    # Ensure canonical JSON is strictly finite (allow_nan=False)
    _ = canonical_json_bytes(ir.to_dict())

    if raw_bytes is not None:
        if len(raw_bytes) != ir.sideband.raw_len_bytes:
            raise ValueError("Sideband length mismatch")
        if sha256_hex(raw_bytes) != ir.sideband.raw_sha256:
            raise ValueError("Sideband SHA-256 mismatch (Gate 1 tampered)")
        if blake2s_hex(raw_bytes) != ir.sideband.raw_blake2s:
            raise ValueError("Sideband BLAKE2s mismatch (Gate 1 tampered)")

    if latent_matrix is not None:
        arr = np.asarray(latent_matrix, dtype=np.float64)
        if tuple(arr.shape) != tuple(ir.shape):
            raise ValueError(f"Tensor shape {arr.shape} != IR shape {ir.shape}")
        actual = stiefel_defect_frobenius(arr)
        if actual > max_defect:
            raise ValueError(f"Actual Stiefel defect {actual:.3e} > {max_defect:.3e} (Gate 2 fail)")
    return True


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def encode_ir_to_helena_png(ir: TalosIR, latent_matrix: np.ndarray, width: int = 128) -> bytes:
    """Encode compact Helena PNG RGBA carrier (stdlib only, valid CRC PNG).

    Header bytes store magic b'TL01', length of canonical JSON manifest, followed by
    canonical JSON + quantized 8-bit view of latent_matrix. Full FP64 precision stays
    on SHM referenced by ir.slab_id.
    """
    validate_talos_ir(ir, latent_matrix=latent_matrix)
    manifest = canonical_json_bytes(ir.to_dict())
    q = np.clip(np.rint((np.asarray(latent_matrix, dtype=np.float64) + 1.0) * 127.5), 0, 255).astype(np.uint8)
    payload = b"TL01" + struct.pack(">I", len(manifest)) + manifest + q.tobytes()

    bpp = 4  # RGBA
    row_bytes = width * bpp
    height = max(1, math.ceil(len(payload) / row_bytes))
    padded = payload.ljust(height * row_bytes, b"\x00")
    raw_scanlines = b"".join(b"\x00" + padded[y * row_bytes : (y + 1) * row_bytes] for y in range(height))

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", zlib.compress(raw_scanlines, level=6))
        + _png_chunk(b"IEND", b"")
    )
