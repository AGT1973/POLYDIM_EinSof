#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pytest suite verifying Eje 2 Bridges (SE(3)/ROS 2, Symplectic MD, Quant/Actuarial)."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

EJE2_DIR = Path(__file__).resolve().parent
SUITE_ROOT = EJE2_DIR.parent
for p in (str(EJE2_DIR), str(SUITE_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from se3_ros2_bridge import exp_se3, log_se3, publish_se3_pose_zero_copy
from symplectic_md_bridge import run_symplectic_velocity_verlet
from quant_actuarial_bridge import neumaier_sum, run_quant_actuarial_pipeline
from pmtp.pmtp_shm_bus import PmtpShmBus


def test_se3_lie_roundtrip_and_zero_copy_ros2(tmp_path: Path) -> None:
    xi = np.array([0.4, -0.2, 1.1, 0.35, -0.7, 0.55], dtype=np.float64)
    T = exp_se3(xi)
    xi_rec = log_se3(T)
    assert np.max(np.abs(xi - xi_rec)) <= 1e-12

    # Gimbal-lock pitch = pi/2 region
    xi_gimbal = np.array([0.1, 0.2, 0.3, 0.0, np.pi / 2.0, 0.0], dtype=np.float64)
    assert np.max(np.abs(xi_gimbal - log_se3(exp_se3(xi_gimbal)))) <= 1e-12

    bus = PmtpShmBus(prefix="eje2_se3_ros2", max_slabs=8, max_dim=1024)
    has_lean = shutil.which("lean") is not None
    try:
        T_rec, rcpt = publish_se3_pose_zero_copy(bus, T, work_dir=tmp_path, verify_lean=has_lean)
        assert rcpt.so3_defect <= 1e-14
        assert rcpt.roundtrip_err == 0.0
        if has_lean:
            assert rcpt.lean_verified is True
        assert rcpt.mathesis_exit_code == 0
        assert np.allclose(T, T_rec, atol=0.0)
    finally:
        try:
            bus.stop_watchdog()
        except Exception:
            pass
        bus.release_all()


def test_symplectic_md_energy_conservation(tmp_path: Path) -> None:
    q0 = np.array([1.0, -0.5, 0.25, 0.0], dtype=np.float64)
    p0 = np.array([0.0, 0.8, -0.4, 0.6], dtype=np.float64)
    frame = np.random.default_rng(7).standard_normal((16, 4))
    res = run_symplectic_velocity_verlet(
        q0=q0,
        p0=p0,
        grad_potential=lambda q: q,  # harmonic oscillator V(q) = 0.5 ||q||^2
        potential_energy=lambda q: 0.5 * float(np.sum(q * q)),
        dt=0.005,
        steps=5000,
        frame_matrix=frame,
        work_dir=tmp_path,
    )
    assert res.max_rel_energy_drift <= 2e-5
    assert res.final_frame_stiefel_defect <= 1e-14
    assert res.mathesis_exit_code == 0


def test_quant_actuarial_pipeline(tmp_path: Path) -> None:
    assert abs(neumaier_sum(np.array([1.0, 1e100, 1.0, -1e100])) - 2.0) < 1e-9

    with pytest.raises(ValueError):
        neumaier_sum(np.array([1.0, float("nan")]))

    rng = np.random.default_rng(20261204)
    # 120 periods x 6 asset factors (strong common factor + idiosyncratic)
    F = rng.standard_normal((120, 2))
    L = rng.standard_normal((2, 6))
    returns = F @ L + 0.1 * rng.standard_normal((120, 6))
    weights = np.array([0.2, 0.2, 0.15, 0.15, 0.15, 0.15], dtype=np.float64)

    rcpt = run_quant_actuarial_pipeline(returns, weights, n_scenarios=20000, k_factors=4, work_dir=tmp_path / "q")
    assert rcpt.factor_stiefel_defect <= 1e-14
    assert rcpt.tvar_99 >= rcpt.var_99
    assert rcpt.m2b_binary_bytes > 0
    assert rcpt.mthc_neumaier_exit_code == 0
    assert (tmp_path / "q" / "quant_slab.bin").exists()
