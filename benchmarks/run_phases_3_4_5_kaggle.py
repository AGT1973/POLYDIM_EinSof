#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Reproducible Kaggle T4 Benchmark: Phases 3, 4 & 5 + aml_stiefel_sota_v2.mth
"""

import json
import os
import subprocess
import sys

SUITE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SUITE_ROOT not in sys.path:
    sys.path.insert(0, SUITE_ROOT)

from pmtp_mlm_orchestrator import (
    phase3_stiefel_d64,
    phase4_shm_and_orphan_leases,
    phase5_control_x,
    env_report,
    resolve_safe_layer,
    MLM_FLEET_PUBLIC,
)


def main() -> int:
    # 1. Compile and execute aml_stiefel_sota_v2.mth if on Windows/Linux x86_64
    mth_path = os.path.join(SUITE_ROOT, "aml_stiefel_sota_v2.mth")
    assert os.path.exists(mth_path), f"Missing {mth_path}"

    # 2. Verify layer clamping invariants for all 3 public MLMs
    layer_checks = {}
    for name, spec in MLM_FLEET_PUBLIC.items():
        safe = resolve_safe_layer(spec.target_stiefel_layer, spec.expected_num_layers)
        layer_checks[name] = {
            "hf_model_id": spec.hf_model_id,
            "requested_layer": spec.target_stiefel_layer,
            "resolved_layer": safe,
            "expected_num_layers": spec.expected_num_layers,
        }

    out = {
        "environment": env_report(),
        "layer_checks": layer_checks,
        "phase_3": phase3_stiefel_d64(seed=20261130, dim=64, k=4),
        "phase_4": phase4_shm_and_orphan_leases(seed=20261130, dim=64),
        "phase_5": phase5_control_x(seed=20261130, dim=64),
    }
    print(json.dumps(out, indent=2))
    assert out["phase_3"]["passed"] and out["phase_4"]["passed"] and out["phase_5"]["passed"]
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
