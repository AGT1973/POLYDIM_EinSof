#!/usr/bin/env python3
"""Regression tests for Pieces 7 (7_atelier) & 8 (8_antigravity_mcp) P0/P1 hardening."""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import pytest

SUITE_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _run_mcp_stdio(rel_script: str, lines: list[str]) -> list[dict]:
    payload = "\n".join(lines) + "\n"
    proc = subprocess.run(
        [sys.executable, str(SUITE_ROOT / rel_script)],
        input=payload,
        capture_output=True,
        text=True,
        timeout=20,
        cwd=str(SUITE_ROOT),
    )
    assert proc.returncode == 0, f"{rel_script} failed rc={proc.returncode} stderr={proc.stderr}"
    out = []
    for ln in proc.stdout.splitlines():
        ln = ln.strip()
        if ln:
            out.append(json.loads(ln))
    return out


def test_siphash_rust_isize_max_and_write_unaligned() -> None:
    src = (SUITE_ROOT / "pmtp" / "atelier_siphash.rs").read_text(encoding="utf-8")
    assert "data_len > isize::MAX as usize" in src
    assert "out_tag.write_unaligned(" in src
    assert "*out_tag =" not in src


def test_build_bat_hardening_and_vswhere() -> None:
    bat = (SUITE_ROOT / "tools" / "atelier_kernel" / "build.bat").read_text(encoding="utf-8")
    for flag in ["/GS", "/guard:cf", "/sdl", "/W4", "/DYNAMICBASE", "/NXCOMPAT", "/GUARD:CF", "overflow-checks=yes", "vswhere.exe"]:
        assert flag in bat, f"Missing hardening flag or lookup: {flag}"
    assert "cl.exe" in bat
    assert "cl.exe /std:c++20 /O2 /arch:AVX /EHsc /utf-8 atelier_stiefel.cpp /Fe:atelier_stiefel_cpp.exe > nul 2>&1" not in bat


def test_atelier_readme_no_local_file_uri() -> None:
    readme = (SUITE_ROOT / "tools" / "atelier_kernel" / "README.md").read_text(encoding="utf-8")
    assert "file:///E:/" not in readme


def test_atelier_and_cockpit_html_csp_and_no_innerhtml() -> None:
    for rel in ["ui/atelier_co_working_studio.html", "ui/suite_cockpit.html"]:
        html = (SUITE_ROOT / rel).read_text(encoding="utf-8")
        assert 'http-equiv="Content-Security-Policy"' in html, f"Missing CSP in {rel}"
        assert ".innerHTML" not in html, f"Unexpected innerHTML sink left in {rel}"
        assert "E:\\SUITE\\bin\\kernel.exe" not in html, f"Local Windows path leak left in {rel}"
    studio = (SUITE_ROOT / "ui/atelier_co_working_studio.html").read_text(encoding="utf-8")
    assert "AbortController" in studio
    assert "ATELIER_MAX_RESPONSE_BYTES" in studio
    assert "crypto.getRandomValues" in studio


def test_manifest_pins_atelier_kernel_sources() -> None:
    manifest = json.loads((SUITE_ROOT / "MANIFEST.json").read_text(encoding="utf-8"))
    files = manifest.get("files", {})
    for rel in [
        "tools/atelier_kernel/README.md",
        "tools/atelier_kernel/atelier_abi.hpp",
        "tools/atelier_kernel/atelier_stiefel.cpp",
        "tools/atelier_kernel/atelier_stiefel.rs",
        "tools/atelier_kernel/build.bat",
    ]:
        assert rel in files, f"{rel} missing from MANIFEST.json['files']"


def test_mcp_launch_atelier_studio_rejects_bad_ports() -> None:
    sys.path.insert(0, str(SUITE_ROOT))
    import mcp_servers.mathesis_mcp_server as mm

    for bad in [True, False, 0, 80, 1023, 65536, -1, "8766", None]:
        res = mm.tool_launch_atelier_studio({"port": bad})
        assert res["status"] == "ERROR"
        assert res["exit_code"] == 1


@pytest.mark.parametrize(
    "script",
    [
        "mcp_servers/polydim_einsof_mcp.py",
        "mcp_servers/mathesis_mcp_server.py",
        "mcp_servers/everyday_mvm_mcp.py",
    ],
)
@pytest.mark.slow
def test_mcp_servers_h05_jsonrpc_fail_closed(script: str) -> None:
    reqs = [
        "{bad json",
        json.dumps([1, 2, 3]),
        json.dumps({"jsonrpc": "1.0", "id": 1, "method": "ping"}),
        json.dumps({"jsonrpc": "2.0", "id": True, "method": "ping"}),
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": ""}),
        json.dumps({"jsonrpc": "2.0", "id": 3, "method": "ping", "params": ["not-obj"]}),
        json.dumps({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "ping", "arguments": ["bad"]}}),
        json.dumps({"jsonrpc": "2.0", "id": 5, "method": "ping"}),
    ]
    resps = _run_mcp_stdio(script, reqs)
    assert len(resps) == 8, f"{script} expected 8 responses, got {len(resps)}: {resps}"
    assert resps[0]["error"]["code"] == -32700
    assert resps[1]["error"]["code"] == -32600
    assert resps[2]["error"]["code"] == -32600
    assert resps[3]["error"]["code"] == -32600
    assert resps[4]["error"]["code"] == -32600
    assert resps[5]["error"]["code"] == -32602
    assert resps[6]["error"]["code"] == -32602
    assert resps[7]["id"] == 5 and resps[7]["result"] == {}


def test_mcp_servers_reuse_security_helpers_no_unbounded_reads() -> None:
    for rel in [
        "mcp_servers/polydim_einsof_mcp.py",
        "mcp_servers/mathesis_mcp_server.py",
        "mcp_servers/everyday_mvm_mcp.py",
    ]:
        src = (SUITE_ROOT / rel).read_text(encoding="utf-8")
        assert "from talos_tap._security import" in src, f"{rel} should reuse talos_tap._security"
        assert "redact_secrets" in src
        assert "r.read()" not in src and "resp.read()" not in src and "e.read()" not in src
