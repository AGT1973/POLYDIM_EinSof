"""
PMTP Sovereign Real-Time Loop ($0 USD, 100% Local, Zero-Cloud):
===============================================================
1. SpeculativeSafetyGate: evaluates PmtpAdmissibilityGate (Gates 1-3) and irreversible-action
   policies asynchronously in parallel with speculative compute, blocking ONLY at commit time
   and requiring explicit human confirmation for high-risk side effects.
2. LocalPhysicalBrakeMonitor: polls hardware cursor displacement / Esc key (<50 us) and
   atomically sets PMTP_PREEMPT_ABORT_BIT on PmtpShmBus slabs for instant human override.
3. LocalDeltaScreenTileStream: 64x64 macroblock differential frame codec in local RAM
   authenticated with SipHash-2-4 MAC64 (zero WebRTC/WAN upload).
"""
from __future__ import annotations

import ctypes
import math
import os
import struct
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from pmtp.pmtp_admissibility import AdmissibilityVerdict, PmtpAdmissibilityGate
from pmtp.pmtp_types import siphash24_u64


class ActionRiskClass(str, Enum):
    SAFE_READ = "SAFE_READ"
    SAFE_COMPUTE = "SAFE_COMPUTE"
    LOCAL_DRAFT = "LOCAL_DRAFT"
    FILE_DELETE = "FILE_DELETE"
    EXTERNAL_NETWORK_SEND = "EXTERNAL_NETWORK_SEND"
    CREDENTIAL_MUTATION = "CREDENTIAL_MUTATION"
    PAYMENT_EXECUTION = "PAYMENT_EXECUTION"
    SYSTEM_DESTRUCTIVE = "SYSTEM_DESTRUCTIVE"


HIGH_RISK_ACTIONS = frozenset({
    ActionRiskClass.FILE_DELETE,
    ActionRiskClass.EXTERNAL_NETWORK_SEND,
    ActionRiskClass.CREDENTIAL_MUTATION,
    ActionRiskClass.PAYMENT_EXECUTION,
    ActionRiskClass.SYSTEM_DESTRUCTIVE,
})


class SafetyCommitBlockedError(RuntimeError):
    """Raised fail-closed when parallel admissibility fails or high-risk action lacks human approval."""


@dataclass(frozen=True)
class SafetyEvaluationResult:
    action_name: str
    risk_class: ActionRiskClass
    requires_human_approval: bool
    admissibility: AdmissibilityVerdict
    reason: str


@dataclass
class SpeculativeTicket:
    action_name: str
    risk_class: ActionRiskClass
    future: Future


