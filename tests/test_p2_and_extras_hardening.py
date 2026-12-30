#!/usr/bin/env python3
"""Regression & Red-Team tests for 2026-12-29 P2 + extra-module hardening."""
from __future__ import annotations

import ast
import http.server
import math
import os
import socketserver
import threading
import urllib.request
from pathlib import Path

import numpy as np
import pytest

from pmtp.pmtp_stiefel import unit_sphere_retract
from talos_tap._security import (
    SafeCrossHostRedirectHandler,
    download_file_atomic,
    read_bounded_bytes,
    safe_http_open,
    validate_http_url,
)
from tools import brain_hygiene_7d, hybrid_bm25_rrf, kag_graphrag_latent_enricher

SUITE = Path(__file__).resolve().parent.parent


def test_unit_sphere_retract_extreme_scales_and_delegation() -> None:
    for scale in (1e200, 1e-200, 1e-320):
        vec = np.array([scale, scale, scale], dtype=np.float64)
        u, defect = unit_sphere_retract(vec)
        assert np.all(np.isfinite(u))
        assert defect <= 1e-15
        u_kag, d_kag = kag_graphrag_latent_enricher._exact_unit_retract(vec)
        u_bm25 = hybrid_bm25_rrf._neumaier_unit_sphere(vec)
        assert np.array_equal(u, u_kag)
        assert np.array_equal(u, u_bm25)
        assert math.isclose(defect, d_kag, abs_tol=0.0)

    big = np.full(1_000_000, 1.0 / math.sqrt(1_000_000), dtype=np.float64)
    u_big, defect_big = unit_sphere_retract(big)
    assert u_big.shape == (1_000_000,)
    assert defect_big <= 1e-14

    for bad in (np.array([]), np.zeros(8), np.array([1.0, np.nan]), np.array([1.0, np.inf])):
        with pytest.raises(ValueError):
            unit_sphere_retract(bad)

    u_fb, d_fb = unit_sphere_retract(np.zeros(8), allow_zero_fallback=True, fallback_seed=2027)
    assert u_fb.shape == (8,) and d_fb <= 1e-15


