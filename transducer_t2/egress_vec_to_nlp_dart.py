"""Part 2b: Bifurcated Egress (Part 1 Y_out + Exact MVM Sideband -> Dart Graphic &/or SLM Prose)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from schema_t2 import build_dart_scene_spec, canonical_json_bytes, sha256_hex, validate_no_raw_payload, McpControlEnvelope

DART_RENDERER_SCRIPT = os.path.join(os.path.dirname(__file__), "dart_scene_renderer.dart")


def _unpack_sideband_compat(sideband: Dict[str, Any]) -> Dict[str, Any]:
    if sideband.get("sideband_fmt") == "compact_v1":
        nums: Dict[str, Any] = {}
        for i, raw_s in enumerate(sideband.get("n", [])):
            val: Any = float(raw_s) if ("." in raw_s or "e" in raw_s.lower()) else int(raw_s)
            nums[f"@n{i}"] = {"raw": raw_s, "value": val}
        jblocks: Dict[str, Any] = {f"@j{i}": v for i, v in enumerate(sideband.get("j", []))}
        return {
            "schema_ver": sideband["schema_ver"],
            "trace_id": sideband["trace_id"],
            "scrubbed_template": sideband["t"],
            "exact_literals": {"numbers": nums, "json_blocks": jblocks},
            "sideband_fmt": "compact_v1",
        }
    return sideband


def load_verified_mvm_sideband(envelope: McpControlEnvelope) -> Tuple[Dict[str, Any], Any]:
    mvm_desc = next(s for s in envelope.slabs if s.lane == "mvm_exact_fp64")
    if not mvm_desc.sideband_path or not os.path.exists(mvm_desc.sideband_path):
        raise FileNotFoundError(f"SIDEBAND_MISSING: {mvm_desc.sideband_path}")
    raw = open(mvm_desc.sideband_path, "rb").read()
    if sha256_hex(raw) != mvm_desc.sideband_sha256:
        raise ValueError("SIDEBAND_SHA256_MISMATCH")
    return _unpack_sideband_compat(json.loads(raw.decode("utf-8"))), mvm_desc


def render_dart_graphic(
    envelope: McpControlEnvelope,
    title: str,
    series: List[Dict[str, Any]],
    out_dir: str,
    chart_type: str = "bar",
    dart_bin: Optional[str] = None,
) -> Dict[str, Any]:
    validate_no_raw_payload(envelope.to_dict())
    sideband, mvm_desc = load_verified_mvm_sideband(envelope)
    scene_spec = build_dart_scene_spec(
        title=title,
        series=series,
        exact_literals=sideband["exact_literals"],
        source_slab=mvm_desc,
        chart_type=chart_type,  # type: ignore[arg-type]
    )
    os.makedirs(out_dir, exist_ok=True)
    spec_path = os.path.join(out_dir, f"{envelope.trace_id}_scene_spec.json")
    html_path = os.path.join(out_dir, f"{envelope.trace_id}_dart_view.html")
    with open(spec_path, "wb") as f:
        f.write(canonical_json_bytes(scene_spec))

    exe = dart_bin or shutil.which("dart") or r"C:\tools\dart-sdk\bin\dart.EXE"
    proc = subprocess.run(
        [exe, "run", DART_RENDERER_SCRIPT, spec_path, html_path],
        stdin=subprocess.DEVNULL,
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"DART_RENDER_FAILED rc={proc.returncode} stderr={proc.stderr.strip()}")
    report = json.loads(proc.stdout.strip().splitlines()[-1])
    report["scene_spec_path"] = spec_path
    return report


def verbalize_with_exact_reinjection(
    template: str,
    exact_literals: Dict[str, Any],
    use_ollama_url: Optional[str] = None,
    ollama_model: str = "polydim-comms-slm:latest",
    timeout_s: float = 60.0,
    keep_alive: str = "10m",
) -> Dict[str, Any]:
    """
    Prose egress with MANDATORY literal reinjection: numbers/JSON never get regenerated
    by neural softmax — they are substituted back verbatim from the MVM sideband.
    """
    import time as _time
    text = template
    ollama_ms = 0.0
    eval_count = 0
    eval_duration_ms = 0.0
    dropped_keys: List[str] = []
    raw_candidate = ""
    if use_ollama_url:
        t0 = _time.perf_counter()
        try:
            payload = json.dumps({
                "model": ollama_model,
                "prompt": (
                    "Reescribe en una oración clara en español conservando EXACTAMENTE todos los "
                    f"marcadores (@n..., @j..., <MVM_...>) sin modificarlos:\n{template}"
                ),
                "stream": False,
                "keep_alive": keep_alive,
                "options": {"temperature": 0.0, "num_predict": 96},
            }).encode("utf-8")
            req = urllib.request.Request(
                f"{use_ollama_url.rstrip('/')}/api/generate",
                data=payload,
                headers={"Content-Type": "application/json"},
            )
            from talos_tap._security import read_bounded_bytes, safe_http_open

            with safe_http_open(req, timeout=timeout_s, allow_redirects=False, respect_env_proxy_for_external=True) as resp:
                data = json.loads(read_bounded_bytes(resp, max_bytes=4 * 1024 * 1024).decode("utf-8"))
                raw_candidate = (data.get("response") or "").strip()
                eval_count = int(data.get("eval_count") or 0)
                eval_duration_ms = round((data.get("eval_duration") or 0) / 1e6, 3)
                import re as _re_chk
                expected_keys = list(exact_literals["numbers"].keys()) + list(exact_literals["json_blocks"].keys())
                dropped_keys = [k for k in expected_keys if not _re_chk.search(_re_chk.escape(k) + r"(?!\d)", raw_candidate)]
                if raw_candidate and not dropped_keys:
                    text = raw_candidate
                    source = f"ollama:{ollama_model}"
                else:
                    source = "template_fallback_placeholder_dropped"
        except Exception as e:
            source = f"template_fallback:{type(e).__name__}"
        ollama_ms = round((_time.perf_counter() - t0) * 1000.0, 3)
    else:
        source = "deterministic_template_only"

    # Single-pass literal MVM reinjection (prevents @n1 matching prefix of @n10; 0 hallucination)
    import re as _re
    repl_map: Dict[str, str] = {}
    for k, v in exact_literals["numbers"].items():
        repl_map[k] = str(v["raw"])
    for k, v in exact_literals["json_blocks"].items():
        repl_map[k] = json.dumps(v, ensure_ascii=False)
    if repl_map:
        rx = _re.compile("|".join(_re.escape(k) for k in sorted(repl_map.keys(), key=len, reverse=True)))
        text = rx.sub(lambda m: repl_map[m.group(0)], text)
    return {
        "prose": text,
        "source": source,
        "ollama_ms": ollama_ms,
        "eval_count": eval_count,
        "eval_duration_ms": eval_duration_ms,
        "dropped_keys": dropped_keys,
        "raw_candidate_len": len(raw_candidate),
    }