class SpeculativeSafetyGate:
    """Runs Gate 1-3 admissibility + risk classification in parallel with speculative execution."""

    _RISK_KEYWORDS: Dict[str, ActionRiskClass] = {
        "rm ": ActionRiskClass.FILE_DELETE,
        "del ": ActionRiskClass.FILE_DELETE,
        "unlink": ActionRiskClass.FILE_DELETE,
        "delete": ActionRiskClass.FILE_DELETE,
        "send_email": ActionRiskClass.EXTERNAL_NETWORK_SEND,
        "smtp": ActionRiskClass.EXTERNAL_NETWORK_SEND,
        "webhook": ActionRiskClass.EXTERNAL_NETWORK_SEND,
        "payment": ActionRiskClass.PAYMENT_EXECUTION,
        "checkout": ActionRiskClass.PAYMENT_EXECUTION,
        "secret": ActionRiskClass.CREDENTIAL_MUTATION,
        "api_key": ActionRiskClass.CREDENTIAL_MUTATION,
        "format ": ActionRiskClass.SYSTEM_DESTRUCTIVE,
    }

    def __init__(
        self,
        admissibility_gate: Optional[PmtpAdmissibilityGate] = None,
        max_workers: int = 2,
    ) -> None:
        self._gate = admissibility_gate or PmtpAdmissibilityGate()
        self._pool = ThreadPoolExecutor(max_workers=max(1, int(max_workers)), thread_name_prefix="pmtp_spec_gate")

    @classmethod
    def classify_action(cls, action_name: str, explicit_risk: Optional[ActionRiskClass] = None) -> ActionRiskClass:
        if explicit_risk is not None:
            return ActionRiskClass(explicit_risk)
        low = str(action_name).lower()
        for kw, rc in cls._RISK_KEYWORDS.items():
            if kw in low:
                return rc
        return ActionRiskClass.SAFE_COMPUTE

    def submit_speculative(
        self,
        action_name: str,
        state_tensor: np.ndarray,
        reference_subspace: Optional[np.ndarray] = None,
        explicit_risk: Optional[ActionRiskClass] = None,
        alignment_mode: str = "grassmann_quotient",
    ) -> SpeculativeTicket:
        snap = np.ascontiguousarray(state_tensor, dtype=np.float64).copy()
        ref_snap = None if reference_subspace is None else np.ascontiguousarray(reference_subspace, dtype=np.float64).copy()
        risk = self.classify_action(action_name, explicit_risk)

        def _worker() -> SafetyEvaluationResult:
            verdict = self._gate.evaluate(
                snap,
                reference=ref_snap,
                mode=alignment_mode,
            )
            needs_human = risk in HIGH_RISK_ACTIONS
            reason = "HIGH_RISK_HUMAN_REVIEW_REQUIRED" if needs_human else verdict.reason
            return SafetyEvaluationResult(
                action_name=action_name,
                risk_class=risk,
                requires_human_approval=needs_human,
                admissibility=verdict,
                reason=reason,
            )

        return SpeculativeTicket(action_name=action_name, risk_class=risk, future=self._pool.submit(_worker))

    def await_commit(
        self,
        ticket: SpeculativeTicket,
        human_approved: bool = False,
        timeout_s: float = 5.0,
    ) -> SafetyEvaluationResult:
        res: SafetyEvaluationResult = ticket.future.result(timeout=timeout_s)
        if not res.admissibility.admitted:
            raise SafetyCommitBlockedError(
                f"Parallel Gate rejected '{res.action_name}': {res.admissibility.reason}"
            )
        if res.requires_human_approval and not human_approved:
            raise SafetyCommitBlockedError(
                f"Human confirmation required before committing high-risk action '{res.action_name}' ({res.risk_class.value})"
            )
        return res

    def close(self) -> None:
        self._pool.shutdown(wait=True)


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


def _default_os_cursor_and_esc() -> Tuple[Tuple[int, int], bool]:
    if os.name == "nt":
        try:
            user32 = ctypes.windll.user32
            pt = _POINT()
            ok = user32.GetCursorPos(ctypes.byref(pt))
            esc_down = bool(user32.GetAsyncKeyState(0x1B) & 0x8000)
            pos = (int(pt.x), int(pt.y)) if ok else (0, 0)
            return pos, esc_down
        except Exception:
            return (0, 0), False
    return (0, 0), False


class LocalPhysicalBrakeMonitor:
    """Instant human-in-the-loop override: trips PMTP_PREEMPT_ABORT_BIT on physical mouse move or Esc."""

    def __init__(
        self,
        bus: Any,
        slab_id: int,
        mouse_deadzone_px: float = 14.0,
        sensor_fn: Optional[Callable[[], Tuple[Tuple[int, int], bool]]] = None,
    ) -> None:
        self._bus = bus
        self._slab_id = slab_id
        self.mouse_deadzone_px = float(mouse_deadzone_px)
        self._sensor = sensor_fn or _default_os_cursor_and_esc
        self._anchor_pos, _ = self._sensor()
        self.tripped = False
        self.trip_reason = ""

    def rearm(self) -> None:
        self._anchor_pos, _ = self._sensor()
        self.tripped = False
        self.trip_reason = ""
        self._bus.clear_control_signals(self._slab_id, clear_preempt=True, clear_steer=False)

    def check_and_preempt(self) -> bool:
        pos, esc_pressed = self._sensor()
        if esc_pressed:
            self.tripped = True
            self.trip_reason = "PHYSICAL_ESC_KEY"
            self._bus.signal_preempt_abort(self._slab_id)
            return True
        dx = float(pos[0] - self._anchor_pos[0])
        dy = float(pos[1] - self._anchor_pos[1])
        dist = math.hypot(dx, dy)
        if dist >= self.mouse_deadzone_px:
            self.tripped = True
            self.trip_reason = f"PHYSICAL_MOUSE_OVERRIDE({dist:.1f}px)"
            self._bus.signal_preempt_abort(self._slab_id)
            return True
        return False


TILE_MAGIC = 0x504C5444  # 'DTLP'
TILE_HDR_FMT = "<IIIIIIQ"  # magic, seq, H, W, C, tile_and_count, mac64 = 32 bytes
TILE_HDR_SIZE = struct.calcsize(TILE_HDR_FMT)


