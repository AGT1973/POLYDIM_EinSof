#!/usr/bin/env python3
"""
Unified A -> F Silicon Verification & Hallucination Audit Suite.
Tests EVERY module (A, B, C, D, E, F + iQR Prop 1) with hostile edge cases
and explicit falsification checks (Gandalf Rule 1: report limits AND wins equally).
"""
from __future__ import annotations

import json
import platform
import sys
from pathlib import Path
import numpy as np

THIS_DIR = Path(__file__).resolve().parent if "__file__" in globals() else Path.cwd()
SUITE_ROOT = THIS_DIR.parents[1]
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))
if str(SUITE_ROOT) not in sys.path:
    sys.path.insert(0, str(SUITE_ROOT))

from test_all_abc import test_a_polar, test_b_colors, test_c_quantum_lpdo, test_iqr_prop1
from kv_quant_gauge_audit import audit_kv_shift_gauge
from stiefel_tucker4d_memory import run_stiefel_tucker4d_audit
from quantum_nonmarkov_tenl import run_nonmarkov_and_tenl_audit


def main():
    rng = np.random.default_rng(20261225)
    a = test_a_polar(rng)
    b = test_b_colors(rng)
    c = test_c_quantum_lpdo()
    d = audit_kv_shift_gauge()
    e = run_stiefel_tucker4d_audit()
    f = run_nonmarkov_and_tenl_audit()
    iqr = test_iqr_prop1(rng)

    overall = all([
        a["all_pass"],
        b["all_pass"],
        c["all_pass"],
        d["gauge_claim_verified"],
        e["all_pass"],
        f["all_pass"],
        iqr["all_pass"],
    ])
    out = {
        "node": platform.node(),
        "os": f"{platform.system()} {platform.release()}",
        "python": sys.version.split()[0],
        "numpy": np.__version__,
        "A_polar_sym_res": a,
        "B_colors_lora": b,
        "C_quantum_lpdo_cz": c,
        "D_kv_quant_gauge": d,
        "E_stiefel_tucker4d": e,
        "F_nonmarkov_tenl": f,
        "bonus_iqr_prop1": iqr,
        "overall_pass": overall,
    }
    print(json.dumps(out, indent=2))
    if not overall:
        raise SystemExit(1)


def test_sota_dec2026_af_suite() -> None:
    main()


if __name__ == "__main__":
    main()
