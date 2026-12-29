#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Deterministic Ollama Client for EINSOF-II + MVM Swarm Lab
=========================================================
Zero-dependency HTTP client targeting configurable OLLAMA_HOST with
automatic fallback to local Ollama (127.0.0.1:11434).
Records exact prompt/completion token counts and wall-clock latency.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import numpy as np


DEFAULT_ENDPOINTS = (
    os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434"),
    "http://127.0.0.1:11434",
)


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Fail-closed redirect blocker preventing SSRF bounce from local/LAN endpoints."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        raise ValueError(f"HTTP redirect blocked (status={code})")


_MAX_OLLAMA_RESPONSE_BYTES = 16 * 1024 * 1024
_SAFE_OLLAMA_OPENER = urllib.request.build_opener(
    urllib.request.ProxyHandler({}),
    _NoRedirectHandler(),
)


def _read_bounded(resp: Any, limit: int = _MAX_OLLAMA_RESPONSE_BYTES) -> bytes:
    data = resp.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"Ollama HTTP response exceeded {limit} bytes")
    return data


def _validate_http_endpoint(ep: str) -> str:
    if not isinstance(ep, str) or not ep.strip():
        raise ValueError(f"Invalid empty Ollama endpoint: {ep!r}")
    clean = ep.strip().rstrip("/")
    parsed = urllib.parse.urlparse(clean)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Ollama endpoint must use http:// or https:// with explicit host, got {ep!r}")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Ollama endpoint must not embed userinfo credentials")
    if parsed.query or parsed.fragment:
        raise ValueError("Ollama endpoint must not include query or fragment")
    return clean


@dataclass
class LlmCallResult:
    model: str
    endpoint: str
    text: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    latency_ms: float
    ok: bool
    error: Optional[str] = None


