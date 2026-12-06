#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Deterministic Ollama Client for EINSOF-II + MVM Swarm Lab
=========================================================
Zero-dependency HTTP client targeting ALADIN (192.168.100.21:11434) with
automatic fallback to local Ollama (127.0.0.1:11434).
Records exact prompt/completion token counts and wall-clock latency.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import numpy as np


DEFAULT_ENDPOINTS = (
    "http://192.168.100.21:11434",
    "http://127.0.0.1:11434",
)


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
        self.endpoints = list(endpoints or DEFAULT_ENDPOINTS)
        self.timeout_s = timeout_s
        self.active_endpoint = self._discover_endpoint()

    def _discover_endpoint(self) -> str:
        for ep in self.endpoints:
            try:
                req = urllib.request.Request(f"{ep.rstrip('/')}/api/tags", method="GET")
                with urllib.request.urlopen(req, timeout=4.0) as resp:
                    if resp.status == 200:
                        return ep.rstrip("/")
            except Exception:
                continue
        raise ConnectionError(f"No Ollama endpoint reachable among: {self.endpoints}")

    def list_models(self) -> List[str]:
        req = urllib.request.Request(f"{self.active_endpoint}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return [m["name"] for m in data.get("models", [])]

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
        req = urllib.request.Request(
            f"{self.active_endpoint}/api/generate",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
            dt_ms = (time.perf_counter() - t0) * 1000.0
            p_tok = int(raw.get("prompt_eval_count", 0))
            c_tok = int(raw.get("eval_count", 0))
            return LlmCallResult(
                model=model,
                endpoint=self.active_endpoint,
                text=(raw.get("response") or "").strip(),
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
                total_tokens=p_tok + c_tok,
                latency_ms=round(dt_ms, 2),
                ok=True,
            )
        except Exception as exc:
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
                error=str(exc),
            )

    def embed(self, text: str, model: str = "nomic-embed-text:latest") -> np.ndarray:
        payload = json.dumps({"model": model, "prompt": text, "keep_alive": "10m"}).encode("utf-8")
        req = urllib.request.Request(
            f"{self.active_endpoint}/api/embeddings",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=90.0) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
        vec = np.asarray(raw["embedding"], dtype=np.float64)
        if vec.size == 0 or not np.all(np.isfinite(vec)):
            raise ValueError("Invalid or non-finite embedding returned by Ollama")
        return vec
