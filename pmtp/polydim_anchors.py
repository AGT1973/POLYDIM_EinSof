"""
polydim_anchors.py — Versioned Procrustes Semantic Anchor Registry (polydim_anchors_v1)
======================================================================================
Generates, persists, and SHA-256 verifies deterministic well-conditioned semantic anchors
with strictly separated singular values to prevent O(k) Procrustes spectral degeneracy.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Dict, Tuple

import numpy as np

from pmtp.pmtp_admissibility import PmtpAdmissibilityGate
from pmtp.pmtp_stiefel import PmtpStiefelAdapter

ANCHORS_VERSION = "polydim_anchors_v1"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def generate_anchors_v1(
    out_dir: Path,
    dim_d: int = 64,
    rank_k: int = 4,
    seed: int = 20261212,
) -> Tuple[Path, Path, Dict[str, object]]:
    """Generates polydim_anchors_v1.npz + SHA-256 JSON manifest with separated spectrum."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    basis, _, _, _ = PmtpStiefelAdapter.polar_safe_v2(rng.standard_normal((dim_d, rank_k)))
    # Distinct singular weights break O(k) gauge ambiguity for basis_fixed Procrustes operators
    sv_weights = np.linspace(1.0, 1.0 + 0.25 * (rank_k - 1), rank_k, dtype=np.float64)
    weighted_operator = basis * sv_weights[None, :]

    gate = PmtpAdmissibilityGate()
    ok, metrics, reason = gate.validate_anchor_spectrum(weighted_operator, require_distinct_sv=True)
    if not ok:
        raise RuntimeError(f"Generated anchor failed spectral check: {reason}")

    npz_path = out_dir / f"{ANCHORS_VERSION}.npz"
    np.savez(
        npz_path,
        basis=basis,
        sv_weights=sv_weights,
        weighted_operator=weighted_operator,
    )
    digest = _sha256_file(npz_path)
    manifest = {
        "version": ANCHORS_VERSION,
        "dim_d": dim_d,
        "rank_k": rank_k,
        "seed": seed,
        "sha256": digest,
        "spectrum": metrics,
    }
    manifest_path = out_dir / f"{ANCHORS_VERSION}.manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return npz_path, manifest_path, manifest


def load_and_verify_anchors_v1(
    out_dir: Path,
    gate: PmtpAdmissibilityGate | None = None,
) -> Tuple[np.ndarray, np.ndarray, Dict[str, object]]:
    """Loads polydim_anchors_v1.npz and fails closed on SHA-256 mismatch or degenerate spectrum."""
    out_dir = Path(out_dir)
    npz_path = out_dir / f"{ANCHORS_VERSION}.npz"
    manifest_path = out_dir / f"{ANCHORS_VERSION}.manifest.json"
    if not npz_path.exists() or not manifest_path.exists():
        raise FileNotFoundError(f"Missing anchor bundle in {out_dir}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    actual_sha = _sha256_file(npz_path)
    if actual_sha != manifest.get("sha256"):
        raise PermissionError(f"Anchor SHA-256 mismatch: expected {manifest.get('sha256')}, got {actual_sha}")
    data = np.load(npz_path)
    basis = np.asarray(data["basis"], dtype=np.float64)
    weighted_operator = np.asarray(data["weighted_operator"], dtype=np.float64)
    chk_gate = gate or PmtpAdmissibilityGate()
    ok, _, reason = chk_gate.validate_anchor_spectrum(weighted_operator, require_distinct_sv=True)
    if not ok:
        raise ValueError(f"Anchor bundle failed spectral admissibility: {reason}")
    return basis, weighted_operator, manifest
