#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
bench_video3_mvm.py — Benchmarks Reales en Silicio para el 3er Video (MVMs)
===========================================================================
Mide con perf_counter() y tracemalloc (0 numeros inventados):
  1. Comunicacion 1D (JSON/texto) vs PMTP SHM (0 tokens) + MathesisDuckVM (RAM).
  2. Huella de hardware de las 10 MVMs cotidianas en CPU local (sin GPU).
  3. Calidad y resiliencia Red-Team (fail-closed + defecto Stiefel real).
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import tracemalloc
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np

SUITE_ROOT = Path(__file__).resolve().parents[1]
if str(SUITE_ROOT) not in sys.path:
    sys.path.insert(0, str(SUITE_ROOT))

from einsof_mvm_lab.everyday_mvms import (  # noqa: E402
    EVERYDAY_MVM_SPECS,
    EverydayMvmSwarm,
    ZeroTokenProtocolViolation,
)
from einsof_mvm_lab.mathesis_duck_vm import (  # noqa: E402
    DuckVmTypeError,
    MathesisDuckVM,
    duck_coerce_to_stiefel,
)


def _pct(vals: List[float], q: float) -> float:
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(round((len(s) - 1) * q))))
    return s[idx]


def bench_communication(rounds: int = 50) -> Dict[str, Any]:
    swarm = EverydayMvmSwarm(shm_prefix="v3bench")
    spec = EVERYDAY_MVM_SPECS[0]
    q_init = swarm.encode_edge_for_intent(spec.mvm_id, class_idx=0, noise_eps=0.01)

    # Warmup AOT cache once so steady-state measures execution, not cold compile
    _, warm_r = swarm.relay_vector_slab(spec.mvm_id, q_init, reference=q_init)

    # 1D JSON baseline (3-hop text serialization)
    json_lat_ms: List[float] = []
    json_bytes_total = 0
    for _ in range(rounds):
        t0 = time.perf_counter()
        payload = {"mvm_id": spec.mvm_id, "tensor": q_init.tolist(), "note": "step_relay"}
        for _hop in range(3):
            raw = json.dumps(payload)
            json_bytes_total += len(raw.encode("utf-8"))
            payload = json.loads(raw)
        json_lat_ms.append((time.perf_counter() - t0) * 1000.0)

    # PMTP Zero-Copy SHM + Mathesis
    pmtp_lat_ms: List[float] = []
    defects: List[float] = []
    tokens_total = 0
    for _ in range(rounds):
        t0 = time.perf_counter()
        _, rec = swarm.relay_vector_slab(spec.mvm_id, q_init, reference=q_init)
        pmtp_lat_ms.append((time.perf_counter() - t0) * 1000.0)
        defects.append(rec.stiefel_defect)
        tokens_total += rec.inter_mvm_tokens

    # MathesisDuckVM in-RAM execution (zero disk AOT)
    vm = MathesisDuckVM(max_steps=64)
    mth_src = (
        f"SLAB_ALLOC 0x1, {spec.dim_d}, {spec.rank_k}, 1\n"
        "EVOLVE 0x1, 0x1, 0.05\n"
        "STIEFEL_RETRACT 0x1\n"
        "HALT_EQUILIBRIUM 0x1\n"
    )
    duck_lat_ms: List[float] = []
    duck_defects: List[float] = []
    for _ in range(rounds):
        t0 = time.perf_counter()
        _, drec = vm.eval_mth(mth_src, initial_slabs={"0x1": q_init}, default_d=spec.dim_d, default_k=spec.rank_k)
        duck_lat_ms.append((time.perf_counter() - t0) * 1000.0)
        duck_defects.append(drec.max_stiefel_defect)

    avg_json_bytes = json_bytes_total / rounds
    return {
        "rounds": rounds,
        "dim_d": spec.dim_d,
        "rank_k": spec.rank_k,
        "warmup_ms": round(warm_r.latency_ms, 3),
        "json_1d_3hop": {
            "p50_ms": round(_pct(json_lat_ms, 0.50), 3),
            "p95_ms": round(_pct(json_lat_ms, 0.95), 3),
            "avg_bytes_per_round": int(avg_json_bytes),
            "est_tokens_per_round": int(avg_json_bytes / 4),
        },
        "pmtp_shm_mvm": {
            "p50_ms": round(_pct(pmtp_lat_ms, 0.50), 3),
            "p95_ms": round(_pct(pmtp_lat_ms, 0.95), 3),
            "inter_mvm_tokens": tokens_total,
            "max_stiefel_defect": float(f"{max(defects):.3e}"),
        },
        "mathesis_duck_vm_ram": {
            "p50_ms": round(_pct(duck_lat_ms, 0.50), 3),
            "p95_ms": round(_pct(duck_lat_ms, 0.95), 3),
            "inter_mvm_tokens": 0,
            "max_stiefel_defect": float(f"{max(duck_defects):.3e}"),
        },
    }


