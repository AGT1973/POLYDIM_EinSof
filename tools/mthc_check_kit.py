#!/usr/bin/env python3
"""
MTHC Hardening & Verification Check Kit (Teorema 35 / Deep Council Phase 1)
Checks static bounds, dynamic 2-pass PE32+/ELF64 relocation, multi-slab (>8)
and high-D (>=32768) support, fail-closed empty programs, K>1 Grassmann logic
ideogram + Control X Popperian falsation, and Lean 4 PCC artifact generation.
"""

import argparse
import json
import os
import struct
import subprocess
import sys
import tempfile
import time
from typing import Any, Callable, Dict, List, Tuple

SUITE_DIR = r"E:\SUITE"
if SUITE_DIR not in sys.path:
    sys.path.insert(0, SUITE_DIR)

import mthc  # noqa: E402


def _inspect_pe_sections(pe_bytes: bytes) -> Dict[str, Any]:
    if len(pe_bytes) < 0x100 or pe_bytes[:2] != b"MZ":
        raise ValueError("Invalid PE header (missing MZ)")
    e_lfanew = struct.unpack_from("<I", pe_bytes, 0x3C)[0]
    if pe_bytes[e_lfanew:e_lfanew + 4] != b"PE\x00\x00":
        raise ValueError("Invalid PE signature")
    coff_off = e_lfanew + 4
    num_sec, _, _, _, opt_size, _ = struct.unpack_from("<HHIIIHH", pe_bytes, coff_off)[:6]
    # Note: IMAGE_FILE_HEADER is 20 bytes: Machine(2), NumberOfSections(2), TimeDateStamp(4),
    # PointerToSymbolTable(4), NumberOfSymbols(4), SizeOfOptionalHeader(2), Characteristics(2)
    num_sec = struct.unpack_from("<H", pe_bytes, coff_off + 2)[0]
    opt_size = struct.unpack_from("<H", pe_bytes, coff_off + 16)[0]
    opt_off = coff_off + 20
    size_of_image = struct.unpack_from("<I", pe_bytes, opt_off + 56)[0]
    sec_off = opt_off + opt_size
    sections = []
    for i in range(num_sec):
        off = sec_off + i * 40
        name = pe_bytes[off:off + 8].split(b"\x00", 1)[0].decode("ascii", errors="replace")
        vsize, vaddr, rsize, rptr = struct.unpack_from("<IIII", pe_bytes, off + 8)
        sections.append({
            "name": name,
            "vsize": vsize,
            "vaddr": vaddr,
            "rsize": rsize,
            "rptr": rptr,
        })
    for a, b in zip(sections, sections[1:]):
        a_end = a["vaddr"] + max(a["vsize"], a["rsize"], 1)
        if a_end > b["vaddr"]:
            raise AssertionError(
                f"PE section overlap: {a['name']} ends at 0x{a_end:X} > {b['name']} at 0x{b['vaddr']:X}"
            )
    return {"size_of_image": size_of_image, "sections": sections}


def _inspect_elf64_segments(elf_bytes: bytes) -> Dict[str, Any]:
    if len(elf_bytes) < 120 or elf_bytes[:4] != b"\x7fELF":
        raise ValueError("Invalid ELF64 magic")
    ei_class, ei_data = elf_bytes[4], elf_bytes[5]
    if ei_class != 2 or ei_data != 1:
        raise ValueError(f"Expected ELF64 LSB, got class={ei_class}, data={ei_data}")
    e_phoff = struct.unpack_from("<Q", elf_bytes, 32)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", elf_bytes, 54)
    phdrs = []
    for i in range(e_phnum):
        off = e_phoff + i * e_phentsize
        p_type, p_flags, p_offset, p_vaddr, p_paddr, p_filesz, p_memsz, p_align = struct.unpack_from(
            "<IIQQQQQQ", elf_bytes, off
        )
        phdrs.append({
            "type": p_type,
            "flags": p_flags,
            "offset": p_offset,
            "vaddr": p_vaddr,
            "filesz": p_filesz,
            "memsz": p_memsz,
            "align": p_align,
        })
    loads = sorted([p for p in phdrs if p["type"] == 1], key=lambda p: p["vaddr"])
    for a, b in zip(loads, loads[1:]):
        a_end = a["vaddr"] + a["memsz"]
        if a_end > b["vaddr"]:
            raise AssertionError(
                f"ELF PT_LOAD overlap: 0x{a['vaddr']:X}+0x{a['memsz']:X}=0x{a_end:X} > 0x{b['vaddr']:X}"
            )
    return {"phdrs": loads}


