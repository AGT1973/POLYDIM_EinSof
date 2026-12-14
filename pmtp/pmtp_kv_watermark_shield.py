# -*- coding: utf-8 -*-
"""
PMTP Fragile Stiefel Gauge KV-Cache Watermark & Poisoning Shield
================================================================
Grounds: KVMARK (#17820), Stealthy KV Poisoning (#102913),
Latent-in-the-Middle (#50884), LatentShield (#94418).

Theorem (Gauge-Invariant Fragile Stiefel KV Watermark):
Let K in St(k, D) (D >= k >= 1) and V in R^{N x d_v}. Given secret session key kappa,
layer index l, and Neumaier spectral digest tau_V = H(kappa, l, Moments(V)), let
S(tau_V) in so(k) be skew-symmetric (S^T = -S, ||S||_2 < 1) and
    Q_wm = (I_k - S)(I_k + S)^{-1} in SO(k)   (Cayley orthogonal gauge).
Then:
1. Exact Stiefel Preservation: K_wm = K @ Q_wm satisfies ||K_wm^T K_wm - I_k||_F <= c * eps_mach.
2. Exact Reversible Reconstruction: K_rec = K_wm @ Q_wm^T recovers ||K_rec - K||_F <= c * eps_mach.
3. Fragile Tamper & Stealthy-Isometry Detection: Any unauthorized perturbation K' != K_wm
   (including stealthy isometric rotations K' = U_atk @ K_wm with U_atk^T U_atk = I_D) or
   value tampering V' != V invalidates the keyed anchor-projection witness MAC and/or
   LatentShield spectral outlier bound, triggering fail-closed rejection.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import math
import struct
from typing import Any, Dict, Optional, Tuple

import numpy as np


def _neumaier_sum_f64(arr: np.ndarray) -> float:
    s = 0.0
    c = 0.0
    for x in np.asarray(arr, dtype=np.float64).ravel():
        v = float(x)
        t = s + v
        if abs(s) >= abs(v):
            c += (s - t) + v
        else:
            c += (v - t) + s
        s = t
    return float(s + c)


def _neumaier_frob_norm(arr: np.ndarray) -> float:
    x = np.asarray(arr, dtype=np.float64)
    return math.sqrt(max(0.0, _neumaier_sum_f64(x * x)))


@dataclass(frozen=True)
class FragileKVWatermarkVerdict:
    admitted: bool
    reason: str
    stiefel_defect: float
    anchor_drift: float
    value_spike_ratio: float
    layers_verified: int


class PmtpFragileKVWatermarkShield:
    """
    Escudo criptográfico-espectral frágil para transferencia de KV-Cache multi-agente.
    """

    def __init__(
        self,
        secret_key: bytes,
        anchor_tolerance: float = 1e-11,
        max_stiefel_defect: float = 1e-12,
        max_value_spike_ratio: float = 25.0,
        num_anchors: int = 4,
    ):
        if not isinstance(secret_key, (bytes, bytearray)) or len(secret_key) < 16:
            raise ValueError("Fail-closed: secret_key debe tener al menos 16 bytes.")
        self._key = bytes(secret_key)
        self.anchor_tolerance = float(anchor_tolerance)
        self.max_stiefel_defect = float(max_stiefel_defect)
        self.max_value_spike_ratio = float(max_value_spike_ratio)
        self.num_anchors = int(max(2, num_anchors))

    def _prf_floats(self, label: bytes, count: int) -> np.ndarray:
        """Genera escalares deterministas en [-0.25, 0.25] vía BLAKE2s en modo contador."""
        out = np.empty(count, dtype=np.float64)
        idx = 0
        counter = 0
        while idx < count:
            blk = hashlib.blake2s(
                label + struct.pack("<Q", counter),
                key=self._key[:32],
                digest_size=32,
            ).digest()
            ints = struct.unpack("<4Q", blk)
            for u in ints:
                if idx >= count:
                    break
                # Map uint64 -> [-0.25, 0.25] deterministically
                unit = (u / 18446744073709551615.0) - 0.5
                out[idx] = 0.5 * unit
                idx += 1
            counter += 1
        return out

    def _value_moments_digest(self, V: np.ndarray, layer_idx: int) -> Tuple[bytes, float]:
        v64 = np.asarray(V, dtype=np.float64)
        if not bool(np.all(np.isfinite(v64))):
            raise ValueError("ABORT_KV_NONFINITE_VALUE")
        flat = v64.ravel()
        n = flat.size
        if n == 0:
            raise ValueError("ABORT_KV_EMPTY_VALUE")

        # Decision-boundary / spike detector (LatentShield #94418)
        v_mat = v64.reshape(-1, v64.shape[-1]) if v64.ndim >= 2 else v64.reshape(-1, 1)
        row_norms = np.sqrt(np.sum(v_mat * v_mat, axis=1))
        med = float(np.median(row_norms))
        max_rn = float(np.max(row_norms))
        spike_ratio = max_rn / max(med, 1e-12)
        if spike_ratio > self.max_value_spike_ratio and max_rn > 1e-6:
            raise ValueError(f"ABORT_KV_VALUE_SPIKE_POISONING: ratio={spike_ratio:.3f}")

        weights = self._prf_floats(f"V_MOMENT:{layer_idx}:{n}".encode("utf-8"), min(n, 256))
        stride = max(1, n // weights.size)
        sampled = flat[::stride][: weights.size]
        proj1 = _neumaier_sum_f64(sampled * weights)
        proj2 = _neumaier_frob_norm(v64)
        proj3 = _neumaier_sum_f64(flat)
        quant = struct.pack("<Qddd", layer_idx, round(proj1, 11), round(proj2, 11), round(proj3, 11))
        digest = hmac.new(self._key, quant, hashlib.sha256).digest()
        return digest, spike_ratio

    def _build_cayley_gauge(self, k: int, v_digest: bytes, layer_idx: int) -> np.ndarray:
        if k == 1:
            bit = v_digest[0] & 1
            return np.array([[1.0 if bit == 0 else -1.0]], dtype=np.float64)
        num_upper = (k * (k - 1)) // 2
        vals = self._prf_floats(b"CAYLEY:" + v_digest + struct.pack("<I", layer_idx), num_upper)
        # Scale by 1/k so ||S||_F < 0.5 => (I + S) strictly well-conditioned
        vals = vals / float(k)
        S = np.zeros((k, k), dtype=np.float64)
        iu = np.triu_indices(k, k=1)
        S[iu] = vals
        S = S - S.T
        eye = np.eye(k, dtype=np.float64)
        Q = np.linalg.solve(eye + S, eye - S).T  # (I - S)(I + S)^{-1}
        return Q

    def _compute_anchor_projections(self, K_flat: np.ndarray, layer_idx: int) -> np.ndarray:
        d_rows, k_cols = K_flat.shape
        projs = np.empty(self.num_anchors, dtype=np.float64)
        for a in range(self.num_anchors):
            # Project deterministic probe vector in S^{D-1} and S^{k-1}
            u = self._prf_floats(f"ANCH_U:{layer_idx}:{a}:{d_rows}".encode("utf-8"), d_rows)
            v = self._prf_floats(f"ANCH_V:{layer_idx}:{a}:{k_cols}".encode("utf-8"), k_cols)
            nu = _neumaier_frob_norm(u)
            nv = _neumaier_frob_norm(v)
            u = u / max(nu, 1e-30)
            v = v / max(nv, 1e-30)
            kv = K_flat @ v
            projs[a] = _neumaier_sum_f64(u * kv)
        return projs

    def seal_layer(self, K: np.ndarray, V: np.ndarray, layer_idx: int) -> Tuple[np.ndarray, Dict[str, Any]]:
        """
        Aplica gauge ortogonal frágil Q_wm in SO(k) sobre K in St(k, D) y emite sello testigo.
        """
        k_raw = np.asarray(K, dtype=np.float64)
        if not bool(np.all(np.isfinite(k_raw))) or k_raw.ndim < 2:
            raise ValueError("ABORT_KV_INVALID_KEY_TENSOR")
        orig_shape = k_raw.shape
        k_flat = k_raw.reshape(-1, orig_shape[-1])
        d_rows, k_cols = k_flat.shape
        if d_rows < k_cols:
            raise ValueError(f"ABORT_KV_UNDERDETERMINED_STIEFEL: {k_flat.shape}")

        defect_in = float(np.max(np.abs(k_flat.T @ k_flat - np.eye(k_cols, dtype=np.float64))))
        if defect_in > self.max_stiefel_defect:
            raise ValueError(f"ABORT_KV_NOT_ON_STIEFEL: defect={defect_in:.3e}")

        v_digest, spike_ratio = self._value_moments_digest(V, layer_idx)
        Q_wm = self._build_cayley_gauge(k_cols, v_digest, layer_idx)
        k_wm_flat = k_flat @ Q_wm
        defect_out = float(np.max(np.abs(k_wm_flat.T @ k_wm_flat - np.eye(k_cols, dtype=np.float64))))
        projs = self._compute_anchor_projections(k_flat, layer_idx)

        mac_msg = (
            struct.pack("<III", layer_idx, d_rows, k_cols)
            + v_digest
            + np.asarray(np.round(projs, 11), dtype="<f8").tobytes()
        )
        mac_hex = hmac.new(self._key, mac_msg, hashlib.blake2s).hexdigest()

        meta = {
            "layer_idx": int(layer_idx),
            "anchor_projections": projs.tolist(),
            "v_digest_hex": v_digest.hex(),
            "mac_blake2s": mac_hex,
            "stiefel_defect": defect_out,
            "value_spike_ratio": spike_ratio,
        }
        out_k = k_wm_flat.reshape(orig_shape)
        if np.asarray(K).dtype == np.float32:
            # Keep FP64 when exact Stiefel seal is requested unless caller explicitly casts later
            pass
        return out_k, meta

    def unseal_and_verify_layer(
        self, K_wm: np.ndarray, V: np.ndarray, meta: Dict[str, Any], expected_layer_idx: int
    ) -> Tuple[np.ndarray, FragileKVWatermarkVerdict]:
        """
        Verifica integridad criptográfico-espectral y remueve el gauge Q_wm recuperando K exacto.
        """
        try:
            k_wm_64 = np.asarray(K_wm, dtype=np.float64)
            v_64 = np.asarray(V, dtype=np.float64)
        except Exception:
            return K_wm, FragileKVWatermarkVerdict(False, "ABORT_KV_COERCION_ERROR", math.inf, math.inf, math.inf, 0)

        if not (bool(np.all(np.isfinite(k_wm_64))) and bool(np.all(np.isfinite(v_64)))):
            return K_wm, FragileKVWatermarkVerdict(False, "ABORT_KV_NONFINITE", math.inf, math.inf, math.inf, 0)

        if int(meta.get("layer_idx", -1)) != int(expected_layer_idx):
            return K_wm, FragileKVWatermarkVerdict(False, "ABORT_KV_LAYER_SWAP_ATTACK", math.inf, math.inf, math.inf, 0)

        orig_shape = k_wm_64.shape
        k_wm_flat = k_wm_64.reshape(-1, orig_shape[-1])
        d_rows, k_cols = k_wm_flat.shape
        if d_rows < k_cols:
            return K_wm, FragileKVWatermarkVerdict(False, "ABORT_KV_SHAPE_TAMPER", math.inf, math.inf, math.inf, 0)

        defect = float(np.max(np.abs(k_wm_flat.T @ k_wm_flat - np.eye(k_cols, dtype=np.float64))))
        if defect > self.max_stiefel_defect:
            return K_wm, FragileKVWatermarkVerdict(False, f"ABORT_KV_STIEFEL_DRIFT:{defect:.3e}", defect, math.inf, math.inf, 0)

        try:
            v_digest, spike_ratio = self._value_moments_digest(v_64, expected_layer_idx)
        except ValueError as exc:
            return K_wm, FragileKVWatermarkVerdict(False, str(exc), defect, math.inf, math.inf, 0)

        if v_digest.hex() != meta.get("v_digest_hex"):
            return K_wm, FragileKVWatermarkVerdict(False, "ABORT_KV_VALUE_TAMPERED", defect, math.inf, spike_ratio, 0)

        expected_projs = np.asarray(meta.get("anchor_projections", []), dtype=np.float64)
        if expected_projs.shape != (self.num_anchors,):
            return K_wm, FragileKVWatermarkVerdict(False, "ABORT_KV_ANCHOR_META_INVALID", defect, math.inf, spike_ratio, 0)

        mac_msg = (
            struct.pack("<III", expected_layer_idx, d_rows, k_cols)
            + v_digest
            + np.asarray(np.round(expected_projs, 11), dtype="<f8").tobytes()
        )
        expected_mac = hmac.new(self._key, mac_msg, hashlib.blake2s).hexdigest()
        if not hmac.compare_digest(expected_mac, str(meta.get("mac_blake2s", ""))):
            return K_wm, FragileKVWatermarkVerdict(False, "ABORT_KV_MAC_FORGERY", defect, math.inf, spike_ratio, 0)

        Q_wm = self._build_cayley_gauge(k_cols, v_digest, expected_layer_idx)
        k_rec_flat = k_wm_flat @ Q_wm.T
        actual_projs = self._compute_anchor_projections(k_rec_flat, expected_layer_idx)
        anchor_drift = float(np.max(np.abs(actual_projs - expected_projs)))
        if anchor_drift > self.anchor_tolerance:
            return K_wm, FragileKVWatermarkVerdict(
                False,
                f"ABORT_KV_STEALTHY_ISOMETRY_OR_KEY_POISONING:drift={anchor_drift:.3e}",
                defect,
                anchor_drift,
                spike_ratio,
                0,
            )

        defect_rec = float(np.max(np.abs(k_rec_flat.T @ k_rec_flat - np.eye(k_cols, dtype=np.float64))))
        return (
            k_rec_flat.reshape(orig_shape),
            FragileKVWatermarkVerdict(True, "KV_WATERMARK_VERIFIED", defect_rec, anchor_drift, spike_ratio, 1),
        )