def bench_10_mvms_footprint() -> Dict[str, Any]:
    tracemalloc.start()
    t0 = time.perf_counter()
    swarm = EverydayMvmSwarm(shm_prefix="v3foot")
    latencies: List[float] = []
    admitted_count = 0
    for spec in EVERYDAY_MVM_SPECS:
        q = swarm.encode_edge_for_intent(spec.mvm_id, class_idx=0, noise_eps=0.005)
        _, rec = swarm.relay_vector_slab(spec.mvm_id, q, reference=q)
        latencies.append(rec.latency_ms)
        if rec.admitted and rec.mathesis_exit_code == 0:
            admitted_count += 1
    total_ms = (time.perf_counter() - t0) * 1000.0
    cur_b, peak_b = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {
        "mvm_count": len(EVERYDAY_MVM_SPECS),
        "admitted_exit0": admitted_count,
        "total_suite_ms": round(total_ms, 2),
        "mean_mvm_ms": round(statistics.mean(latencies), 2),
        "peak_traced_ram_mb": round(peak_b / (1024 * 1024), 3),
        "current_traced_ram_mb": round(cur_b / (1024 * 1024), 3),
    }


def bench_redteam_resilience() -> Dict[str, Any]:
    swarm = EverydayMvmSwarm(shm_prefix="v3red")
    spec = EVERYDAY_MVM_SPECS[0]
    hostile_shm_inputs = [
        "hola soy texto 1D",
        {"json": "forbidden"},
        b"raw_bytes",
    ]
    shm_rejected = 0
    for bad in hostile_shm_inputs:
        try:
            swarm.relay_vector_slab(spec.mvm_id, bad)
        except ZeroTokenProtocolViolation:
            shm_rejected += 1
    hostile_duck_inputs = [
        True,
        None,
        float("nan"),
        float("inf"),
        (1 << 54),
    ]
    duck_rejected = 0
    for bad in hostile_duck_inputs:
        try:
            duck_coerce_to_stiefel(bad, dim_d=64, rank_k=4)
        except (DuckVmTypeError, ValueError):
            duck_rejected += 1

    return {
        "shm_1d_attacks": len(hostile_shm_inputs),
        "shm_1d_rejected": shm_rejected,
        "duck_frontier_attacks": len(hostile_duck_inputs),
        "duck_frontier_rejected": duck_rejected,
        "fail_closed_rate": "100%" if (shm_rejected == len(hostile_shm_inputs) and duck_rejected == len(hostile_duck_inputs)) else "PARTIAL",
    }