def _compile_and_run_win64(source: str, tmpdir: str, name: str, **kwargs) -> Tuple[Dict[str, Any], subprocess.CompletedProcess]:
    out_exe = os.path.join(tmpdir, f"{name}.exe")
    meta = mthc.compile_mathesis(source, out_exe, target="win64", **kwargs)
    with open(out_exe, "rb") as f:
        pe_info = _inspect_pe_sections(f.read())
    meta["pe_layout"] = pe_info
    proc = subprocess.run([out_exe], capture_output=True, text=True, timeout=60)
    return meta, proc


def check_h1_multi_slab(tmpdir: str) -> Dict[str, Any]:
    lines = ["SECTION_VECTOR {\n  RETRACT_STIEFEL_MAT DEST=0x0 D=256 K=2 INIT=1"]
    for s in range(1, 12):
        lines.append(f"  RETRACT_STIEFEL_MAT DEST=0x{s:X} D=256 K=2 INIT=1")
    lines.append("  HALT_EQUILIBRIUM\n}")
    src = "\n".join(lines)
    meta, proc = _compile_and_run_win64(src, tmpdir, "h1_12_slabs")
    assert proc.returncode == 0, f"Expected exit 0, got {proc.returncode}: {proc.stdout}\n{proc.stderr}"
    return {"opcodes": meta["opcodes"], "binary_bytes": meta["binary_bytes"], "exit_code": proc.returncode}


def check_h2_high_dim(tmpdir: str) -> Dict[str, Any]:
    src = (
        "SECTION_VECTOR {\n"
        "  RETRACT_STIEFEL_MAT DEST=0x0 D=32768 K=1 INIT=1\n"
        "  ASSERT_STIEFEL DEST=0x0 D=32768 K=1\n"
        "  HALT_EQUILIBRIUM\n"
        "}"
    )
    meta, proc = _compile_and_run_win64(src, tmpdir, "h2_dim32768")
    assert proc.returncode == 0, f"Expected exit 0, got {proc.returncode}: {proc.stdout}\n{proc.stderr}"
    return {"opcodes": meta["opcodes"], "binary_bytes": meta["binary_bytes"], "exit_code": proc.returncode}


def check_h5_static_guards(tmpdir: str) -> Dict[str, Any]:
    cases = [
        ("D=0", "SECTION_VECTOR {\n  ROT_LIE_SO DEST=0x0 D=0\n}"),
        ("K=0", "SECTION_VECTOR {\n  RETRACT_STIEFEL_MAT DEST=0x0 D=64 K=0 INIT=1\n}"),
        ("K>D", "SECTION_VECTOR {\n  RETRACT_STIEFEL_MAT DEST=0x0 D=4 K=8 INIT=1\n}"),
        ("BSS_OVERFLOW_DOS", "SECTION_VECTOR {\n  RETRACT_STIEFEL_MAT DEST=0x0 D=10000000 K=1 INIT=1\n}"),
    ]
    rejected = []
    for label, src in cases:
        out_exe = os.path.join(tmpdir, f"h5_{label.replace('>', '_gt_')}.exe")
        try:
            mthc.compile_mathesis(src, out_exe, target="win64")
        except ValueError as exc:
            rejected.append(f"{label}: {type(exc).__name__}")
            continue
        raise AssertionError(f"Control X guard {label} was NOT rejected at compile time!")
    return {"rejected": rejected}


def check_h6_large_text_reloc(tmpdir: str) -> Dict[str, Any]:
    lines = ["SECTION_VECTOR {", "  RETRACT_STIEFEL_MAT DEST=0x0 D=128 K=2 INIT=1"]
    for i in range(44):
        slab = i % 4
        lines.append(f"  RETRACT_STIEFEL_MAT DEST=0x{slab:X} D=128 K=2 INIT=1")
    lines.append("  HALT_EQUILIBRIUM")
    lines.append("}")
    src = "\n".join(lines)
    meta, proc = _compile_and_run_win64(src, tmpdir, "h6_46_ops")
    assert meta["code_bytes"] > 8192, f"Expected .text > 8KB, got {meta['code_bytes']}"
    assert proc.returncode == 0, f"Expected exit 0, got {proc.returncode}"
    return {
        "opcodes": meta["opcodes"],
        "code_bytes": meta["code_bytes"],
        "sections": [(s["name"], hex(s["vaddr"]), s["vsize"]) for s in meta["pe_layout"]["sections"]],
        "exit_code": proc.returncode,
    }


