#!/usr/bin/env python3
"""
Cross-language ABI 64B probe comparing Python ctypes/struct (`AtelierSlabHeader`)
against compiled native binaries (`tools/header_abi_probe.rs` via `rustc`, and
`tools/header_abi_probe.c` via `cc`/`gcc`/`clang` when available).
"""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pmtp.pmtp_types import ATELIER_HEADER_64B_FORMAT, HEADER_COMPACT_SIZE


class AtelierSlabHeaderCtypes(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("magic", ctypes.c_uint32),
        ("version", ctypes.c_uint32),
        ("D", ctypes.c_uint32),
        ("k", ctypes.c_uint32),
        ("isometry_error", ctypes.c_double),
        ("latency_us", ctypes.c_double),
        ("timestamp_ns", ctypes.c_uint64),
        ("heartbeat_ns", ctypes.c_uint64),
        ("sequence", ctypes.c_uint64),
        ("mac64", ctypes.c_uint64),
    ]


def python_abi_layout() -> dict:
    assert struct.calcsize(ATELIER_HEADER_64B_FORMAT) == 64 == HEADER_COMPACT_SIZE
    assert ctypes.sizeof(AtelierSlabHeaderCtypes) == 64
    offsets = {
        name: getattr(AtelierSlabHeaderCtypes, name).offset
        for name, _ in AtelierSlabHeaderCtypes._fields_
    }
    return {
        "lang": "python_ctypes",
        "sizeof": ctypes.sizeof(AtelierSlabHeaderCtypes),
        "alignof": 64,
        "offsets": offsets,
    }


def run_native_probes() -> list[dict]:
    results: list[dict] = []
    with tempfile.TemporaryDirectory() as td:
        rustc = shutil.which("rustc")
        if rustc:
            exe_name = "probe_rs.exe" if os.name == "nt" else "probe_rs"
            out_rs = Path(td) / exe_name
            comp = subprocess.run(
                [rustc, str(ROOT / "tools" / "header_abi_probe.rs"), "-O", "-o", str(out_rs)],
                capture_output=True,
                text=True,
                timeout=60,
            )
            if comp.returncode != 0:
                raise RuntimeError(f"rustc ABI probe failed: {comp.stderr.strip()}")
            run = subprocess.run([str(out_rs)], capture_output=True, text=True, timeout=15)
            if run.returncode != 0:
                raise RuntimeError(f"probe_rs execution failed: {run.stderr.strip()}")
            results.append(json.loads(run.stdout.strip()))

        for cc_name in ("gcc", "clang", "cc"):
            cc = shutil.which(cc_name)
            if cc:
                exe_name = f"probe_{cc_name}.exe" if os.name == "nt" else f"probe_{cc_name}"
                out_c = Path(td) / exe_name
                comp = subprocess.run(
                    [cc, "-std=c11", str(ROOT / "tools" / "header_abi_probe.c"), "-o", str(out_c)],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                if comp.returncode == 0:
                    run = subprocess.run([str(out_c)], capture_output=True, text=True, timeout=15)
                    if run.returncode == 0:
                        results.append(json.loads(run.stdout.strip()))
                        break
    return results


def verify_cross_language_abi(require_native: bool = False) -> dict:
    py_layout = python_abi_layout()
    native = run_native_probes()
    if require_native and not native:
        raise RuntimeError("No native compiler (rustc/gcc/clang) found for ABI verification")
    for probe in native:
        if probe["sizeof"] != py_layout["sizeof"] or probe["alignof"] != 64:
            raise AssertionError(f"ABI size/align mismatch ({probe['lang']}): {probe} vs {py_layout}")
        if probe["offsets"] != py_layout["offsets"]:
            raise AssertionError(f"ABI offset mismatch ({probe['lang']}): {probe['offsets']} vs {py_layout['offsets']}")
    return {
        "status": "PASS",
        "python": py_layout,
        "native_probes": native,
        "verified_compilers": [p["lang"] for p in native],
    }


if __name__ == "__main__":
    require_nat = "--require-native" in sys.argv
    report = verify_cross_language_abi(require_native=require_nat)
    print(json.dumps(report, indent=2))