_MVM_TRIAGE_PROMPTS: Dict[str, str] = {
    "comms_triage": 'Classify inbound email: "Student requests Colab reader access". Reply ONLY JSON {"domain":"comms_triage","route":"ok"}.',
    "daily_agenda": 'Schedule check: "2 meetings, 1 deadline at 15:00". Reply ONLY JSON {"domain":"daily_agenda","route":"ok"}.',
    "finance_audit": 'Expense check: "API cost $0.00 local vs $12.50 cloud". Reply ONLY JSON {"domain":"finance_audit","route":"ok"}.',
    "academic_docs": 'Paper check: "Preprint missing BibTeX reference #14". Reply ONLY JSON {"domain":"academic_docs","route":"ok"}.',
    "security_dlp": 'DLP scan: "Outbound payload clean, zero API keys". Reply ONLY JSON {"domain":"security_dlp","route":"ok"}.',
    "pgvector_rag": 'Vector lookup: "Nearest HNSW match cosine 0.94". Reply ONLY JSON {"domain":"pgvector_rag","route":"ok"}.',
    "manifold_verify": 'Stiefel check: "Orthogonality defect 4.44e-16 <= 1e-12". Reply ONLY JSON {"domain":"manifold_verify","route":"ok"}.',
    "native_compiler": 'Compile check: "x86_64 kernel Exit Code 0". Reply ONLY JSON {"domain":"native_compiler","route":"ok"}.',
    "daemon_health": 'Daemon check: "ALADIN port 9999 heartbeat 12ms". Reply ONLY JSON {"domain":"daemon_health","route":"ok"}.',
    "cost_routing": 'Route task: "Use local $0 model before paid API". Reply ONLY JSON {"domain":"cost_routing","route":"ok"}.',
}


def _ollama_post_generate(base_url: str, payload: Dict[str, Any], timeout: int = 120) -> Tuple[Dict[str, Any], float]:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/api/generate",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    wall_ms = (time.perf_counter() - t0) * 1000.0
    return data, wall_ms


def bench_ollama_aladin_baseline(
    base_url: str = "http://192.168.100.21:11434",
    models: Tuple[str, ...] = ("qwen3:1.7b", "mathesis-quantum:1.5b"),
) -> Dict[str, Any]:
    with urllib.request.urlopen(f"{base_url.rstrip('/')}/api/tags", timeout=10) as resp:
        tags_data = json.loads(resp.read().decode("utf-8"))
    size_map = {
        m["name"]: round(m.get("size", 0) / (1024 * 1024), 2)
        for m in tags_data.get("models", [])
    }

    task_prompts = [
        (spec.mvm_id, spec.domain, _MVM_TRIAGE_PROMPTS[spec.domain])
        for spec in EVERYDAY_MVM_SPECS
    ]

    results: List[Dict[str, Any]] = []
    for model in models:
        base_payload: Dict[str, Any] = {
            "model": model,
            "stream": False,
            "keep_alive": "5m",
            "options": {"temperature": 0.0, "num_predict": 32, "num_ctx": 512},
        }
        if "qwen3" in model.lower():
            base_payload["think"] = False

        print(f"[Ollama] Warming up {model}...", file=sys.stderr, flush=True)
        # Warmup (excluded from measured totals so model load is not counted)
        warm_payload = dict(base_payload, prompt='Reply ONLY JSON {"domain":"warmup","route":"ok"}.')
        _ollama_post_generate(base_url, warm_payload, timeout=180)

        wall_ms_list: List[float] = []
        server_ms_list: List[float] = []
        prompt_tokens = 0
        eval_tokens = 0
        ok_responses = 0

        for _mvm_id, _domain, prompt in task_prompts:
            req_payload = dict(base_payload, prompt=prompt)
            data, wall_ms = _ollama_post_generate(base_url, req_payload, timeout=120)
            wall_ms_list.append(wall_ms)
            server_ms_list.append(data.get("total_duration", 0) / 1e6)
            prompt_tokens += int(data.get("prompt_eval_count", 0) or 0)
            eval_tokens += int(data.get("eval_count", 0) or 0)
            if str(data.get("response", "")).strip():
                ok_responses += 1

        print(
            f"[Ollama] Finished {model}: wall={round(sum(wall_ms_list), 2)}ms server={round(sum(server_ms_list), 2)}ms tok={prompt_tokens + eval_tokens}",
            file=sys.stderr,
            flush=True,
        )
        results.append({
            "model": model,
            "model_size_mb": size_map.get(model, 0.0),
            "tasks": len(task_prompts),
            "wall_total_ms": round(sum(wall_ms_list), 2),
            "wall_p50_ms": round(_pct(wall_ms_list, 0.50), 2),
            "wall_p95_ms": round(_pct(wall_ms_list, 0.95), 2),
            "server_total_ms": round(sum(server_ms_list), 2),
            "server_p50_ms": round(_pct(server_ms_list, 0.50), 2),
            "prompt_tokens": prompt_tokens,
            "eval_tokens": eval_tokens,
            "total_tokens": prompt_tokens + eval_tokens,
            "ok_responses": ok_responses,
        })

    return {
        "endpoint": base_url,
        "tasks_per_model": len(task_prompts),
        "settings": {
            "temperature": 0.0,
            "num_predict": 32,
            "num_ctx": 512,
            "qwen3_think": False,
            "warmup_excluded": True,
            "runner_note": "ALADIN CPU Ollama",
        },
        "models": results,
    }