def check_h11_empty_program_rejected(tmpdir: str) -> Dict[str, Any]:
    rejected = []
    for label, src in [("empty", ""), ("comments_only", "# nothing executable\n\n")]:
        out_exe = os.path.join(tmpdir, f"h11_{label}.exe")
        try:
            mthc.compile_mathesis(src, out_exe, target="win64")
        except ValueError as exc:
            rejected.append(f"{label}: {exc}")
            continue
        raise AssertionError(f"Empty program ({label}) compiled silently instead of failing closed!")
    return {"rejected": rejected}


def check_h12_k4_grassmann_logic(tmpdir: str) -> Dict[str, Any]:
    src_pos = (
        "SECTION_VECTOR {\n"
        "  RETRACT_STIEFEL_MAT DEST=0x0 D=64 K=4 INIT=1\n"
        "  ROT_SYMPLECTIC_UK DEST=0x1 A=0x0 D=64 K=4 THETA=0.7\n"
        "  ¬ DEST=0x2 A=0x0 B=0x1 D=64 K=4 RETRACT=1\n"
        "  ⊥ A=0x0 B=0x2 D=64 K=4 MODE=ORTHO TAU=1e-6\n"
        "  ∧ DEST=0x3 A=0x0 B=0x1 D=64 K=4 RETRACT=1\n"
        "  ∨ DEST=0x5 A=0x0 B=0x2 D=64 K=4\n"
        "  → DEST=0x4 A=0x0 B=0x1 D=64 K=4 INIT=1 RETRACT=1\n"
        "  ⊢ DEST=0x2 D=64 K=4\n"
        "  ⊢ DEST=0x3 D=64 K=4\n"
        "  ⊢ DEST=0x5 D=64 K=4\n"
        "  ⊢ DEST=0x4 D=64 K=4\n"
        "}"
    )
    meta_pos, proc_pos = _compile_and_run_win64(src_pos, tmpdir, "h12_k4_pos")
    assert proc_pos.returncode == 0, f"Positive K=4 Grassmann logic failed: {proc_pos.stdout}\n{proc_pos.stderr}"

    # Control X 1: A=0x0 vs B=0x0 under MODE=ORTHO with K=4 MUST fail (||U_A^T U_A||_F^2 / K == 1 > tau)
    src_neg = (
        "SECTION_VECTOR {\n"
        "  RETRACT_STIEFEL_MAT DEST=0x0 D=64 K=4 INIT=1\n"
        "  ⊥ A=0x0 B=0x0 D=64 K=4 MODE=ORTHO TAU=1e-6\n"
        "}"
    )
    _, proc_neg = _compile_and_run_win64(src_neg, tmpdir, "h12_k4_ctrlx")
    assert proc_neg.returncode == 1, (
        f"CONTROL X FALSE POSITIVE: identical K=4 slabs passed ORTHO falsum gate with rc={proc_neg.returncode}"
    )

    # Control X 2: ¬ on collinear identical K=4 slabs MUST collapse to falsum (Exit Code 1)
    src_collinear = (
        "SECTION_VECTOR {\n"
        "  RETRACT_STIEFEL_MAT DEST=0x0 D=64 K=4 INIT=1\n"
        "  RETRACT_STIEFEL_MAT DEST=0x1 D=64 K=4 INIT=1\n"
        "  ¬ DEST=0x2 A=0x0 B=0x1 D=64 K=4 RETRACT=1\n"
        "}"
    )
    _, proc_col = _compile_and_run_win64(src_collinear, tmpdir, "h12_k4_collinear")
    assert proc_col.returncode == 1, (
        f"CONTROL X FALSE POSITIVE: collinear ¬(0x0,0x1) did not collapse to Exit Code 1 (got rc={proc_col.returncode})"
    )
    return {
        "pos_rc": proc_pos.returncode,
        "ctrl_x_ortho_rc": proc_neg.returncode,
        "ctrl_x_collinear_rc": proc_col.returncode,
        "opcodes": meta_pos["opcodes"],
    }


def check_h7_elf64_large_structure(tmpdir: str) -> Dict[str, Any]:
    lines = ["SECTION_VECTOR {"]
    for i in range(42):
        lines.append(f"  RETRACT_STIEFEL_MAT DEST=0x{i % 10:X} D=256 K=2 INIT=1")
    lines.append("  HALT_EQUILIBRIUM\n}")
    src = "\n".join(lines)
    out_elf = os.path.join(tmpdir, "h7_large.elf")
    meta = mthc.compile_mathesis(src, out_elf, target="elf64")
    with open(out_elf, "rb") as f:
        elf_info = _inspect_elf64_segments(f.read())
    return {
        "opcodes": meta["opcodes"],
        "code_bytes": meta["code_bytes"],
        "binary_bytes": meta["binary_bytes"],
        "phdrs": [(hex(p["vaddr"]), hex(p["memsz"])) for p in elf_info["phdrs"]],
        "runtime_verified": False,
        "verification_scope": "structural_abi_only",
    }


