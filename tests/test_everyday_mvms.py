#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Adversarial & Control-X Verification Suite for the 10 Everyday MVMs
===================================================================
Validates zero-token PmtpShmBus transport, St(k, D) polar invariants,
3-level admissibility fail-closed gates, Control-X falsification, and
native Mathesis (.mth) PE32+/ELF64 compilation & execution across all 10 MVMs.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

SUITE_ROOT = Path(__file__).resolve().parents[1]
LAB_DIR = SUITE_ROOT / "einsof_mvm_lab"
for _p in (str(SUITE_ROOT), str(LAB_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from everyday_mvms import (  # noqa: E402
    EVERYDAY_MVM_SPECS,
    EverydayMvmSwarm,
    ZeroTokenProtocolViolation,
    safe_polar_project_fp64,
)


@pytest.mark.slow
def test_all_10_everyday_mvms_individually():
    native_exec_supported = sys.platform == "win32" or sys.platform.startswith("linux")
    swarm = EverydayMvmSwarm(shm_prefix="t_indiv")
    try:
        assert len(EVERYDAY_MVM_SPECS) == 10
        for spec in EVERYDAY_MVM_SPECS:
            for class_idx, expected_label in enumerate(spec.labels):
                vec = swarm.encode_edge_for_intent(spec.mvm_id, class_idx)
                rec, rcpt = swarm.relay_vector_slab(spec.mvm_id, vec, reference=vec, mode="basis_fixed")
                assert rcpt.admitted is True
                assert rcpt.inter_mvm_tokens == 0
                assert rcpt.stiefel_defect <= 1e-12
                if native_exec_supported:
                    assert rcpt.mathesis_compiled is True
                    assert rcpt.mathesis_exit_code == 0
                else:
                    # Honest non-execution on OS without native Mach-O emitter (e.g., macOS)
                    assert rcpt.mathesis_compiled is False
                    assert rcpt.mathesis_exit_code == -1
                assert rcpt.decision_label == expected_label
                assert rcpt.confidence >= 0.999
                assert float(np.max(np.abs(rec - vec))) == 0.0
    finally:
        swarm.close()


def test_10_mvm_zero_token_chain_end_to_end():
    native_exec_supported = sys.platform == "win32" or sys.platform.startswith("linux")
    swarm = EverydayMvmSwarm(shm_prefix="t_chain")
    try:
        receipts = swarm.run_10_mvm_zero_token_chain(initial_class_idx=1)
        assert len(receipts) == 10
        assert sum(r.inter_mvm_tokens for r in receipts) == 0
        assert all(r.admitted for r in receipts)
        if native_exec_supported:
            assert all(r.mathesis_compiled and r.mathesis_exit_code == 0 for r in receipts)
        else:
            assert all((not r.mathesis_compiled) and r.mathesis_exit_code == -1 for r in receipts)
        assert all(r.stiefel_defect <= 1e-12 for r in receipts)
        assert len({r.slab_id for r in receipts}) == 10
    finally:
        swarm.close()


def test_control_x_falsification_and_gauge_rejection():
    swarm = EverydayMvmSwarm(shm_prefix="t_ctrlx")
    try:
        spec = EVERYDAY_MVM_SPECS[0]
        vec = swarm.encode_edge_for_intent(spec.mvm_id, 0)
        # Control X 1: Antipodal/sign flip (-vec) represents same Grassmann subspace,
        # so grassmann_quotient admits it, whereas basis_fixed MUST reject!
        _rec_g, rcpt_g = swarm.relay_vector_slab(spec.mvm_id, -vec, reference=vec, mode="grassmann_quotient")
        assert rcpt_g.admitted is True
        rec_b, rcpt_b = swarm.relay_vector_slab(spec.mvm_id, -vec, reference=vec, mode="basis_fixed")
        assert rcpt_b.admitted is False
        assert rec_b.size == 0

        # Control X 2: Independent random Stiefel anchor -> Gate 3 must collapse & reject
        other = swarm.encode_edge_for_intent(spec.mvm_id, 2)
        _rec_x, rcpt_x = swarm.relay_vector_slab(spec.mvm_id, other, reference=vec, mode="grassmann_quotient")
        assert rcpt_x.admitted is False
    finally:
        swarm.close()


def test_redteam_adversarial_hostile_inputs_and_zero_text_lock():
    swarm = EverydayMvmSwarm(shm_prefix="t_red")
    try:
        # 1. Zero-text 1D leak rejections
        for hostile_1d in (
            "Hello world",
            b'{"intent": "triage"}',
            {"msg": "json"},
            ["token1", "token2"],
            np.array(["raw", "text"]),
        ):
            with pytest.raises(ZeroTokenProtocolViolation):
                swarm.relay_vector_slab("MVM-01", hostile_1d)

        # 2. NaN / Inf / Collinear / Zero / Empty / k > D fail-closed rejections
        for bad_mat in (
            np.array([[1.0, np.nan], [0.0, 1.0], [0.0, 0.0]]),
            np.array([[np.inf, 0.0], [0.0, 1.0], [0.0, 0.0]]),
            np.array([[1.0, 2.0], [2.0, 4.0], [3.0, 6.0]]),
            np.zeros((16, 4), dtype=np.float64),
            np.empty((0, 4), dtype=np.float64),
            np.eye(2, 4, dtype=np.float64),
        ):
            with pytest.raises(ValueError):
                safe_polar_project_fp64(bad_mat)

        # 3. Extreme-scale invariance (1e160 and 1e-160) must stay accurate without overflow/underflow
        rng = np.random.default_rng(77)
        base = rng.standard_normal((64, 4))
        q_big, def_big = safe_polar_project_fp64(base * 1e160)
        q_small, def_small = safe_polar_project_fp64(base * 1e-160)
        assert def_big <= 1e-13
        assert def_small <= 1e-13
        assert float(np.max(np.abs(q_big - q_small))) <= 1e-12
    finally:
        swarm.close()
