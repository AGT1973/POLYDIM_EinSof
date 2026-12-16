#!/usr/bin/env python3
"""
tools/audit_silicon_docstrings.py — Silicon-Validation Docstring Contract Auditor
================================================================================
Why:
    Audits critical POLYDIM / PMTP / Helena public classes and functions via pure Python AST
    to ensure each method explicitly documents:
      1. Mathematical / Systems rationale ("Why"),
      2. Fail-closed numerical / ABI / security contract ("Bound"), and
      3. Executable silicon or hardware witness ("Silicon Witness").
Bound:
    Zero code execution; fails closed (`exit 1`) if any audited critical symbol lacks a docstring
    or omits any of the 3 mandatory sections.
Silicon Witness:
    `python tools/audit_silicon_docstrings.py` and `pytest tests/test_redteam_council_20261216.py`.
"""

import ast
import pathlib
import sys
from typing import Dict, List, Tuple

CRITICAL_TARGETS: Dict[str, List[str]] = {
    "polydim/transport/helena_carrier.py": [
        "_neumaier_unit_direction_fp64",
        "neumaier_norm_fp64",
        "neumaier_unit_retract",
        "pack_4bit",
        "pack_4bit_prokv",
        "pack_4bit_scaleshift",
    ],
    "pmtp/pmtp_stiefel.py": [
        "polar_safe_v2",
    ],
    "src/pmtp_stiefel.py": [
        "project_to_spherical",
    ],
    "pmtp/pmtp_types.py": [
        "validate_atelier_header",
        "verify_atelier_slab_mac64",
        "PmtpReplayWindow",
        "verify_atelier_slab_anti_replay",
        "siphash24_u64",
    ],
    "pmtp/pmtp_admissibility.py": [
        "PmtpAdmissibilityGate",
        "canonical_gauge_fix",
    ],
}

REQUIRED_MARKERS = ("why:", "bound:", "silicon witness:")


def audit_file(repo_root: pathlib.Path, rel_path: str, symbols: List[str]) -> Tuple[int, List[str]]:
    fpath = repo_root / rel_path
    if not fpath.exists():
        return 0, [f"[MISSING_FILE] {rel_path}"]
    tree = ast.parse(fpath.read_text(encoding="utf-8", errors="replace"), filename=rel_path)
    found: Dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.name in symbols:
                found[node.name] = ast.get_docstring(node) or ""

    passed = 0
    errors: List[str] = []
    for sym in symbols:
        if sym not in found:
            errors.append(f"[MISSING_SYMBOL] {rel_path}::{sym}")
            continue
        doc = found[sym]
        if not doc:
            errors.append(f"[NO_DOCSTRING] {rel_path}::{sym}")
            continue
        low = doc.lower()
        missing = [m for m in REQUIRED_MARKERS if m not in low]
        if missing:
            errors.append(f"[INCOMPLETE_SILICON_CONTRACT] {rel_path}::{sym} missing {missing}")
        else:
            passed += 1
    return passed, errors


def main() -> int:
    repo_root = pathlib.Path(__file__).resolve().parent.parent
    total_expected = sum(len(v) for v in CRITICAL_TARGETS.values())
    total_passed = 0
    all_errors: List[str] = []
    for rel_path, syms in CRITICAL_TARGETS.items():
        passed, errs = audit_file(repo_root, rel_path, syms)
        total_passed += passed
        all_errors.extend(errs)

    print(f"[SILICON_DOCSTRING_AUDIT] {total_passed}/{total_expected} critical symbols compliant")
    for e in all_errors:
        print(f"  {e}")
    return 0 if not all_errors else 1


if __name__ == "__main__":
    sys.exit(main())