def check_h9_pcc_lean_artifact(tmpdir: str) -> Dict[str, Any]:
    import shutil
    lean_exe = shutil.which("lean")
    # Usa 10 slabs y D=32768 para ejercitar cotas dinámicas dentro de Lean 4
    lines = ["SECTION_VECTOR {\n  RETRACT_STIEFEL_MAT DEST=0x0 D=32768 K=1 INIT=1"]
    for s in range(1, 10):
        lines.append(f"  RETRACT_STIEFEL_MAT DEST=0x{s:X} D=128 K=4 INIT=1")
    lines.append("  HALT_EQUILIBRIUM\n}")
    src = "\n".join(lines)
    out_exe = os.path.join(tmpdir, "h9_pcc.exe")
    meta = mthc.compile_mathesis(src, out_exe, target="win64", emit_proof=True, verify_lean=bool(lean_exe))
    lean_path = os.path.splitext(out_exe)[0] + ".proof.lean"
    cert_path = out_exe + ".cert.json"
    assert os.path.exists(lean_path), "Missing .proof.lean"
    assert os.path.exists(cert_path), "Missing .cert.json"
    with open(lean_path, "r", encoding="utf-8") as f:
        lean_text = f.read()
    assert "sorry" not in lean_text, "Found forbidden `sorry` in emitted Lean 4 proof"
    with open(cert_path, "r", encoding="utf-8") as f:
        cert = json.load(f)
    if lean_exe:
        assert cert["pcc"]["lean_verified"] is True, "Lean 4 verification failed"
    return {
        "lean_bytes": len(lean_text),
        "lean_verified": cert["pcc"]["lean_verified"],
        "num_slabs": cert["static_bounds"]["num_slabs"],
        "slab_stride_bytes": cert["static_bounds"]["slab_stride_bytes"],
        "bss_size_bytes": cert["static_bounds"]["bss_size_bytes"],
    }


CHECKS: List[Tuple[str, Callable[[str], Dict[str, Any]]]] = [
    ("H1_multi_slab_12", check_h1_multi_slab),
    ("H2_high_dim_32768", check_h2_high_dim),
    ("H5_static_bounds_ctrl_x", check_h5_static_guards),
    ("H6_large_text_relocation_46ops", check_h6_large_text_reloc),
    ("H11_empty_program_rejected", check_h11_empty_program_rejected),
    ("H12_k4_grassmann_logic_and_ctrl_x", check_h12_k4_grassmann_logic),
    ("H7_elf64_large_structural", check_h7_elf64_large_structure),
    ("H9_pcc_lean4_artifact", check_h9_pcc_lean_artifact),
]


def run_kit() -> Dict[str, Any]:
    results = []
    passed = 0
    t_start = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="mthc_check_kit_") as tmpdir:
        for name, fn in CHECKS:
            t0 = time.perf_counter()
            try:
                detail = fn(tmpdir)
                results.append({
                    "check": name,
                    "status": "PASS",
                    "ms": round((time.perf_counter() - t0) * 1000.0, 2),
                    "detail": detail,
                })
                passed += 1
            except Exception as exc:
                results.append({
                    "check": name,
                    "status": "FAIL",
                    "ms": round((time.perf_counter() - t0) * 1000.0, 2),
                    "error": f"{type(exc).__name__}: {exc}",
                })
    return {
        "compiler": getattr(mthc, "__file__", "mthc.py"),
        "passed": passed,
        "total": len(CHECKS),
        "all_passed": passed == len(CHECKS),
        "total_ms": round((time.perf_counter() - t_start) * 1000.0, 2),
        "results": results,
    }


def main():
    ap = argparse.ArgumentParser(description="MTHC Hardening Check Kit")
    ap.add_argument("--json", action="store_true", help="Emit JSON report")
    args = ap.parse_args()
    report = run_kit()
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"=== MTHC CHECK KIT ({report['passed']}/{report['total']} PASS in {report['total_ms']} ms) ===")
        for item in report["results"]:
            tag = "[PASS]" if item["status"] == "PASS" else "[FAIL]"
            info = item.get("detail") if item["status"] == "PASS" else item.get("error")
            print(f"  {tag} {item['check']} ({item['ms']} ms) -> {info}")
    sys.exit(0 if report["all_passed"] else 1)


if __name__ == "__main__":
    main()
