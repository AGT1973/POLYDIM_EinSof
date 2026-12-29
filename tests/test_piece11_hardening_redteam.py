from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SUITE = Path(__file__).resolve().parent.parent
if str(SUITE) not in sys.path:
    sys.path.insert(0, str(SUITE))

import audit_zero_trust_ast as azt
import setup_einsof


@pytest.mark.parametrize(
    "name,rel,code",
    [
        (
            "nested_verify_spoof",
            "pmtp/native_loader.py",
            "import ctypes\ndef load_verified_cdll(p):\n    def _verify_native_internal(): pass\n    _verify_native_internal()\n    return ctypes.CDLL(p)\n",
        ),
        (
            "early_cdll_before_verify",
            "pmtp/native_loader.py",
            "import ctypes\ndef load_verified_cdll(p):\n    x = ctypes.CDLL(p)\n    _verify_native_internal(p)\n    return x\n",
        ),
        (
            "operator_attrgetter",
            "evil.py",
            "import ctypes, operator\noperator.attrgetter('CDLL')(ctypes)('libc.so')\n",
        ),
        (
            "operator_methodcaller",
            "evil.py",
            "from operator import methodcaller\nmethodcaller('system', 'id')(object())\n",
        ),
        (
            "ctypes_windll_direct",
            "evil.py",
            "import ctypes\nctypes.windll.kernel32.VirtualAlloc(0, 1, 0, 0)\n",
        ),
        (
            "ctypes_cdll_lower",
            "evil.py",
            "import ctypes\nctypes.cdll.LoadLibrary('libc.so')\n",
        ),
        (
            "sys_modules_get",
            "evil.py",
            "import sys\nsys.modules.get('builtins')\n",
        ),
        (
            "object_subclasses",
            "evil.py",
            "object.__subclasses__()\n",
        ),
        (
            "star_import_privileged",
            "evil.py",
            "from os import *\n",
        ),
        (
            "spec_fake_sha_compare",
            "evil.py",
            "import hashlib, hmac, importlib.util\ndef f(p):\n    hashlib.sha256(b'').hexdigest()\n    hmac.compare_digest('a', 'a')\n    return importlib.util.spec_from_file_location('m', p)\n",
        ),
        (
            "fstring_globals",
            "evil.py",
            'globals()[f"{\'ev\'}al"]("1")\n',
        ),
    ],
)
def test_ast_zero_trust_blocks_piece11_bypasses(name: str, rel: str, code: str) -> None:
    violations = azt.scan_python_tree_zero_trust(code, rel, enforce_pinned_importlib=True)
    assert violations, f"Bypass NOT caught for {name}"


def test_manifest_rejects_empty_and_traversal(tmp_path: Path) -> None:
    # 1. Empty sha256_lf entries -> checked == 0 MUST fail
    (tmp_path / "MANIFEST.json").write_text(json.dumps({"files": {"a.py": {}}}), encoding="utf-8")
    assert azt.audit_manifest_integrity(str(tmp_path)) is False

    # 2. Traversal '..' MUST fail
    (tmp_path / "MANIFEST.json").write_text(
        json.dumps({"files": {"../outside.py": {"sha256_lf": "0" * 64}}}),
        encoding="utf-8",
    )
    assert azt.audit_manifest_integrity(str(tmp_path)) is False


def test_setup_einsof_strict_loopback_url_parsing() -> None:
    assert setup_einsof._is_loopback_ollama_url("http://127.0.0.1:11434") is True
    assert setup_einsof._is_loopback_ollama_url("http://localhost:11434") is True
    assert setup_einsof._is_loopback_ollama_url("http://[::1]:11434") is True
    assert setup_einsof._is_loopback_ollama_url("http://localhost.evil.com:11434") is False
    assert setup_einsof._is_loopback_ollama_url("http://evil.com:11434?host=127.0.0.1") is False


def test_setup_einsof_invalid_mcp_config_fails_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg_dir = tmp_path / ".gemini" / "config"
    cfg_dir.mkdir(parents=True)
    cfg = cfg_dir / "mcp_config.json"
    bad = "{invalid json!!!"
    cfg.write_text(bad, encoding="utf-8")
    monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path))
    with pytest.raises(RuntimeError, match="Fail-closed"):
        setup_einsof.configure_antigravity_mcp("http://127.0.0.1:11434", "einsof2-stiefel:1.5b-q8", assume_yes=True)
    assert cfg.read_text(encoding="utf-8") == bad


def test_setup_mathesis_check_only_cp1252_safe() -> None:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "cp1252"
    env["EINSOF_OFFLINE"] = "1"
    r = subprocess.run(
        [sys.executable, str(SUITE / "setup_mathesis.py"), "--check-only"],
        env=env,
        capture_output=True,
        text=True,
        errors="replace",
    )
    assert r.returncode == 0, f"setup_mathesis --check-only failed: {r.stdout}\n{r.stderr}"


def test_hello_polydim_runs_under_python_O() -> None:
    r = subprocess.run(
        [sys.executable, "-O", str(SUITE / "hello_polydim.py")],
        capture_output=True,
        text=True,
        errors="replace",
    )
    assert r.returncode == 0, f"hello_polydim -O failed: {r.stdout}\n{r.stderr}"
    assert "[OK] hello_polydim.py passed" in r.stdout