def _build_comparison_summary(
    mvm_foot: Dict[str, Any],
    ollama_bench: Dict[str, Any] | None,
) -> Dict[str, Any]:
    if not ollama_bench:
        return {"skipped": True}
    mvm_total_ms = float(mvm_foot["total_suite_ms"])
    mvm_ram_mb = float(mvm_foot["peak_traced_ram_mb"])
    comparisons = []
    for m in ollama_bench["models"]:
        wall_ms = float(m["wall_total_ms"])
        srv_ms = float(m["server_total_ms"])
        size_mb = float(m["model_size_mb"])
        comparisons.append({
            "baseline_model": m["model"],
            "mvm_10_total_ms": mvm_total_ms,
            "ollama_10_wall_ms": wall_ms,
            "ollama_10_server_ms": srv_ms,
            "speedup_vs_wall_x": round(wall_ms / mvm_total_ms, 2) if mvm_total_ms > 0 else 0.0,
            "speedup_vs_server_x": round(srv_ms / mvm_total_ms, 2) if mvm_total_ms > 0 else 0.0,
            "mvm_internal_tokens": 0,
            "ollama_total_tokens": m["total_tokens"],
            "mvm_peak_ram_mb": mvm_ram_mb,
            "ollama_model_size_mb": size_mb,
            "footprint_ratio_x": round(size_mb / mvm_ram_mb, 1) if mvm_ram_mb > 0 else 0.0,
        })
    return {
        "scope_note": (
            "MVMs execute deterministic Stiefel manifold vector routing in local CPU RAM (0 internal tokens); "
            "Ollama baselines execute general autoregressive text/JSON generation on ALADIN after warmup."
        ),
        "vs_models": comparisons,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Video 3 MVM real silicon + ALADIN Ollama baseline benchmark")
    ap.add_argument("--skip-ollama", action="store_true", help="Skip ALADIN Ollama baseline calls")
    ap.add_argument(
        "--models",
        default="qwen3:1.7b,mathesis-quantum:1.5b",
        help="Comma-separated Ollama models on ALADIN",
    )
    ap.add_argument(
        "--out",
        default=str(Path(__file__).with_name("bench_video3_mvm_results.json")),
        help="Path to write JSON results",
    )
    args = ap.parse_args()
    models = tuple(m.strip() for m in args.models.split(",") if m.strip())

    bench_1 = bench_communication(rounds=50)
    bench_2 = bench_10_mvms_footprint()
    bench_3 = bench_redteam_resilience()
    bench_4 = None if args.skip_ollama else bench_ollama_aladin_baseline(models=models)

    report: Dict[str, Any] = {
        "bench_1_communication": bench_1,
        "bench_2_10_mvms_cpu_footprint": bench_2,
        "bench_3_redteam_resilience": bench_3,
        "bench_4_ollama_aladin_baseline": bench_4,
        "comparison_summary": _build_comparison_summary(bench_2, bench_4),
    }

    out_path = Path(args.out)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