def test_brain_hygiene_archive_root_env_override(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    custom = tmp_path / "custom_archive"
    monkeypatch.setenv("POLYDIM_ARCHIVE_ROOT", str(custom))
    assert brain_hygiene_7d._resolve_default_archive_root() == custom


def test_validate_http_url_rejects_bad_schemes_and_userinfo() -> None:
    for bad in (
        "file:///etc/passwd",
        "ftp://example.com/model.bin",
        "https://user:pass@huggingface.co/model",
        "http://evil@127.0.0.1:11434/api/tags",
        "https://huggingface.co/\r\nInjected: 1",
    ):
        with pytest.raises(ValueError):
            validate_http_url(bad)
    assert validate_http_url("https://huggingface.co/api/models/foo") == ("https", "huggingface.co", 443)


def test_safe_redirect_strips_credentials_cross_origin_and_blocks_downgrade() -> None:
    handler = SafeCrossHostRedirectHandler(max_redirects=3, allowed_schemes=("https",), reject_forbidden_ips=False)
    req = urllib.request.Request(
        "https://huggingface.co/org/repo/resolve/main/model.bin",
        headers={"Authorization": "Bearer hf_secret_token", "Cookie": "session=abc", "Accept": "*/*"},
    )
    req.add_unredirected_header("Proxy-Authorization", "Basic secret")

    # Cross-origin HTTPS redirect (e.g. HF -> CDN): strips sensitive headers
    r_cdn = handler.redirect_request(req, None, 302, "Found", {}, "https://cdn-lfs.huggingface.co/blob/123")
    assert r_cdn is not None
    assert all(k.lower() not in ("authorization", "cookie", "proxy-authorization") for k in r_cdn.headers)
    assert all(k.lower() not in ("authorization", "cookie", "proxy-authorization") for k in r_cdn.unredirected_hdrs)
    assert r_cdn.headers.get("Accept") == "*/*"

    # Same-origin HTTPS redirect: preserves Authorization
    r_same = handler.redirect_request(req, None, 307, "Temporary Redirect", {}, "https://huggingface.co/org/repo/resolve/v2/model.bin")
    assert r_same is not None
    assert r_same.get_header("Authorization") == "Bearer hf_secret_token"

    # Scheme downgrade https -> http: blocked (either by scheme allowlist or explicit downgrade guard)
    with pytest.raises(ValueError, match=r"Disallowed URL scheme|downgrade"):
        handler.redirect_request(req, None, 302, "Found", {}, "http://huggingface.co/org/repo/file")

    # Redirect loop cap
    req_max = urllib.request.Request("https://huggingface.co/a")
    req_max._safe_redirect_count = 3  # type: ignore[attr-defined]
    with pytest.raises(ValueError, match="Too many"):
        handler.redirect_request(req_max, None, 302, "Found", {}, "https://huggingface.co/b")


class _LoopbackHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/big":
            body = b"A" * 4096
        elif self.path == "/redir":
            self.send_response(302)
            self.send_header("Location", "/ok")
            self.end_headers()
            return
        else:
            body = b'{"models":[]}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args) -> None:
        return


def test_safe_http_open_and_download_atomic_loopback(tmp_path: Path) -> None:
    with socketserver.TCPServer(("127.0.0.1", 0), _LoopbackHandler) as srv:
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            req_ok = urllib.request.Request(f"http://127.0.0.1:{port}/ok")
            with safe_http_open(req_ok, timeout=5, allow_redirects=False) as resp:
                assert read_bounded_bytes(resp, max_bytes=1024) == b'{"models":[]}'

            req_redir = urllib.request.Request(f"http://127.0.0.1:{port}/redir")
            with pytest.raises(ValueError, match="redirect blocked"):
                safe_http_open(req_redir, timeout=5, allow_redirects=False)

            dest = tmp_path / "weights.bin"
            dest.write_bytes(b"EXISTING_GOOD")
            req_big = urllib.request.Request(f"http://127.0.0.1:{port}/big")
            with pytest.raises(ValueError, match="max_bytes"):
                download_file_atomic(req_big, dest, timeout=5, max_bytes=1024, allowed_schemes=("http",))
            assert dest.read_bytes() == b"EXISTING_GOOD"
            assert list(tmp_path.glob("*.tmp")) == []

            dest_ok = tmp_path / "ok.json"
            nbytes = download_file_atomic(req_ok, dest_ok, timeout=5, max_bytes=1024, allowed_schemes=("http",))
            assert nbytes == len(b'{"models":[]}')
            assert dest_ok.read_bytes() == b'{"models":[]}'
        finally:
            srv.shutdown()
            th.join(timeout=3)


def test_extra_modules_have_no_raw_urlopen_or_headless_stdin_gaps() -> None:
    http_targets = [
        "polydim/miniserver.py",
        "standard_harness/universal_harness_gateway.py",
        "einsof_student_hub/einsof_client.py",
        "transducer_t2/egress_vec_to_nlp_dart.py",
    ]
    for rel in http_targets:
        tree = ast.parse((SUITE / rel).read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "urlopen":
                raise AssertionError(f"Raw urlopen found in {rel}:{node.lineno}")

    subproc_targets = [
        "polydim/miniserver.py",
        "src/mathesis2bin.py",
        "mathesis_bio_bridge/bio_bridge.py",
        "mathesis_bio_bridge/os_dispatch.py",
        "mathesis_eje2_bridges/quant_actuarial_bridge.py",
        "mathesis_eje2_bridges/se3_ros2_bridge.py",
        "mathesis_eje2_bridges/symplectic_md_bridge.py",
        "transducer_t2/egress_vec_to_nlp_dart.py",
        "transducer_t2/run_benchmark_t2.py",
        "transducer_t2/run_empirical_study_t2.py",
        "truninger_repro_pack/run_all_truninger_repro.py",
    ]
    for rel in subproc_targets:
        tree = ast.parse((SUITE / rel).read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "subprocess"
                and node.func.attr in ("run", "Popen", "check_output", "call")
            ):
                kw_names = {kw.arg for kw in node.keywords}
                assert "stdin" in kw_names or "input" in kw_names, f"Missing stdin= in {rel}:{node.lineno}"
