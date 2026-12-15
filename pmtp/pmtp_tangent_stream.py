"""
PMTP Differential Tangent Transport ("H.264 on Stiefel" — I-Frame / P-Frame Codec).
===================================================================================
Transmits sequences of Stiefel states X_t in St(k, D) across LAN (ALADIN:9999) or
Cross-1D channels using periodic I-Frames and compressed Riemannian tangent P-Frames.

Zero-Drift & Cryptographic Invariant:
- Both Encoder and Decoder update their reference state via the exact same deterministic
  order-4 polar retraction: X_hat_t = PolarOrder4(X_hat_{t-1} + Delta_hat_t).
- Every packet carries a keyed 64-bit SipHash-2-4 MAC computed over the 32-byte packet
  header AND the full reconstructed X_hat_t bytes, guaranteeing 0.0 ULP drift between
  endpoints and fail-closed rejection on 1-bit tamper, packet drop, or reordering.
"""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass
from typing import Optional, Tuple

import numpy as np

from pmtp.pmtp_types import siphash24_u64

SGTP_MAGIC = 0x50544753  # 'SGTP' LE
FRAME_I_FULL = 1
FRAME_P_SPARSE = 2
FRAME_P_LOWRANK = 3
SGTP_HEADER_FMT = "<IIIIIIdQ"  # magic, kind, seq, D, k, param, defect_f64, mac64 = 40 bytes
SGTP_HEADER_SIZE = struct.calcsize(SGTP_HEADER_FMT)


class TangentStreamError(RuntimeError):
    """Fail-closed error on malformed, out-of-order, or tampered tangent stream frames."""


@dataclass(frozen=True)
class DecodedTangentFrame:
    seq: int
    frame_kind: int
    tensor: np.ndarray
    stiefel_defect: float
    wire_nbytes: int
    dense_nbytes: int

    @property
    def compression_ratio(self) -> float:
        return self.dense_nbytes / max(1, self.wire_nbytes)


def polar_retract_order4_fp64(Y: np.ndarray) -> Tuple[np.ndarray, float]:
    """Deterministic order-4 polar retraction onto St(k, D) with QR pre-conditioning for large deltas."""
    arr = np.ascontiguousarray(Y, dtype=np.float64)
    if arr.ndim == 1:
        arr = arr.reshape(-1, 1)
    if arr.ndim != 2 or arr.shape[0] < arr.shape[1] or arr.shape[1] < 1:
        raise TangentStreamError(f"Invalid Stiefel shape: {arr.shape}")
    if not np.all(np.isfinite(arr)):
        raise TangentStreamError("Non-finite NaN/Inf detected in Stiefel state")

    D, k = arr.shape
    if k == 1:
        v = arr[:, 0]
        n2 = float(np.dot(v, v))
        if not math.isfinite(n2) or n2 <= 1e-300:
            raise TangentStreamError("Zero/degenerate vector norm in S^(D-1) retraction")
        inv_n = 1.0 / math.sqrt(n2)
        u = v * inv_n
        g = float(np.dot(u, u))
        e = 1.0 - g
        u = (u * (1.0 + 0.5 * e + 0.375 * e * e)).reshape(D, 1)
        u = np.ascontiguousarray(u, dtype=np.float64)
        defect = abs(float(np.dot(u[:, 0], u[:, 0])) - 1.0)
        return u, defect

    G = arr.T @ arr
    I_k = np.eye(k, dtype=np.float64)
    E = I_k - G
    err_init = float(np.linalg.norm(E, ord="fro"))
    if not math.isfinite(err_init):
        raise TangentStreamError("Overflow in Gram matrix evaluation")

    if err_init >= 0.45:
        Q, R = np.linalg.qr(arr, mode="reduced")
        diag_r = np.diag(R)
        if np.any(np.abs(diag_r) <= 1e-14):
            raise TangentStreamError("Rank-deficient tangent update rejected fail-closed")
        signs = np.where(diag_r >= 0.0, 1.0, -1.0)
        X = Q * signs
    else:
        X = arr

    for _ in range(2):
        G = X.T @ X
        E = I_k - G
        X = X @ (I_k + 0.5 * E + 0.375 * (E @ E))

    X = np.ascontiguousarray(X, dtype=np.float64)
    defect = float(np.linalg.norm(X.T @ X - I_k, ord="fro"))
    if not math.isfinite(defect) or defect > 1e-12:
        raise TangentStreamError(f"Retraction failed Stiefel tolerance (defect={defect:.3e})")
    return X, defect


def _compute_frame_mac64(key16: bytes, header_32b: bytes, reconstructed_x: np.ndarray) -> int:
    if not isinstance(key16, (bytes, bytearray)) or len(key16) != 16:
        raise ValueError("auth_key16 must be exactly 16 bytes")
    msg = header_32b + np.ascontiguousarray(reconstructed_x, dtype=np.float64).tobytes()
    return siphash24_u64(bytes(key16), msg)


