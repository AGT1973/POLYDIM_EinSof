#!/usr/bin/env python3
"""Cross-piece theory + practice consistency regression tests (Pieces 1-11).

Verifies:
1. Zero forbidden stale markers across onboarding docs + llms-full.txt + SECURITY/CLAIMS.
2. Zero corrupted LaTeX control chars (\t, \x07, \x08) or shell-mangled fragments in flagship docs.
3. Unified 11-piece synthesis section present in Paper, Paper V2027, Whitebook, Thesis, and PG/GraphRAG docs.
4. Fail-closed HTTP perimeter (no proxy on local/LAN, blocks file://, userinfo, and 302 redirects).
5. Single-handle Win32 PID liveness checks ExitTime before any STILL_ACTIVE fallback.
"""

from __future__ import annotations

import http.server
import re
import socketserver
import sys
import threading
import urllib.request
from pathlib import Path

import pytest
import yaml

SUITE = Path(__file__).resolve().parent.parent
if str(SUITE) not in sys.path:
    sys.path.insert(0, str(SUITE))


FLAGSHIP_DOCS = (
    "docs/Paper_V1550_POLYDIM.md",
    "docs/paper_V2027_Polydim_Einsof.md",
    "docs/POLYDIM_EINSOFOS_ENTERPRISE_WHITEBOOK_V1550.md",
    "docs/TESIS_DOCTORAL_TOMO_COMPLETO.md",
)

PG_GRAPHRAG_DOCS = (
    "docs/KAG_GRAPHRAG_ABBEL_MATHESIS_BM25_RRF.md",
    "docs/AUTOINSTALACION_PGVECTOR_Y_GRAPHRAG_PARA_IAS.md",
    "docs/MIGRACION_MARKDOWN_A_PGVECTOR_Y_GRAPHRAG.md",
)


def test_no_forbidden_stale_markers_in_extended_docs() -> None:
    contract = yaml.safe_load((SUITE / "ENTRY_CONTRACT.yaml").read_text(encoding="utf-8"))
    markers = contract.get("forbidden_stale_markers", [])
    assert markers
    docs = (
        "README.md",
        "README_zh.md",
        "AGENT_BOOTSTRAP.md",
        "INSTALL_AND_COMPILE.md",
        "SECURITY.md",
        "CLAIMS.md",
        "llms-full.txt",
        "docs/llms-full.txt",
    )
    for rel in docs:
        txt = (SUITE / rel).read_text(encoding="utf-8")
        for m in markers:
            assert m not in txt, f"Forbidden stale marker {m!r} found in {rel}"


def test_ast_scope_docs_reflect_two_tier_lattice() -> None:
    for rel in ("AGENT_BOOTSTRAP.md", "INSTALL_AND_COMPILE.md", "SECURITY.md", "llms-full.txt", "docs/llms-full.txt"):
        txt = (SUITE / rel).read_text(encoding="utf-8")
        assert "Tier-0" in txt and "Tier-1" in txt, f"{rel} missing Two-Tier AST lattice description"
        assert "covers `mthc.py` and 3 kit files only" not in txt
        assert "no** audita `setup_einsof.py`" not in txt


def test_flagship_docs_clean_latex_and_11_piece_section() -> None:
    bad_frags = ("factor .0482$", "factor .0606$", "(\\,\\text{K}$)", "(\\,\\text{mK}$)")
    for rel in FLAGSHIP_DOCS:
        raw = (SUITE / rel).read_text(encoding="utf-8")
        ctrls = sorted({repr(ch) for ch in raw if ord(ch) < 32 and ch not in ("\n", "\r")})
        assert not ctrls, f"Corrupted control characters {ctrls} in {rel}"
        for frag in bad_frags:
            assert frag not in raw, f"Shell-mangled fragment {frag!r} in {rel}"
        assert ("Consolidated 11-Piece" in raw) or ("Síntesis de las 11 Piezas Endurecidas" in raw), (
            f"Missing unified 11-piece synthesis section in {rel}"
        )