class OllamaClusterClient:
    """Thread-safe deterministic client for ALADIN / local Ollama."""

    def __init__(self, endpoints: Optional[List[str]] = None, timeout_s: float = 180.0) -> None:
        raw_eps = list(endpoints or DEFAULT_ENDPOINTS)
        if not raw_eps:
            raise ValueError("endpoints list cannot be empty")
        self.endpoints = [_validate_http_endpoint(ep) for ep in raw_eps]
        if timeout_s <= 0 or not np.isfinite(timeout_s):
            raise ValueError(f"Invalid timeout_s: {timeout_s}")
        self.timeout_s = float(timeout_s)
        self.active_endpoint = self._discover_endpoint()

    def _ordered_candidates(self) -> List[str]:
        return [self.active_endpoint, *[ep for ep in self.endpoints if ep != self.active_endpoint]]

    def _discover_endpoint(self) -> str:
        for ep in self.endpoints:
            try:
                req = urllib.request.Request(f"{ep}/api/tags", method="GET")
                with _SAFE_OLLAMA_OPENER.open(req, timeout=4.0) as resp:
                    if resp.status == 200:
                        return ep
            except Exception:
                continue
        raise ConnectionError(f"No Ollama endpoint reachable among: {self.endpoints}")

    def list_models(self) -> List[str]:
        last_err: Optional[Exception] = None
        for ep in self._ordered_candidates():
            try:
                req = urllib.request.Request(f"{ep}/api/tags", method="GET")
                with _SAFE_OLLAMA_OPENER.open(req, timeout=10.0) as resp:
                    data = json.loads(_read_bounded(resp).decode("utf-8"))
                self.active_endpoint = ep
                return [m["name"] for m in data.get("models", []) if m.get("name")]
            except Exception as exc:
                last_err = exc
        raise ConnectionError(f"All Ollama endpoints failed in list_models: {last_err}")

    def generate(
        self,
        model: str,
        prompt: str,
        system: str = "",
        num_predict: int = 256,
        temperature: float = 0.0,
        seed: int = 42,
        json_mode: bool = False,
        json_schema: Optional[Dict[str, Any]] = None,
    ) -> LlmCallResult:
        t0 = time.perf_counter()
        payload: Dict[str, Any] = {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "keep_alive": "10m",
            "options": {
                "temperature": temperature,
                "seed": seed,
                "num_predict": num_predict,
                "num_ctx": 2048,
                "top_p": 1.0,
            },
        }
        if system:
            payload["system"] = system
        if json_schema is not None:
            payload["format"] = json_schema
        elif json_mode:
            payload["format"] = "json"
        # Disable Qwen3 verbose <think> overhead when bounded MVM output is required
        if model.startswith("qwen3"):
            payload["think"] = False

        body = json.dumps(payload).encode("utf-8")
        last_err_str = ""
        for ep in self._ordered_candidates():
            req = urllib.request.Request(
                f"{ep}/api/generate",
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with _SAFE_OLLAMA_OPENER.open(req, timeout=self.timeout_s) as resp:
                    raw = json.loads(_read_bounded(resp).decode("utf-8"))
                self.active_endpoint = ep
                dt_ms = (time.perf_counter() - t0) * 1000.0
                p_tok = int(raw.get("prompt_eval_count", 0))
                c_tok = int(raw.get("eval_count", 0))
                return LlmCallResult(
                    model=model,
                    endpoint=ep,
                    text=(raw.get("response") or "").strip(),
                    prompt_tokens=p_tok,
                    completion_tokens=c_tok,
                    total_tokens=p_tok + c_tok,
                    latency_ms=round(dt_ms, 2),
                    ok=True,
                )
            except Exception as exc:
                last_err_str = str(exc)
                continue

        dt_ms = (time.perf_counter() - t0) * 1000.0
        return LlmCallResult(
            model=model,
            endpoint=self.active_endpoint,
            text="",
            prompt_tokens=0,
            completion_tokens=0,
            total_tokens=0,
            latency_ms=round(dt_ms, 2),
            ok=False,
            error=last_err_str,
        )

    def embed(self, text: str, model: str = "nomic-embed-text:latest") -> np.ndarray:
        last_exc: Optional[Exception] = None
        for ep in self._ordered_candidates():
            # 1) Canonical Ollama /api/embed
            try:
                p_new = json.dumps({"model": model, "input": text, "keep_alive": "10m"}).encode("utf-8")
                req_new = urllib.request.Request(
                    f"{ep}/api/embed",
                    data=p_new,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with _SAFE_OLLAMA_OPENER.open(req_new, timeout=90.0) as resp:
                    raw = json.loads(_read_bounded(resp).decode("utf-8"))
                embs = raw.get("embeddings")
                if isinstance(embs, list) and embs:
                    vec = np.asarray(embs[0], dtype=np.float64)
                    if vec.size == 0 or not np.all(np.isfinite(vec)):
                        raise ValueError("Invalid or non-finite embedding returned by Ollama /api/embed")
                    self.active_endpoint = ep
                    return vec
            except urllib.error.HTTPError as http_err:
                if http_err.code != 404:
                    last_exc = http_err
                    continue
            except Exception as exc:
                last_exc = exc
                continue

            # 2) Legacy Ollama /api/embeddings fallback (when /api/embed returned 404)
            try:
                p_old = json.dumps({"model": model, "prompt": text, "keep_alive": "10m"}).encode("utf-8")
                req_old = urllib.request.Request(
                    f"{ep}/api/embeddings",
                    data=p_old,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with _SAFE_OLLAMA_OPENER.open(req_old, timeout=90.0) as resp:
                    raw = json.loads(_read_bounded(resp).decode("utf-8"))
                vec = np.asarray(raw["embedding"], dtype=np.float64)
                if vec.size == 0 or not np.all(np.isfinite(vec)):
                    raise ValueError("Invalid or non-finite embedding returned by Ollama /api/embeddings")
                self.active_endpoint = ep
                return vec
            except Exception as exc:
                last_exc = exc
                continue

        raise ConnectionError(f"Failed to obtain finite embedding across Ollama endpoints: {last_exc}")