class StiefelTangentStreamEncoder:
    """Adaptive I-Frame / Tangent P-Frame encoder with closed-loop reference synchronization."""

    def __init__(
        self,
        auth_key16: bytes,
        gop_size: int = 16,
        top_k_fraction: float = 0.05,
        max_approx_frob_err: float = 0.05,
        lowrank_r: int = 2,
    ) -> None:
        if len(auth_key16) != 16:
            raise ValueError("auth_key16 must be 16 bytes")
        if gop_size < 1:
            raise ValueError("gop_size must be >= 1")
        if not (0.0 < top_k_fraction <= 1.0):
            raise ValueError("top_k_fraction must be in (0, 1]")
        self._key16 = bytes(auth_key16)
        self.gop_size = int(gop_size)
        self.top_k_fraction = float(top_k_fraction)
        self.max_approx_frob_err = float(max_approx_frob_err)
        self.lowrank_r = max(1, int(lowrank_r))
        self._seq = 0
        self._ref: Optional[np.ndarray] = None

    @property
    def reference_state(self) -> Optional[np.ndarray]:
        return None if self._ref is None else self._ref.copy()

    def encode(self, X_target: np.ndarray, force_keyframe: bool = False) -> bytes:
        X_clean, defect_target = polar_retract_order4_fp64(X_target)
        D, k = X_clean.shape
        total_elems = D * k
        dense_payload_len = total_elems * 8

        need_iframe = (
            force_keyframe
            or self._ref is None
            or self._ref.shape != (D, k)
            or (self._seq % self.gop_size == 0)
        )

        if not need_iframe:
            delta = X_clean - self._ref
            flat_delta = delta.ravel()
            nnz_budget = max(1, min(total_elems, int(math.ceil(total_elems * self.top_k_fraction))))

            sparse_bytes_len = nnz_budget * 8
            best_packet: Optional[bytes] = None
            best_ref: Optional[np.ndarray] = None

            if sparse_bytes_len < int(0.8 * dense_payload_len):
                if nnz_budget < total_elems:
                    top_idx = np.argpartition(np.abs(flat_delta), -nnz_budget)[-nnz_budget:]
                    top_idx = np.sort(top_idx.astype(np.uint32))
                else:
                    top_idx = np.arange(total_elems, dtype=np.uint32)
                vals_f32 = flat_delta[top_idx].astype(np.float32)

                delta_hat = np.zeros(total_elems, dtype=np.float64)
                delta_hat[top_idx] = vals_f32.astype(np.float64)
                try:
                    X_hat, defect_hat = polar_retract_order4_fp64(self._ref + delta_hat.reshape(D, k))
                    approx_err = float(np.linalg.norm(X_clean - X_hat, ord="fro"))
                    if approx_err <= self.max_approx_frob_err:
                        body = top_idx.tobytes() + vals_f32.tobytes()
                        hdr_32 = struct.pack("<IIIIIId", SGTP_MAGIC, FRAME_P_SPARSE, self._seq, D, k, int(len(top_idx)), defect_hat)
                        mac64 = _compute_frame_mac64(self._key16, hdr_32, X_hat)
                        best_packet = hdr_32 + struct.pack("<Q", mac64) + body
                        best_ref = X_hat
                except TangentStreamError:
                    pass

            if best_packet is None and k >= 4:
                r = min(self.lowrank_r, k // 2)
                lr_bytes_len = (D * r + r * k) * 4
                if lr_bytes_len < int(0.8 * dense_payload_len):
                    U, S, Vt = np.linalg.svd(delta, full_matrices=False)
                    U_r = (U[:, :r] * S[:r]).astype(np.float32)
                    Vt_r = Vt[:r, :].astype(np.float32)
                    delta_lr = U_r.astype(np.float64) @ Vt_r.astype(np.float64)
                    try:
                        X_hat, defect_hat = polar_retract_order4_fp64(self._ref + delta_lr)
                        approx_err = float(np.linalg.norm(X_clean - X_hat, ord="fro"))
                        if approx_err <= self.max_approx_frob_err:
                            body = U_r.tobytes() + Vt_r.tobytes()
                            hdr_32 = struct.pack("<IIIIIId", SGTP_MAGIC, FRAME_P_LOWRANK, self._seq, D, k, int(r), defect_hat)
                            mac64 = _compute_frame_mac64(self._key16, hdr_32, X_hat)
                            best_packet = hdr_32 + struct.pack("<Q", mac64) + body
                            best_ref = X_hat
                    except TangentStreamError:
                        pass

            if best_packet is not None and best_ref is not None:
                self._ref = best_ref
                self._seq += 1
                return best_packet

        body = X_clean.tobytes()
        hdr_32 = struct.pack("<IIIIIId", SGTP_MAGIC, FRAME_I_FULL, self._seq, D, k, total_elems, defect_target)
        mac64 = _compute_frame_mac64(self._key16, hdr_32, X_clean)
        self._ref = X_clean
        self._seq += 1
        return hdr_32 + struct.pack("<Q", mac64) + body


class StiefelTangentStreamDecoder:
    """Fail-closed Stiefel I/P-Frame decoder with SipHash-2-4 MAC64 state lock."""

    def __init__(self, auth_key16: bytes) -> None:
        if len(auth_key16) != 16:
            raise ValueError("auth_key16 must be 16 bytes")
        self._key16 = bytes(auth_key16)
        self._expected_seq: Optional[int] = None
        self._ref: Optional[np.ndarray] = None

    @property
    def reference_state(self) -> Optional[np.ndarray]:
        return None if self._ref is None else self._ref.copy()

    def decode(self, packet: bytes) -> DecodedTangentFrame:
        if not isinstance(packet, (bytes, bytearray, memoryview)):
            raise TangentStreamError("Packet must be bytes-like")
        raw = bytes(packet)
        if len(raw) < SGTP_HEADER_SIZE:
            raise TangentStreamError(f"Packet too short ({len(raw)} < {SGTP_HEADER_SIZE})")

        magic, kind, seq, D, k, param, hdr_defect, wire_mac64 = struct.unpack(SGTP_HEADER_FMT, raw[:SGTP_HEADER_SIZE])
        if magic != SGTP_MAGIC:
            raise TangentStreamError(f"Invalid SGTP magic: {hex(magic)}")
        if D < 1 or k < 1 or D < k or not math.isfinite(hdr_defect):
            raise TangentStreamError(f"Invalid Stiefel dimensions/header metrics D={D}, k={k}")

        total_elems = D * k
        body = raw[SGTP_HEADER_SIZE:]

        if kind == FRAME_I_FULL:
            expected_len = total_elems * 8
            if len(body) != expected_len:
                raise TangentStreamError(f"I-Frame payload size mismatch ({len(body)} != {expected_len})")
            X_cand = np.frombuffer(body, dtype=np.float64).reshape(D, k).copy()
            if not np.all(np.isfinite(X_cand)):
                raise TangentStreamError("Non-finite values in I-Frame payload")
            _, defect = polar_retract_order4_fp64(X_cand)
            X_hat = X_cand
        elif kind == FRAME_P_SPARSE:
            if self._ref is None or self._expected_seq != seq or self._ref.shape != (D, k):
                raise TangentStreamError(
                    f"Out-of-sync P-Frame (seq={seq}, expected={self._expected_seq}, has_ref={self._ref is not None})"
                )
            nnz = int(param)
            if nnz < 1 or nnz > total_elems or len(body) != nnz * 8:
                raise TangentStreamError(f"Invalid sparse P-Frame nnz={nnz} len={len(body)}")
            idx_arr = np.frombuffer(body[: nnz * 4], dtype=np.uint32)
            val_arr = np.frombuffer(body[nnz * 4 :], dtype=np.float32)
            if not np.all(np.isfinite(val_arr)) or np.any(idx_arr >= total_elems):
                raise TangentStreamError("Corrupt indices or NaN/Inf in sparse P-Frame")
            delta_hat = np.zeros(total_elems, dtype=np.float64)
            delta_hat[idx_arr] = val_arr.astype(np.float64)
            X_hat, defect = polar_retract_order4_fp64(self._ref + delta_hat.reshape(D, k))
        elif kind == FRAME_P_LOWRANK:
            if self._ref is None or self._expected_seq != seq or self._ref.shape != (D, k):
                raise TangentStreamError(f"Out-of-sync low-rank P-Frame (seq={seq}, expected={self._expected_seq})")
            r = int(param)
            u_bytes = D * r * 4
            v_bytes = r * k * 4
            if r < 1 or r > k or len(body) != u_bytes + v_bytes:
                raise TangentStreamError(f"Invalid low-rank P-Frame r={r} len={len(body)}")
            U_r = np.frombuffer(body[:u_bytes], dtype=np.float32).reshape(D, r)
            Vt_r = np.frombuffer(body[u_bytes:], dtype=np.float32).reshape(r, k)
            if not (np.all(np.isfinite(U_r)) and np.all(np.isfinite(Vt_r))):
                raise TangentStreamError("NaN/Inf in low-rank P-Frame factors")
            X_hat, defect = polar_retract_order4_fp64(self._ref + U_r.astype(np.float64) @ Vt_r.astype(np.float64))
        else:
            raise TangentStreamError(f"Unknown SGTP frame_kind={kind}")

        expected_mac = _compute_frame_mac64(self._key16, raw[:32], X_hat)
        if wire_mac64 != expected_mac:
            raise TangentStreamError("SipHash-2-4 MAC64 verification failed on reconstructed Stiefel frame (tamper or drift)")

        self._ref = X_hat
        self._expected_seq = seq + 1
        return DecodedTangentFrame(
            seq=seq,
            frame_kind=kind,
            tensor=X_hat.copy(),
            stiefel_defect=defect,
            wire_nbytes=len(raw),
            dense_nbytes=SGTP_HEADER_SIZE + total_elems * 8,
        )
