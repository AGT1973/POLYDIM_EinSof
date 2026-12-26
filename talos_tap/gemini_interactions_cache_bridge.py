#!/usr/bin/env python3
"""Gemini Interactions API Stateful Implicit-Caching Bridge (95% Cached-Input Discount).

Honest contract:
- Closed Gemini APIs (Gemini 4 / Helium / Hydrogen / 3.8 Flash) do NOT expose raw KV-cache
  tensors, LoRA weights, or continuous latent vector injection.
- Official cost-reduction mechanism (verified in google-genai >= 2.0.0 Interactions API):
    1. Byte-identical static system_instruction (>= 4,096 tokens) enables implicit prefix caching.
    2. Stateful turns via `previous_interaction_id` maximize cache hits across turns.
    3. Cached input tokens pay ~5% of the standard input price (95% discount on cached input).
    4. Optional Two-Brain local pre-pass (ALADIN Ollama $0) distills long payloads down to a
       tiny delta before calling Gemini, shrinking uncached input tokens too.

Security:
- Reads ONLY GEMINI_API_KEY / GOOGLE_API_KEY from environment or ~/.gandalf_vault/keys.env
  (NEVER touches GEMINI_PAID_* unless explicitly overridden via env GEMINI_ALLOW_PAID=1).
- Never prints, logs, or writes any API key value.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_PREFIX_PATH = Path(__file__).resolve().parent / "persona_mathesis_canonical_prefix.md"
DEFAULT_MODEL = "gemini-3.8-flash"
DEFAULT_OLLAMA_URL = os.environ.get("TALOS_OLLAMA_URL", "http://192.168.100.21:11434")
DEFAULT_LOCAL_MODEL = os.environ.get("TALOS_PERSONA_MODEL", "gandalf-persona-v7:1.5b-q8")
CACHED_INPUT_MULTIPLIER = 0.05  # Official 95% discount on cached input tokens


@dataclass
class TurnMetrics:
    turn: int
    model: str
    interaction_id: str
    previous_interaction_id: Optional[str]
    latency_ms: float
    total_input_tokens: int
    total_cached_tokens: int
    total_output_tokens: int
    total_thought_tokens: int
    total_tokens: int
    uncached_input_tokens: int
    cache_hit_ratio: float
    effective_input_cost_ratio: float
    input_cost_savings_pct: float
    reply_preview: str


def load_free_gemini_api_key() -> tuple[Optional[str], str]:
    """Load GEMINI_API_KEY or GOOGLE_API_KEY without touching paid keys or printing secrets."""
    for env_name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        val = os.environ.get(env_name, "").strip()
        if val:
            return val, f"env:{env_name}"
    vault_env = Path.home() / ".gandalf_vault" / "keys.env"
    if vault_env.exists():
        for raw_line in vault_env.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k in ("GEMINI_API_KEY", "GOOGLE_API_KEY") and v:
                return v, f"vault:{k}"
    return None, "missing"


def load_canonical_prefix(prefix_path: Optional[Path] = None) -> tuple[str, str, int]:
    p = Path(prefix_path) if prefix_path else DEFAULT_PREFIX_PATH
    text = p.read_text(encoding="utf-8")
    raw = text.encode("utf-8")
    return text, hashlib.sha256(raw).hexdigest(), len(raw)


def _extract_reply_text(interaction: Any) -> str:
    """Extract assistant reply text from both SDK objects and raw v1beta/interactions JSON."""
    if isinstance(interaction, dict):
        # 1. Modern v1beta/interactions shape: steps: [{type: 'thought'|'message', content: [{text: ...}]}]
        steps = interaction.get("steps")
        if isinstance(steps, list):
            parts: List[str] = []
            for st in steps:
                if not isinstance(st, dict) or st.get("type") == "thought":
                    continue
                content = st.get("content")
                if isinstance(content, list):
                    for c in content:
                        if isinstance(c, dict) and c.get("text"):
                            parts.append(str(c["text"]))
                elif isinstance(content, dict) and content.get("text"):
                    parts.append(str(content["text"]))
                elif st.get("text"):
                    parts.append(str(st["text"]))
            if parts:
                return "\n".join(parts).strip()
        # 2. outputs / output shape
        for key in ("outputs", "output"):
            arr = interaction.get(key)
            if isinstance(arr, list):
                parts = []
                for out in arr:
                    if isinstance(out, dict):
                        if out.get("text"):
                            parts.append(str(out["text"]))
                        elif isinstance(out.get("content"), list):
                            for c in out["content"]:
                                if isinstance(c, dict) and c.get("text"):
                                    parts.append(str(c["text"]))
                if parts:
                    return "\n".join(parts).strip()
        return ""
    # SDK object fallback
    outputs = getattr(interaction, "outputs", None) or []
    parts = []
    for out in outputs:
        t = getattr(out, "text", None)
        if t:
            parts.append(str(t))
        elif isinstance(out, dict) and out.get("text"):
            parts.append(str(out["text"]))
    if parts:
        return "\n".join(parts).strip()
    steps = getattr(interaction, "steps", None) or []
    for st in steps:
        if getattr(st, "type", None) == "thought":
            continue
        for c in getattr(st, "content", None) or []:
            t = getattr(c, "text", None)
            if t:
                parts.append(str(t))
    return "\n".join(parts).strip()


def _usage_int(usage: Any, field: str) -> int:
    if usage is None:
        return 0
    val = getattr(usage, field, None)
    if val is None and isinstance(usage, dict):
        val = usage.get(field)
    return int(val or 0)


def compute_cost_metrics(total_in: int, cached_in: int) -> tuple[int, float, float, float]:
    cached = max(0, min(cached_in, total_in))
    uncached = max(0, total_in - cached)
    if total_in <= 0:
        return 0, 0.0, 1.0, 0.0
    hit_ratio = cached / float(total_in)
    eff_cost_ratio = (uncached + CACHED_INPUT_MULTIPLIER * cached) / float(total_in)
    savings_pct = (1.0 - eff_cost_ratio) * 100.0
    return uncached, round(hit_ratio, 6), round(eff_cost_ratio, 6), round(savings_pct, 2)


def _dedup_exact_lines(raw_text: str) -> tuple[str, int]:
    """Losslessly collapse exact duplicate lines while keeping first occurrence order and count."""
    seen: Dict[str, int] = {}
    order: List[str] = []
    collapsed = 0
    for line in raw_text.splitlines():
        key = line.strip()
        if not key:
            if order and order[-1] != "":
                order.append("")
            continue
        if key in seen:
            seen[key] += 1
            collapsed += 1
        else:
            seen[key] = 1
            order.append(line)
    out_lines: List[str] = []
    for line in order:
        key = line.strip()
        if key and seen.get(key, 1) > 1:
            out_lines.append(f"{line} [repetida x{seen[key]}]")
        else:
            out_lines.append(line)
    return "\n".join(out_lines), collapsed


def local_aladin_distill(
    raw_text: str,
    task: str = "Extraé únicamente los hechos numéricos, fechas, IDs y conclusiones clave en viñetas cortas en castellano sin omitir ninguna métrica.",
    *,
    ollama_url: str = DEFAULT_OLLAMA_URL,
    local_model: str = DEFAULT_LOCAL_MODEL,
    timeout_s: float = 90.0,
    num_predict: int = 384,
) -> Dict[str, Any]:
    """Optional $0 local distillation pass on ALADIN Ollama before sending delta to Gemini."""
    deduped_text, dup_collapsed = _dedup_exact_lines(raw_text)
    payload = json.dumps(
        {
            "model": local_model,
            "messages": [
                {"role": "system", "content": task},
                {"role": "user", "content": deduped_text},
            ],
            "stream": False,
            "keep_alive": "10m",
            "options": {
                "temperature": 0.0,
                "num_predict": int(num_predict),
                "num_ctx": min(16384, max(4096, len(deduped_text) // 2 + 1024)),
            },
        }
    ).encode("utf-8")
    from talos_tap._security import (
        build_no_redirect_opener,
        read_bounded_http_json,
        validate_ollama_url,
    )

    safe_base = validate_ollama_url(ollama_url)
    req = urllib.request.Request(
        f"{safe_base}/api/chat",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t0 = time.perf_counter()
    opener = build_no_redirect_opener()
    with opener.open(req, timeout=timeout_s) as resp:
        d = read_bounded_http_json(resp)
    summary = ((d.get("message") or {}).get("content") or "").strip()
    done_reason = str(d.get("done_reason") or "")
    in_bytes = len(raw_text.encode("utf-8"))
    dedup_bytes = len(deduped_text.encode("utf-8"))
    out_bytes = len(summary.encode("utf-8"))
    return {
        "ok": True,
        "local_model": local_model,
        "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        "raw_bytes": in_bytes,
        "deduped_bytes": dedup_bytes,
        "duplicate_lines_collapsed": dup_collapsed,
        "distilled_bytes": out_bytes,
        "byte_reduction_pct": round((1.0 - out_bytes / max(1, in_bytes)) * 100.0, 2),
        "done_reason": done_reason,
        "truncated": done_reason == "length",
        "distilled_text": summary,
    }



class GeminiInteractionsCacheSession:
    """Stateful multi-turn session maximizing Gemini implicit prefix caching."""

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        model: str = DEFAULT_MODEL,
        prefix_path: Optional[Path] = None,
        system_instruction: Optional[str] = None,
        store: bool = True,
        timeout_s: float = 45.0,
    ) -> None:
        if api_key is None:
            api_key, src = load_free_gemini_api_key()
            self.key_source = src
        else:
            self.key_source = "explicit_arg"
        if not api_key:
            raise RuntimeError("No GEMINI_API_KEY / GOOGLE_API_KEY found in env or ~/.gandalf_vault/keys.env")

        self._api_key = api_key
        self.timeout_s = float(timeout_s)
        self.model = model
        if system_instruction is not None:
            self.system_instruction = system_instruction
            self.prefix_sha256 = hashlib.sha256(system_instruction.encode("utf-8")).hexdigest()
            self.prefix_bytes = len(system_instruction.encode("utf-8"))
        else:
            self.system_instruction, self.prefix_sha256, self.prefix_bytes = load_canonical_prefix(prefix_path)
        self.store = bool(store)
        self.previous_interaction_id: Optional[str] = None
        self.history: List[TurnMetrics] = []

    def _rest_create(self, body: Dict[str, Any], retries: int = 2) -> Dict[str, Any]:
        import urllib.error

        raw = json.dumps(body).encode("utf-8")
        last_err: Optional[Exception] = None
        for attempt in range(retries + 1):
            req = urllib.request.Request(
                "https://generativelanguage.googleapis.com/v1beta/interactions",
                data=raw,
                headers={"Content-Type": "application/json", "x-goog-api-key": self._api_key},
                method="POST",
            )
            from talos_tap._security import (
                build_no_redirect_opener,
                read_bounded_error,
                read_bounded_http_json,
            )

            try:
                opener = build_no_redirect_opener()
                with opener.open(req, timeout=self.timeout_s) as resp:
                    return read_bounded_http_json(resp)
            except urllib.error.HTTPError as exc:
                err_body = read_bounded_error(exc)[:350]
                last_err = RuntimeError(f"HTTP {exc.code}: {err_body}")
                if exc.code in (429, 500, 503) and attempt < retries:
                    time.sleep(2.0 * (attempt + 1))
                    continue
                raise last_err
            except Exception as exc:
                last_err = exc
                if attempt < retries:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise
        raise last_err or RuntimeError("REST call failed")

    def ask(
        self,
        user_prompt: str,
        *,
        model_override: Optional[str] = None,
        extra_context: Optional[str] = None,
    ) -> tuple[str, TurnMetrics]:
        use_model = model_override or self.model
        inp = user_prompt.strip()
        if extra_context:
            inp = f"{extra_context.strip()}\n\n{inp}"

        body: Dict[str, Any] = {
            "model": use_model,
            "input": inp,
            "system_instruction": self.system_instruction,
            "store": self.store,
        }
        prev_id = self.previous_interaction_id
        if prev_id:
            body["previous_interaction_id"] = prev_id

        t0 = time.perf_counter()
        interaction = self._rest_create(body)
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        usage = interaction.get("usage")
        total_in = _usage_int(usage, "total_input_tokens")
        cached_in = _usage_int(usage, "total_cached_tokens")
        total_out = _usage_int(usage, "total_output_tokens")
        thought_tok = _usage_int(usage, "total_thought_tokens")
        total_tok = _usage_int(usage, "total_tokens")
        uncached, hit_ratio, eff_ratio, save_pct = compute_cost_metrics(total_in, cached_in)

        reply = _extract_reply_text(interaction)
        inter_id = str(interaction.get("id") or "")
        if inter_id and self.store:
            self.previous_interaction_id = inter_id

        metrics = TurnMetrics(
            turn=len(self.history) + 1,
            model=use_model,
            interaction_id=inter_id,
            previous_interaction_id=prev_id,
            latency_ms=latency_ms,
            total_input_tokens=total_in,
            total_cached_tokens=cached_in,
            total_output_tokens=total_out,
            total_thought_tokens=thought_tok,
            total_tokens=total_tok,
            uncached_input_tokens=uncached,
            cache_hit_ratio=hit_ratio,
            effective_input_cost_ratio=eff_ratio,
            input_cost_savings_pct=save_pct,
            reply_preview=reply[:180],
        )
        self.history.append(metrics)
        return reply, metrics

    def summary(self) -> Dict[str, Any]:
        sum_in = sum(m.total_input_tokens for m in self.history)
        sum_cached = sum(m.total_cached_tokens for m in self.history)
        sum_out = sum(m.total_output_tokens for m in self.history)
        uncached, hit_ratio, eff_ratio, save_pct = compute_cost_metrics(sum_in, sum_cached)
        warm = self.history[1:] if len(self.history) > 1 else []
        warm_in = sum(m.total_input_tokens for m in warm)
        warm_cached = sum(m.total_cached_tokens for m in warm)
        w_unc, w_hit, w_eff, w_save = compute_cost_metrics(warm_in, warm_cached)
        return {
            "model": self.model,
            "key_source": self.key_source,
            "prefix_sha256": self.prefix_sha256,
            "prefix_bytes": self.prefix_bytes,
            "turns": len(self.history),
            "all_turns": {
                "total_input_tokens": sum_in,
                "total_cached_tokens": sum_cached,
                "uncached_input_tokens": uncached,
                "total_output_tokens": sum_out,
                "cache_hit_ratio": hit_ratio,
                "effective_input_cost_ratio": eff_ratio,
                "input_cost_savings_pct": save_pct,
            },
            "warm_turns_only": {
                "turns": len(warm),
                "total_input_tokens": warm_in,
                "total_cached_tokens": warm_cached,
                "uncached_input_tokens": w_unc,
                "cache_hit_ratio": w_hit,
                "effective_input_cost_ratio": w_eff,
                "input_cost_savings_pct": w_save,
            },
            "per_turn": [asdict(m) for m in self.history],
        }


def run_verify_benchmark(
    *,
    model: str,
    second_model: Optional[str],
    prefix_path: Optional[Path],
    out_json: Optional[Path],
    turns: int = 4,
) -> int:
    session = GeminiInteractionsCacheSession(model=model, prefix_path=prefix_path)
    prompts = [
        "En una sola oración: confirmá que recibiste el prefijo canónico y nombrá la regla Stiefel principal.",
        "En una sola oración: qué protocolo evita serializar tensores D>=100 como texto plano 1D?",
        "En una sola oración: cuál es el límite práctico de las APIs cerradas de Gemini respecto a KV-cache y pesos?",
        "En una sola oración: resumí en 3 términos la arquitectura recomendada para ahorrar tokens en Gemini.",
    ][: max(2, min(turns, 4))]

    print(f"=== GEMINI INTERACTIONS IMPLICIT CACHE VERIFY ===")
    print(f"model={model} | second_model={second_model or model} | key_source={session.key_source}")
    print(f"prefix_bytes={session.prefix_bytes:,} | prefix_sha256={session.prefix_sha256[:16]}...")

    for i, p in enumerate(prompts):
        m_ov = second_model if (second_model and i == len(prompts) - 1) else None
        reply, m = session.ask(p, model_override=m_ov)
        print(
            f"  [T{m.turn}] model={m.model} in={m.total_input_tokens} cached={m.total_cached_tokens} "
            f"uncached={m.uncached_input_tokens} out={m.total_output_tokens} "
            f"hit={m.cache_hit_ratio*100:.2f}% eff_cost={m.effective_input_cost_ratio*100:.2f}% "
            f"save={m.input_cost_savings_pct:.2f}% ({m.latency_ms:.0f} ms)"
        )
        print(f"       reply: {reply[:140]}")
        if i == 0:
            time.sleep(1.0)

    rep = session.summary()
    rep["timestamp_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    if out_json:
        Path(out_json).parent.mkdir(parents=True, exist_ok=True)
        Path(out_json).write_text(json.dumps(rep, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"REPORT_SAVED: {out_json}")

    warm = rep["warm_turns_only"]
    print(
        f"SUMMARY_ALL:  in={rep['all_turns']['total_input_tokens']} cached={rep['all_turns']['total_cached_tokens']} "
        f"hit={rep['all_turns']['cache_hit_ratio']*100:.2f}% eff_cost={rep['all_turns']['effective_input_cost_ratio']*100:.2f}% "
        f"save={rep['all_turns']['input_cost_savings_pct']:.2f}%"
    )
    print(
        f"SUMMARY_WARM: in={warm['total_input_tokens']} cached={warm['total_cached_tokens']} "
        f"hit={warm['cache_hit_ratio']*100:.2f}% eff_cost={warm['effective_input_cost_ratio']*100:.2f}% "
        f"save={warm['input_cost_savings_pct']:.2f}%"
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Gemini Interactions API 95% Implicit-Caching Bridge & Verifier")
    ap.add_argument("--verify", action="store_true", help="Run live multi-turn cache verification")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--second-model", default=None, help="Optional model mix for the final stateful turn")
    ap.add_argument("--prefix", type=Path, default=None)
    ap.add_argument("--turns", type=int, default=4)
    ap.add_argument("--out-json", type=Path, default=None)
    args = ap.parse_args()
    if args.verify:
        return run_verify_benchmark(
            model=args.model,
            second_model=args.second_model,
            prefix_path=args.prefix,
            out_json=args.out_json,
            turns=args.turns,
        )
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
