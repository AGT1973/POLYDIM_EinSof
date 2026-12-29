#!/usr/bin/env python3
"""
test_atelier_silicon_kernels.py — Verificacion Endurecida en Silicio de ATELIER (7_atelier)
Regla 19: Comprobacion real C++20 y Rust (Exit Code 0 en rango completo, Exit Code 1 fail-closed
en rango deficiente, anti-OOM PMTP_MAX_SLAB_ELEMS, PMTP_SHM_KEY > 512B, ABI 64B y CSP estricta HTML).
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

SUITE_ROOT = Path(__file__).resolve().parent.parent
KERNEL_DIR = SUITE_ROOT / "tools" / "atelier_kernel"
REQUIRE_SILICON = os.environ.get("ATELIER_REQUIRE_SILICON", "0") == "1"


def _skip_or_fail(msg: str) -> None:
    if REQUIRE_SILICON:
        pytest.fail(msg)
    pytest.skip(msg)


def _build_fresh_kernel(name_base: str, source_file: str, lang: str = "cpp") -> Path:
    """
    Compila siempre desde el fuente actual en un directorio temporal aislado con flags de hardening.
    Evita confiar ciegamente en un binario precompilado obsoleto y convierte fallos de compilacion
    en `pytest.fail` cuando `ATELIER_REQUIRE_SILICON=1`.
    """
    src_path = KERNEL_DIR / source_file
    if not src_path.exists():
        _skip_or_fail(f"Codigo fuente {source_file} no encontrado.")

    ext = ".exe" if sys.platform == "win32" else ""
    build_dir = Path(tempfile.gettempdir()) / "polydim_atelier_silicon_kernels_hardened"
    build_dir.mkdir(parents=True, exist_ok=True)
    exe_path = build_dir / f"{name_base}{ext}"

    src_hash = hashlib.sha256(src_path.read_bytes()).hexdigest()
    hdr_path = KERNEL_DIR / "atelier_abi.hpp"
    if lang == "cpp" and hdr_path.exists():
        src_hash += ":" + hashlib.sha256(hdr_path.read_bytes()).hexdigest()
    stamp_path = build_dir / f"{name_base}.sha256"

    if exe_path.exists() and stamp_path.exists() and stamp_path.read_text(encoding="utf-8").strip() == src_hash:
        if os.access(exe_path, os.X_OK):
            return exe_path

    if lang == "cpp":
        compiler = shutil.which("g++") or shutil.which("clang++")
        if compiler:
            cmd = [
                compiler,
                "-std=c++20",
                "-O2",
                "-Wall",
                "-Wextra",
                "-fstack-protector-strong",
                str(src_path),
                "-o",
                str(exe_path),
            ]
            if sys.platform.startswith("linux"):
                cmd.extend(["-D_FORTIFY_SOURCE=2", "-lrt"])
            elif sys.platform == "win32":
                cmd.append("-lbcrypt")
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            if res.returncode != 0:
                _skip_or_fail(f"Compilacion C++ endurecida fallo: {res.stderr}")
        elif sys.platform == "win32":
            repo_exe = KERNEL_DIR / f"{name_base}.exe"
            if repo_exe.exists() and os.access(repo_exe, os.X_OK):
                # Verifica que build.bat fue ejecutado recientemente respecto al fuente
                if repo_exe.stat().st_mtime >= max(src_path.stat().st_mtime, hdr_path.stat().st_mtime):
                    return repo_exe
                _skip_or_fail("atelier_stiefel_cpp.exe precompilado obsoleto y sin g++/clang++ para recompilar.")
            _skip_or_fail("Compilador C++ (g++/clang++) no disponible en este entorno.")
        else:
            _skip_or_fail("Compilador C++ (g++/clang++) no disponible en este entorno.")

    elif lang == "rust":
        rustc = shutil.which("rustc")
        if not rustc:
            _skip_or_fail("rustc no disponible en este entorno.")
        cmd = [
            rustc,
            "-O",
            "-C",
            "overflow-checks=yes",
            "-D",
            "warnings",
            str(src_path),
            "-o",
            str(exe_path),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if res.returncode != 0:
            _skip_or_fail(f"Compilacion Rust endurecida fallo: {res.stderr}")

    if exe_path.exists():
        try:
            os.chmod(exe_path, 0o755)
        except OSError:
            pass
        if os.access(exe_path, os.X_OK):
            stamp_path.write_text(src_hash, encoding="utf-8")
            return exe_path

    _skip_or_fail(f"Binario {exe_path.name} no ejecutable.")
    raise AssertionError("unreachable")


def test_atelier_cpp_kernel() -> None:
    exe_path = _build_fresh_kernel("atelier_stiefel_cpp", "atelier_stiefel.cpp", lang="cpp")
    result = subprocess.run([str(exe_path), "1024", "16"], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, f"Kernel C++ fallo RC={result.returncode}: {result.stderr}"
    assert any(t in result.stdout for t in ("TIER_SUB_EPSILON_17", "TIER_MACHINE_EPS_16", "TIER_STIEFEL_FLOOR_15"))
    assert "Checks=4/4" in result.stdout


def test_atelier_rust_kernel() -> None:
    exe_path = _build_fresh_kernel("atelier_stiefel_rs", "atelier_stiefel.rs", lang="rust")
    result = subprocess.run([str(exe_path), "1024", "16"], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, f"Kernel Rust fallo RC={result.returncode}: {result.stderr}"
    assert any(t in result.stdout for t in ("TIER_SUB_EPSILON_17", "TIER_MACHINE_EPS_16", "TIER_STIEFEL_FLOOR_15"))
    assert "Checks=4/4" in result.stdout


def test_atelier_rank_deficient_rejected_both_kernels() -> None:
    for name, src, lang in [
        ("atelier_stiefel_cpp", "atelier_stiefel.cpp", "cpp"),
        ("atelier_stiefel_rs", "atelier_stiefel.rs", "rust"),
    ]:
        exe = _build_fresh_kernel(name, src, lang=lang)
        for flag in ("--stress-collinear", "--stress-rank-deficient"):
            r = subprocess.run([str(exe), "64", "4", flag], capture_output=True, text=True, timeout=30)
            assert r.returncode == 1, f"{name} ({flag}) debia fallar cerrado con RC=1, obtuvo {r.returncode}: {r.stdout}"


def test_atelier_max_slab_elems_and_key_len_bounds() -> None:
    for name, src, lang in [
        ("atelier_stiefel_cpp", "atelier_stiefel.cpp", "cpp"),
        ("atelier_stiefel_rs", "atelier_stiefel.rs", "rust"),
    ]:
        exe = _build_fresh_kernel(name, src, lang=lang)
        # d=1048576, k=4096 -> 4.29e9 elems (32 GiB) > PMTP_MAX_SLAB_ELEMS (2^26 = 512 MiB)
        r_oom = subprocess.run([str(exe), "1048576", "4096"], capture_output=True, text=True, timeout=15)
        assert r_oom.returncode == 1, f"{name} acepto dimensiones OOM: RC={r_oom.returncode}"
        # PMTP_SHM_KEY > 512 bytes debe fallar cerrado (sin truncamiento silencioso)
        env = os.environ.copy()
        env["PMTP_SHM_KEY"] = "K" * 600
        r_key = subprocess.run([str(exe), "64", "4"], capture_output=True, text=True, env=env, timeout=15)
        assert r_key.returncode == 1, f"{name} acepto PMTP_SHM_KEY de 600 B: RC={r_key.returncode}"


def test_atelier_abi_64b_dump_cross_language() -> None:
    with tempfile.TemporaryDirectory() as td:
        for name, src, lang in [
            ("atelier_stiefel_cpp", "atelier_stiefel.cpp", "cpp"),
            ("atelier_stiefel_rs", "atelier_stiefel.rs", "rust"),
        ]:
            exe = _build_fresh_kernel(name, src, lang=lang)
            dump = Path(td) / f"{name}.slab"
            r = subprocess.run([str(exe), "64", "4", "--dump-slab-file", str(dump)], capture_output=True, text=True, timeout=30)
            assert r.returncode == 0, f"{name} dump fallo: {r.stderr}"
            raw = dump.read_bytes()
            expected_len = 64 + 64 * 4 * 8
            assert len(raw) == expected_len, f"{name} tamano slab invalido: {len(raw)} != {expected_len}"
            magic, version, d_val, k_val = struct.unpack_from("<IIII", raw, 0)
            assert magic == 0x504D5450 and version == 1 and d_val == 64 and k_val == 4
            if os.name == "posix" and name == "atelier_stiefel_cpp":
                mode = dump.stat().st_mode & 0o777
                assert mode == 0o600, f"Permisos POSIX inseguros en dump: {oct(mode)}"


def test_atelier_html_strict_csp_and_no_inline_handlers() -> None:
    for rel in ("ui/atelier_co_working_studio.html", "introduction/atelier_co_working_studio.html", "ui/suite_cockpit.html"):
        p = SUITE_ROOT / rel
        if not p.exists():
            continue
        html = p.read_text(encoding="utf-8")
        assert len(re.findall(r"\son[a-z]+\s*=", html, re.IGNORECASE)) == 0, f"Inline on* handler presente en {rel}"
        assert ".innerHTML" not in html or ".innerHTML =" not in html
        assert "document.write(" not in html
        csp_match = re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]*)"', html)
        assert csp_match, f"CSP faltante en {rel}"
        csp = csp_match.group(1)
        m_sc = re.search(r"script-src\s+([^;]+)", csp)
        assert m_sc, f"script-src faltante en {rel}"
        assert "'unsafe-inline'" not in m_sc.group(1), f"unsafe-inline en script-src en {rel}"
        script_body = re.search(r"<script>([\s\S]*?)</script>", html).group(1)
        digest_b64 = base64.b64encode(hashlib.sha256(script_body.encode("utf-8")).digest()).decode("ascii")
        assert f"'sha256-{digest_b64}'" in m_sc.group(1), f"Hash CSP no coincide en {rel}"
        for tag in re.findall(r'<a\b[^>]*target="_blank"[^>]*>', html):
            assert "noopener" in tag, f"target=_blank sin noopener en {rel}: {tag}"