def test_pg_graphrag_docs_include_piece9_10_invariants() -> None:
    for rel in PG_GRAPHRAG_DOCS:
        txt = (SUITE / rel).read_text(encoding="utf-8")
        assert "SAVEPOINT" in txt and "max_abs" in txt and "cut-locus" in txt, f"{rel} missing Piece 9/10 invariants"


def test_safe_http_perimeters_block_bad_schemes_userinfo_and_redirects(monkeypatch: pytest.MonkeyPatch) -> None:
    from einsof_mvm_lab.ollama_client import _SAFE_OLLAMA_OPENER, _validate_http_endpoint
    from mcp_servers.polydim_einsof_mcp import _safe_mcp_urlopen
    from talos_tap._security import build_no_redirect_opener
    from talos_tap.sovereign_1p5b_engine import post_ollama

    # Scheme & userinfo rejection
    with pytest.raises(ValueError):
        _validate_http_endpoint("file:///etc/passwd")
    with pytest.raises(ValueError):
        _validate_http_endpoint("http://user:pass@127.0.0.1:11434")
    with pytest.raises(ValueError):
        _validate_http_endpoint("http://127.0.0.1:11434?x=1")
    with pytest.raises(ValueError):
        _safe_mcp_urlopen(urllib.request.Request("file:///etc/passwd"), timeout=1.0)
    with pytest.raises(ValueError):
        _safe_mcp_urlopen(urllib.request.Request("http://u:p@127.0.0.1:11434/api/tags"), timeout=1.0)
    with pytest.raises(ValueError):
        post_ollama("file:///etc/passwd", "/api/generate", {}, timeout_s=1.0)
    with pytest.raises(ValueError):
        post_ollama("http://127.0.0.1:11434", "api/generate", {}, timeout_s=1.0)

    # Verify ProxyHandler({}) suppresses any ProxyHandler in talos_tap opener AND bypasses HTTP_PROXY env
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    assert not any(isinstance(h, urllib.request.ProxyHandler) for h in build_no_redirect_opener().handlers)

    # Verify 302 redirect bounce is blocked fail-closed on loopback
    class _Redirect302Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:1/")
            self.end_headers()

        def do_POST(self):  # noqa: N802
            n = int(self.headers.get("Content-Length", "0") or "0")
            if n > 0:
                self.rfile.read(n)
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:1/")
            self.end_headers()

        def log_message(self, format, *args):  # noqa: A002
            return

    with socketserver.TCPServer(("127.0.0.1", 0), _Redirect302Handler) as srv:
        port = srv.server_address[1]
        t = threading.Thread(target=srv.handle_request, daemon=True)
        t.start()
        with pytest.raises(ValueError, match="redirect blocked"):
            _SAFE_OLLAMA_OPENER.open(f"http://127.0.0.1:{port}/api/tags", timeout=3.0)

    with socketserver.TCPServer(("127.0.0.1", 0), _Redirect302Handler) as srv:
        port = srv.server_address[1]
        t = threading.Thread(target=srv.handle_request, daemon=True)
        t.start()
        with pytest.raises(ValueError, match="redirect blocked"):
            _safe_mcp_urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/api/tags"), timeout=3.0)

    with socketserver.TCPServer(("127.0.0.1", 0), _Redirect302Handler) as srv:
        port = srv.server_address[1]
        t = threading.Thread(target=srv.handle_request, daemon=True)
        t.start()
        with pytest.raises(ValueError, match="redirect blocked"):
            post_ollama(f"http://127.0.0.1:{port}", "/api/generate", {}, timeout_s=3.0)


def test_shm_bus_checks_exit_time_before_still_active() -> None:
    src = (SUITE / "pmtp" / "pmtp_shm_bus.py").read_text(encoding="utf-8")
    m = re.search(r"def _is_pid_identity_alive[\s\S]+?finally:\s+kernel32\.CloseHandle\(h\)", src)
    assert m, "Missing _is_pid_identity_alive Win32 block"
    body = m.group(0)
    assert "exit_tok ==" in body and "GetExitCodeProcess" in body
    assert body.index("exit_tok ==") < body.index("GetExitCodeProcess"), (
        "ExitTime check must precede GetExitCodeProcess STILL_ACTIVE fallback"
    )


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