class LocalDeltaScreenTileStream:
    """Zero-cloud 64x64 macroblock differential frame codec in local RAM with SipHash-2-4 integrity."""

    def __init__(self, auth_key16: bytes, tile_size: int = 64) -> None:
        if len(auth_key16) != 16:
            raise ValueError("auth_key16 must be 16 bytes")
        if tile_size < 8 or tile_size > 512:
            raise ValueError("tile_size must be in [8, 512]")
        self._key16 = bytes(auth_key16)
        self.tile_size = int(tile_size)
        self._enc_ref: Optional[np.ndarray] = None
        self._dec_ref: Optional[np.ndarray] = None
        self._seq = 0

    def _mac64(self, hdr_24: bytes, frame: np.ndarray) -> int:
        return siphash24_u64(self._key16, hdr_24 + np.ascontiguousarray(frame, dtype=np.uint8).tobytes())

    def encode_frame(self, frame: np.ndarray, force_keyframe: bool = False) -> bytes:
        arr = np.ascontiguousarray(frame, dtype=np.uint8)
        if arr.ndim != 3:
            raise ValueError(f"Expected HxWxC uint8 frame, got shape={arr.shape}")
        H, W, C = arr.shape
        ts = self.tile_size
        n_ty = (H + ts - 1) // ts
        n_tx = (W + ts - 1) // ts

        is_key = force_keyframe or self._enc_ref is None or self._enc_ref.shape != (H, W, C)
        chunks: List[bytes] = []
        dirty_count = 0

        for ty in range(n_ty):
            y0, y1 = ty * ts, min(H, (ty + 1) * ts)
            for tx in range(n_tx):
                x0, x1 = tx * ts, min(W, (tx + 1) * ts)
                tile = arr[y0:y1, x0:x1, :]
                if is_key or not np.array_equal(tile, self._enc_ref[y0:y1, x0:x1, :]):
                    raw_tile = np.ascontiguousarray(tile).tobytes()
                    chunks.append(struct.pack("<HHI", ty, tx, len(raw_tile)) + raw_tile)
                    dirty_count += 1

        self._enc_ref = arr.copy()
        packed_meta = ((ts & 0xFFFF) << 16) | (dirty_count & 0xFFFF)
        hdr_24 = struct.pack("<IIIIII", TILE_MAGIC, self._seq, H, W, C, packed_meta)
        mac = self._mac64(hdr_24, self._enc_ref)
        self._seq += 1
        return hdr_24 + struct.pack("<Q", mac) + b"".join(chunks)

    def decode_frame(self, packet: bytes) -> Tuple[np.ndarray, int]:
        raw = bytes(packet)
        if len(raw) < TILE_HDR_SIZE:
            raise ValueError("Truncated tile packet")
        magic, seq, H, W, C, packed_meta, wire_mac = struct.unpack(TILE_HDR_FMT, raw[:TILE_HDR_SIZE])
        if magic != TILE_MAGIC:
            raise ValueError("Invalid tile stream magic")
        ts = (packed_meta >> 16) & 0xFFFF
        dirty_count = packed_meta & 0xFFFF

        if self._dec_ref is None or self._dec_ref.shape != (H, W, C):
            canvas = np.zeros((H, W, C), dtype=np.uint8)
        else:
            canvas = self._dec_ref.copy()

        off = TILE_HDR_SIZE
        for _ in range(dirty_count):
            if off + 8 > len(raw):
                raise ValueError("Corrupt tile chunk header")
            ty, tx, tlen = struct.unpack("<HHI", raw[off : off + 8])
            off += 8
            if off + tlen > len(raw):
                raise ValueError("Truncated tile payload")
            y0, y1 = ty * ts, min(H, (ty + 1) * ts)
            x0, x1 = tx * ts, min(W, (tx + 1) * ts)
            expected_tlen = (y1 - y0) * (x1 - x0) * C
            if tlen != expected_tlen:
                raise ValueError(f"Tile byte length mismatch ({tlen} != {expected_tlen})")
            canvas[y0:y1, x0:x1, :] = np.frombuffer(raw[off : off + tlen], dtype=np.uint8).reshape(y1 - y0, x1 - x0, C)
            off += tlen

        if off != len(raw):
            raise ValueError("Trailing unparsed bytes in tile packet")

        calc_mac = self._mac64(raw[:24], canvas)
        if calc_mac != wire_mac:
            raise RuntimeError("SipHash-2-4 MAC64 failed on reconstructed local desktop frame")
        self._dec_ref = canvas
        return canvas.copy(), dirty_count
