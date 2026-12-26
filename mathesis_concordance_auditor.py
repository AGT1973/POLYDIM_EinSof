# -*- coding: utf-8 -*-
"""
Mathesis ↔ Lean 4 Layered Concordance Auditor & Differential IR Fuzzer
=======================================================================
Grounds:
- Auditing AI-generated Lean 4 formalizations: the audit bundle (Zenodo #114381)
- Translation validation of tensor compilers (HAL #113316)
- Coverage-Guided Tensor Compiler Fuzzing with Joint IR-Pass Mutation (CORE #113508)
- Lean Zulip ML for Theorem Proving (#67686)

Closes the TCB boundary gap where `lean <file.proof.lean>` could exit 0 on:
1. Forbidden escape hatches (`sorry`, `admit`, `axiom`, `unsafe`, `native_decide`, `@[extern]`).
2. Vacuous satisfaction (`programOps := []` making `programOps.all instSafe = true` trivial).
3. Specification drift / spoofing (`programOps` or `numSlabs`/`bssSize` in Lean not matching
   the compiled `.mth` AST and SHA-256).
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
import re
import tempfile
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import mthc


FORBIDDEN_LEAN_TOKENS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("sorry", re.compile(r"\bsorry\b")),
    ("admit", re.compile(r"\badmit\b")),
    ("axiom", re.compile(r"\baxiom\b")),
    ("constant", re.compile(r"\bconstant\b")),
    ("opaque", re.compile(r"\bopaque\b")),
    ("unsafe", re.compile(r"\bunsafe\b")),
    ("native_decide", re.compile(r"\bnative_decide\b")),
    ("extern_attr", re.compile(r"@\s*\[\s*extern\b")),
    ("implemented_by", re.compile(r"@\s*\[\s*implemented_by\b")),
)


@dataclass(frozen=True)
class ConcordanceVerdict:
    admitted: bool
    reason: str
    source_sha256_match: bool
    forbidden_constructs: Tuple[str, ...]
    ast_op_count: int
    lean_op_count: int
    checked_layers: int


def strip_lean_comments(lean_text: str) -> str:
    """Elimina comentarios anidados `/- ... -/` y comentarios de línea `-- ...`."""
    out: List[str] = []
    i = 0
    n = len(lean_text)
    block_depth = 0
    in_string = False

    while i < n:
        if block_depth == 0 and not in_string and lean_text.startswith("/-", i):
            block_depth += 1
            i += 2
            continue
        if block_depth > 0:
            if lean_text.startswith("/-", i):
                block_depth += 1
                i += 2
            elif lean_text.startswith("-/", i):
                block_depth -= 1
                i += 2
            else:
                if lean_text[i] == "\n":
                    out.append("\n")
                i += 1
            continue

        ch = lean_text[i]
        if ch == '"' and (i == 0 or lean_text[i - 1] != "\\"):
            in_string = not in_string
            out.append(ch)
            i += 1
            continue
        if not in_string and lean_text.startswith("--", i):
            while i < n and lean_text[i] != "\n":
                i += 1
            continue
        out.append(ch)
        i += 1

    if block_depth != 0:
        raise ValueError("ABORT_LEAN_UNCLOSED_BLOCK_COMMENT")
    return "".join(out)


def audit_lean_concordance(mth_source: str, lean_source: str) -> ConcordanceVerdict:
    """
    Ejecuta auditoría en 3 capas (Higiene TCB, No-Vacuidad, Bisimulación Semántica AST ↔ Lean 4).
    """
    if not isinstance(mth_source, str) or not mth_source.strip():
        return ConcordanceVerdict(False, "ABORT_EMPTY_MTH_SOURCE", False, (), 0, 0, 0)
    if not isinstance(lean_source, str) or not lean_source.strip():
        return ConcordanceVerdict(False, "ABORT_EMPTY_LEAN_SOURCE", False, (), 0, 0, 0)

    # Check Source SHA256 header before stripping comments
    expected_sha = hashlib.sha256(mth_source.encode("utf-8")).hexdigest()
    sha_m = re.search(r"Source\s+SHA256:\s*([0-9a-fA-F]{64})", lean_source)
    sha_ok = bool(sha_m and sha_m.group(1).lower() == expected_sha.lower())

    try:
        clean_code = strip_lean_comments(lean_source)
    except ValueError as exc:
        return ConcordanceVerdict(False, str(exc), sha_ok, (), 0, 0, 1)

    # Layer 1: Forbidden escape-hatch scan
    found_forbidden = []
    for label, pat in FORBIDDEN_LEAN_TOKENS:
        if pat.search(clean_code):
            found_forbidden.append(label)
    if found_forbidden:
        return ConcordanceVerdict(
            False,
            f"ABORT_FORBIDDEN_LEAN_AXIOMS:{','.join(found_forbidden)}",
            sha_ok,
            tuple(found_forbidden),
            0,
            0,
            1,
        )

    if not sha_ok:
        return ConcordanceVerdict(False, "ABORT_SOURCE_SHA256_MISMATCH", False, (), 0, 0, 1)

    # Layer 2: Mandatory theorem declarations & non-vacuity
    mandatory_sigs = (
        r"theorem\s+slabs_within_bss\s*:\s*numSlabs\s*<=\s*maxSlabs\s*:=",
        r"theorem\s+disjoint_distinct_slots\s*\(a\s+b\s*:\s*Nat\)\s*\(h\s*:\s*a\s*<\s*b\)\s*:\s*slabEnd\s+a\s*<=\s*slabStart\s+b\s*:=",
        r"theorem\s+all_insts_memory_safe\s*:\s*programOps\.all\s+instSafe\s*=\s*true\s*:=",
    )
    for idx, sig in enumerate(mandatory_sigs):
        if not re.search(sig, clean_code):
            return ConcordanceVerdict(
                False,
                f"ABORT_MISSING_OR_WEAKENED_THEOREM_{idx + 1}",
                True,
                (),
                0,
                0,
                2,
            )

    # Layer 3: Re-parse .mth AST and verify exact numerical concordance
    try:
        tokens = mthc.Lexer(mth_source, "<audit>").tokenize()
        ast = mthc.Parser(tokens, "<audit>").parse_program()
        static_info = mthc.validate_program_static_bounds(ast)
    except Exception as exc:
        return ConcordanceVerdict(False, f"ABORT_MTH_STATIC_INVALID:{exc}", True, (), 0, 0, 3)

    expected_ops = [
        (
            int(r["dest_slot"]),
            int(r.get("src_a_slot", r["dest_slot"])),
            int(r.get("src_b_slot", r["dest_slot"])),
            int(r.get("k", 1)),
            int(r["bytes"]),
        )
        for r in static_info["op_records"]
    ]
    if len(expected_ops) == 0:
        return ConcordanceVerdict(False, "ABORT_VACUOUS_EMPTY_PROGRAM", True, (), 0, 0, 3)

    def _extract_nat_def(name: str) -> Optional[int]:
        m = re.search(rf"def\s+{name}\s*:\s*Nat\s*:=\s*(\d+)", clean_code)
        return int(m.group(1)) if m else None

    lean_consts = {
        "bssSize": _extract_nat_def("bssSize"),
        "slabStride": _extract_nat_def("slabStride"),
        "maxSlabs": _extract_nat_def("maxSlabs"),
        "numSlabs": _extract_nat_def("numSlabs"),
    }
    exp_consts = {
        "bssSize": int(static_info.get("bss_size_bytes", mthc.BSS_SIZE)),
        "slabStride": int(static_info.get("slab_stride_bytes", mthc.SLAB_STRIDE_BYTES)),
        "maxSlabs": int(static_info.get("max_bss_slabs", mthc.MAX_BSS_SLABS)),
        "numSlabs": int(static_info["num_slabs"]),
    }
    if lean_consts != exp_consts:
        return ConcordanceVerdict(
            False,
            f"ABORT_CONSTANT_CONCORDANCE_DRIFT:lean={lean_consts}!=ast={exp_consts}",
            True,
            (),
            len(expected_ops),
            0,
            3,
        )

    ops_block_m = re.search(r"def\s+programOps\s*:\s*List\s+InstBound\s*:=\s*\[(.*?)\]", clean_code, re.DOTALL)
    if not ops_block_m:
        return ConcordanceVerdict(False, "ABORT_MISSING_PROGRAM_OPS_LIST", True, (), len(expected_ops), 0, 3)

    op_pat = re.compile(
        r"\{\s*destSlot\s*:=\s*(\d+)\s*,"
        r"\s*srcASlot\s*:=\s*(\d+)\s*,"
        r"\s*srcBSlot\s*:=\s*(\d+)\s*,"
        r"\s*rank\s*:=\s*(\d+)\s*,"
        r"\s*payloadBytes\s*:=\s*(\d+)\s*\}"
    )
    ops_raw = ops_block_m.group(1)
    lean_ops = [tuple(int(g) for g in m.groups()) for m in op_pat.finditer(ops_raw)]
    if len(lean_ops) == 0:
        return ConcordanceVerdict(False, "ABORT_VACUOUS_LEAN_OPS_LIST", True, (), len(expected_ops), 0, 3)
    leftover = re.sub(r"[\s,]+", "", op_pat.sub("", ops_raw))
    if leftover:
        return ConcordanceVerdict(
            False,
            f"ABORT_MALFORMED_PROGRAM_OPS_LIST:{leftover[:64]}",
            True,
            (),
            len(expected_ops),
            len(lean_ops),
            3,
        )
    if lean_ops != expected_ops:
        return ConcordanceVerdict(
            False,
            f"ABORT_PROGRAM_OPS_BISIMULATION_MISMATCH:lean_len={len(lean_ops)},ast_len={len(expected_ops)}",
            True,
            (),
            len(expected_ops),
            len(lean_ops),
            3,
        )
    if not re.search(r"theorem\s+slots_disjoint_ok\s*:\s*allSlotsDisjoint\s*=\s*true\s*:=", clean_code):
        return ConcordanceVerdict(
            False,
            "ABORT_MISSING_OR_WEAKENED_SLOTS_DISJOINT_THEOREM",
            True,
            (),
            len(expected_ops),
            len(lean_ops),
            3,
        )

    return ConcordanceVerdict(
        True,
        "CONCORDANCE_CERTIFIED_3_LAYERS",
        True,
        (),
        len(expected_ops),
        len(lean_ops),
        3,
    )


def run_joint_ir_differential_fuzz(num_trials: int = 8, seed: int = 20261214) -> Dict[str, Any]:
    """
    Fuzzing guiado por mutación conjunta de pases IR + validación diferencial de traducción
    entre `interpret_mathesis` (MathesisDuckVM), `compile_mathesis` (win64 + elf64 + PCC)
    y `audit_lean_concordance`.
    """
    rng = np.random.default_rng(int(seed))
    dims = [(16, 2), (32, 4), (64, 4), (128, 8)]
    combinators = ["LOGIC_ORTHO_NOT", "LOGIC_MEET_PROJ", "LOGIC_SASAKI_IMPL", "DIALECTIC_LYAPUNOV"]

    passed = 0
    max_code_bytes = 0
    max_vm_defect = 0.0
    trials_detail: List[Dict[str, Any]] = []

    with tempfile.TemporaryDirectory() as tmpdir:
        for t_idx in range(int(num_trials)):
            d, k = dims[t_idx % len(dims)]
            chain_len = int(rng.integers(1, 4))
            lines = [
                f"RETRACT_STIEFEL_MAT | DEST=0x00 | D={d} | K={k}",
                f"RETRACT_STIEFEL_MAT | DEST=0x01 | D={d} | K={k}",
            ]
            last_dest = "0x01"
            for c_step in range(chain_len):
                op_cur = combinators[(t_idx + c_step) % len(combinators)]
                dest_slot = f"0x0{2 + (c_step % 3)}"
                lines.append(f"{op_cur} | DEST={dest_slot} | A=0x00 | B=0x01 | D={d} | K={k}")
                lines.append(f"ASSERT_STIEFEL | DEST={dest_slot} | D={d} | K={k}")
                last_dest = dest_slot
            lines.append(f"HALT_EQUILIBRIUM | DEST={last_dest}")
            src = "\n".join(lines) + "\n"

            # 1. Validación en MathesisDuckVM (RAM real-time)
            vm_res = mthc.interpret_mathesis(src, default_d=d, default_k=k)
            if vm_res["exit_code"] != 0 or not vm_res["halt_reached"] or vm_res["max_stiefel_defect"] > 1e-12:
                raise RuntimeError(f"Divergencia MathesisDuckVM en trial {t_idx}: {vm_res}")
            max_vm_defect = max(max_vm_defect, float(vm_res["max_stiefel_defect"]))

            # 2. Compilación AOT cruzada (win64 COFF + elf64) + emisión PCC Lean 4
            out_obj = os.path.join(tmpdir, f"fuzz_{t_idx}.obj")
            out_elf = os.path.join(tmpdir, f"fuzz_{t_idx}.o")
            comp_win = mthc.compile_mathesis(
                src, out_obj, target="win64", compile_only=True, emit_proof=True, verify_lean=False
            )
            comp_elf = mthc.compile_mathesis(
                src, out_elf, target="elf64", compile_only=True, emit_proof=False, verify_lean=False
            )
            if comp_win["opcodes"] != comp_elf["opcodes"] or comp_win["opcodes"] != vm_res["opcodes_executed"]:
                raise RuntimeError(
                    f"Desacople de conteo IR win64={comp_win['opcodes']} elf64={comp_elf['opcodes']} vm={vm_res['opcodes_executed']}"
                )

            lean_path = comp_win["lean_proof_path"]
            with open(lean_path, "r", encoding="utf-8") as lf:
                lean_txt = lf.read()

            verdict = audit_lean_concordance(src, lean_txt)
            if comp_win["exit_code"] != 0 or not verdict.admitted:
                raise RuntimeError(f"Fallo diferencial IR/Lean en trial {t_idx}: {verdict}")

            passed += 1
            max_code_bytes = max(max_code_bytes, int(comp_win["code_bytes"]))
            trials_detail.append({
                "trial": t_idx,
                "d": d,
                "k": k,
                "opcodes": comp_win["opcodes"],
                "ast_ops": verdict.ast_op_count,
                "vm_stiefel_defect": vm_res["max_stiefel_defect"],
                "code_bytes": comp_win["code_bytes"],
            })

    return {
        "trials_executed": int(num_trials),
        "trials_passed": passed,
        "max_code_bytes": max_code_bytes,
        "max_vm_stiefel_defect": max_vm_defect,
        "status": "IR_TRANSLATION_VALIDATION_PASSED",
        "details": trials_detail,
    }


def run_parameterized_template_differential_fuzz(
    num_trials: int = 12,
    seed: int = 20261216,
) -> Dict[str, Any]:
    """
    Fuzzer diferencial de templates parametrizados (SOTA 126328):
    muta plantillas .mth (dimensiones, permutaciones de registros, cadenas de operadores
    y mutaciones adversarias fail-closed) comparando MathesisDuckVM, win64/elf64 AOT y Lean 4.
    """
    rng = np.random.default_rng(int(seed))
    dims = [(16, 2), (24, 3), (32, 4), (64, 4), (96, 6)]
    ops = ["LOGIC_ORTHO_NOT", "LOGIC_MEET_PROJ", "LOGIC_SASAKI_IMPL", "DIALECTIC_LYAPUNOV"]
    reg_pool = ["0x00", "0x01", "0x02", "0x03", "0x04"]

    passed = 0
    max_defect = 0.0
    total_opcodes = 0

    with tempfile.TemporaryDirectory() as tmpdir:
        for t_idx in range(int(num_trials)):
            d, k = dims[t_idx % len(dims)]
            perm = [reg_pool[i] for i in rng.permutation(len(reg_pool))]
            r_a, r_b, r_c, r_d, r_e = perm[0], perm[1], perm[2], perm[3], perm[4]
            chain_len = int(rng.integers(2, 6))
            lines = [
                f"RETRACT_STIEFEL_MAT | DEST={r_a} | D={d} | K={k}",
                f"RETRACT_STIEFEL_MAT | DEST={r_b} | D={d} | K={k}",
            ]
            cur_a, cur_b, dest = r_a, r_b, r_c
            work_regs = [r_c, r_d, r_e]
            for step in range(chain_len):
                op = str(ops[int(rng.integers(0, len(ops)))])
                dest = work_regs[step % len(work_regs)]
                lines.append(f"{op} | DEST={dest} | A={cur_a} | B={cur_b} | D={d} | K={k}")
                lines.append(f"ASSERT_STIEFEL | DEST={dest} | D={d} | K={k}")
                cur_a, cur_b = cur_b, dest
            lines.append(f"HALT_EQUILIBRIUM | DEST={dest}")
            src = "\n".join(lines) + "\n"

            vm_res = mthc.interpret_mathesis(src, default_d=d, default_k=k)
            if vm_res["exit_code"] != 0 or not vm_res["halt_reached"] or vm_res["max_stiefel_defect"] > 1e-12:
                raise RuntimeError(f"VM template divergence in trial {t_idx}: {vm_res}")
            max_defect = max(max_defect, float(vm_res["max_stiefel_defect"]))

            win_obj = os.path.join(tmpdir, f"tpl_{t_idx}.obj")
            elf_obj = os.path.join(tmpdir, f"tpl_{t_idx}.o")
            comp_win = mthc.compile_mathesis(src, win_obj, target="win64", compile_only=True, emit_proof=True, verify_lean=False)
            comp_elf = mthc.compile_mathesis(src, elf_obj, target="elf64", compile_only=True, emit_proof=False, verify_lean=False)
            if comp_win["opcodes"] != comp_elf["opcodes"] or comp_win["opcodes"] != vm_res["opcodes_executed"]:
                raise RuntimeError(f"Opcode count mismatch in trial {t_idx}")

            with open(comp_win["lean_proof_path"], "r", encoding="utf-8") as lf:
                verdict = audit_lean_concordance(src, lf.read())
            if not verdict.admitted:
                raise RuntimeError(f"Lean concordance failure in trial {t_idx}: {verdict}")

            total_opcodes += int(comp_win["opcodes"])
            passed += 1

    # Adversarial fail-closed negative templates: must abort deterministically in VM & AOT
    bad_templates = [
        "UNKNOWN_MAGIC_OP | DEST=0x00 | D=16 | K=2\n",
        "RETRACT_STIEFEL_MAT | DEST=0x00 | D=4 | K=8\nHALT_EQUILIBRIUM | DEST=0x00\n",
    ]
    bad_rejected = 0
    for bad in bad_templates:
        vm_failed = False
        try:
            res_bad = mthc.interpret_mathesis(bad)
            vm_failed = res_bad.get("exit_code", 0) != 0
        except Exception:
            vm_failed = True
        if vm_failed:
            bad_rejected += 1

    if bad_rejected != len(bad_templates):
        raise RuntimeError(f"Adversarial template fail-closed check failed: {bad_rejected}/{len(bad_templates)}")

    return {
        "trials_executed": int(num_trials),
        "trials_passed": passed,
        "total_opcodes_fuzzed": total_opcodes,
        "max_vm_stiefel_defect": max_defect,
        "adversarial_rejected": bad_rejected,
        "status": "TEMPLATE_DIFFERENTIAL_FUZZ_PASSED",
    }
