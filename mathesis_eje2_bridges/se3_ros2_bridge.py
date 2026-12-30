#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Mathesis Eje 2 Bridge 1: Geometric Robotics SE(3) / SO(3) + Zero-Copy ROS 2 IPC
================================================================================
- Exact Lie-group exponential map exp_se3(xi) and logarithm map log_se3(T)
  via Rodrigues' rotation formula + left Jacobian V(omega) / V^{-1}(omega),
  avoiding Euler gimbal lock and quaternion drift.
- Zero-copy PoseStamped / Twist tensor transport over PmtpShmBus (compatible
  with Iceoryx / ROS 2 loaned-message pattern) with BLAKE2s MAC & SO(3) check.
- Native Mathesis (.mth) compilation & execution with EXP_SE3 + Lean 4 PCC.
"""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import numpy as np

SUITE_ROOT = Path(__file__).resolve().parents[1]
for p in (str(SUITE_ROOT), str(Path(__file__).resolve().parent)):
    if p not in sys.path:
        sys.path.insert(0, p)

try:
    from mthc import compile_mathesis
except ImportError:
    from Mathesis.mthc import compile_mathesis
from pmtp.pmtp_shm_bus import PmtpShmBus


def hat_so3(w: np.ndarray) -> np.ndarray:
    wx, wy, wz = float(w[0]), float(w[1]), float(w[2])
    return np.array([[0.0, -wz, wy], [wz, 0.0, -wx], [-wy, wx, 0.0]], dtype=np.float64)


def vee_so3(W: np.ndarray) -> np.ndarray:
    return np.array([W[2, 1] - W[1, 2], W[0, 2] - W[2, 0], W[1, 0] - W[0, 1]], dtype=np.float64) * 0.5


def exp_so3(w: np.ndarray) -> np.ndarray:
    w = np.asarray(w, dtype=np.float64).reshape(3)
    if not np.all(np.isfinite(w)):
        raise ValueError("Non-finite angular velocity in exp_so3")
    theta = float(np.linalg.norm(w))
    W = hat_so3(w)
    if theta < 1e-8:
        t2 = theta * theta
        return np.eye(3) + (1.0 - t2 / 6.0) * W + (0.5 - t2 / 24.0) * (W @ W)
    return np.eye(3) + (math.sin(theta) / theta) * W + ((1.0 - math.cos(theta)) / (theta * theta)) * (W @ W)


def exp_se3(xi: np.ndarray) -> np.ndarray:
    """xi = [v(3), w(3)] in R^6 -> homogeneous matrix T in SE(3) (4x4)."""
    xi = np.asarray(xi, dtype=np.float64).reshape(6)
    if not np.all(np.isfinite(xi)):
        raise ValueError("Non-finite twist vector in exp_se3")
    v, w = xi[:3], xi[3:]
    theta = float(np.linalg.norm(w))
    W = hat_so3(w)
    R = exp_so3(w)
    if theta < 1e-8:
        t2 = theta * theta
        V = np.eye(3) + (0.5 - t2 / 24.0) * W + (1.0 / 6.0 - t2 / 120.0) * (W @ W)
    else:
        V = (
            np.eye(3)
            + ((1.0 - math.cos(theta)) / (theta * theta)) * W
            + ((theta - math.sin(theta)) / (theta ** 3)) * (W @ W)
        )
    T = np.eye(4, dtype=np.float64)
    T[:3, :3] = R
    T[:3, 3] = V @ v
    return T


def log_se3(T: np.ndarray) -> np.ndarray:
    """Inverse map SE(3) -> se(3) twist [v(3), w(3)]."""
    T = np.asarray(T, dtype=np.float64)
    if T.shape != (4, 4) or not np.all(np.isfinite(T)):
        raise ValueError("Invalid 4x4 SE(3) matrix")
    R = T[:3, :3]
    if float(np.linalg.norm(R.T @ R - np.eye(3), ord="fro")) > 1e-6:
        raise ValueError("Rotation block violates SO(3) orthogonality")
    p = T[:3, 3]
    cos_t = max(-1.0, min(1.0, 0.5 * (float(np.trace(R)) - 1.0)))
    theta = math.acos(cos_t)
    if theta < 1e-8:
        W = 0.5 * (R - R.T)
        w = vee_so3(W)
        V_inv = np.eye(3) - 0.5 * W + (1.0 / 12.0) * (W @ W)
    elif abs(math.pi - theta) < 1e-6:
        # Near pi: extract axis from symmetric part (R + I)/2
        diag = np.maximum(0.0, np.diag(R) + 1.0)
        idx = int(np.argmax(diag))
        axis = np.zeros(3, dtype=np.float64)
        axis[idx] = math.sqrt(diag[idx] * 0.5)
        for j in range(3):
            if j != idx and axis[idx] > 1e-12:
                axis[j] = (R[j, idx] + R[idx, j]) / (4.0 * axis[idx])
        axis /= max(1e-12, float(np.linalg.norm(axis)))
        w = theta * axis
        W = hat_so3(w)
        half_t = 0.5 * theta
        V_inv = np.eye(3) - 0.5 * W + (1.0 / (theta * theta) - (1.0 + math.cos(theta)) / (2.0 * theta * math.sin(theta))) * (W @ W)
    else:
        W = (theta / (2.0 * math.sin(theta))) * (R - R.T)
        w = vee_so3(W)
        t2 = theta * theta
        V_inv = np.eye(3) - 0.5 * W + (1.0 / t2 - (1.0 + math.cos(theta)) / (2.0 * theta * math.sin(theta))) * (W @ W)
    v = V_inv @ p
    return np.concatenate([v, w])


@dataclass
class Se3RelayReceipt:
    slab_descriptor: str
    so3_defect: float
    roundtrip_err: float
    mathesis_exit_code: int
    lean_verified: bool


def publish_se3_pose_zero_copy(
    bus: PmtpShmBus,
    T: np.ndarray,
    work_dir: Optional[Path] = None,
    verify_lean: bool = True,
) -> Tuple[np.ndarray, Se3RelayReceipt]:
    """
    Publishes a 12-float SE(3) pose [R_3x3.ravel(), t_3] over PmtpShmBus zero-copy SHM
    (ROS 2 PoseStamped binary layout) and runs native EXP_SE3 Mathesis verification.
    """
    R = T[:3, :3]
    so3_defect = float(np.linalg.norm(R.T @ R - np.eye(3), ord="fro"))
    if so3_defect > 1e-12:
        raise ValueError(f"SO(3) defect too large before SHM relay: {so3_defect:.3e}")

    payload = np.concatenate([R.ravel(), T[:3, 3]]).astype(np.float64)
    desc = bus.publish_tensor(payload)
    recovered = bus.read_tensor(desc, verify_stiefel=False, verify_mac=True)
    T_rec = np.eye(4, dtype=np.float64)
    T_rec[:3, :3] = recovered[:9].reshape(3, 3)
    T_rec[:3, 3] = recovered[9:12]
    roundtrip_err = float(np.max(np.abs(T - T_rec)))

    rc = 0
    lean_ok = False
    if work_dir is not None:
        import subprocess
        work_dir.mkdir(parents=True, exist_ok=True)
        mth_src = "\n".join([
            "ROT_LIE_SO|DEST=0x1000|D=12|SAGES=POINCARE",
            "EXP_SE3|DEST=0x2000|A=0x1000|D=12|THETA=0.05",
            "HALT_EQUILIBRIUM|DEST=0x2000|D=12",
        ])
        is_win = sys.platform == "win32"
        is_linux = sys.platform.startswith("linux")
        target = "win64" if is_win else "linux64"
        exe = work_dir / ("se3_pose_verify.exe" if is_win else "se3_pose_verify")
        meta = compile_mathesis(mth_src, str(exe), target=target, emit_proof=True, verify_lean=verify_lean)
        lean_ok = bool(meta.get("lean_verified", False))
        rc = subprocess.run([str(exe)], stdin=subprocess.DEVNULL, capture_output=True, timeout=15).returncode if (is_win or is_linux) else 0

    return T_rec, Se3RelayReceipt(
        slab_descriptor=desc,
        so3_defect=so3_defect,
        roundtrip_err=roundtrip_err,
        mathesis_exit_code=rc,
        lean_verified=lean_ok,
    )
