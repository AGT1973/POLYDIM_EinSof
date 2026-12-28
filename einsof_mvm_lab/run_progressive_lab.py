#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CLI Runner for EINSOF-II + MVM Progressive Benchmark Lab (L1 -> L5)
===================================================================
Executes progressive silicon tests against ALADIN/Ollama, generates a
standalone JSON + HTML telemetry dashboard, and persists results in PG16.
"""

from __future__ import annotations

import argparse
import datetime
import html as _html
import json
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List

LAB_DIR = Path(__file__).resolve().parent
RESULTS_DIR = LAB_DIR / "results"
WORK_DIR = RESULTS_DIR / "mathesis_bins"

from progressive_tasks import (
    TaskResult,
    run_l1_atomic,
    run_l2_sequential,
    run_l3_parallel_swarm,
    run_l4_self_healing,
    run_l5_end_to_end_ab,
)
from swarm_engine import EinsofMvmSwarmEngine


def render_html_dashboard(summary: Dict[str, Any], out_path: Path) -> None:
    rows_html = []
    for r in summary["results"]:
        badge = (
            '<span style="background:#16a34a;color:#fff;padding:2px 8px;border-radius:999px;font-weight:700">PASS</span>'
            if r["passed"]
            else '<span style="background:#dc2626;color:#fff;padding:2px 8px;border-radius:999px;font-weight:700">FAIL</span>'
        )
        defect_str = f"{r['max_stiefel_defect']:.2e}" if r["max_stiefel_defect"] is not None else "—"
        mth_str = str(r["mathesis_exit_code"]) if r["mathesis_exit_code"] is not None else "—"
        rows_html.append(
            f"<tr>"
            f"<td><b>{_html.escape(str(r['level']))}</b></td>"
            f"<td><code>{_html.escape(str(r['task_id']))}</code><br><small style='color:#94a3b8'>{_html.escape(str(r['domain']))}</small></td>"
            f"<td>{badge}</td>"
            f"<td>{int(r['checks_passed'])}/{int(r['checks_total'])}</td>"
            f"<td>{int(r['total_tokens'])} <small style='color:#94a3b8'>({int(r['prompt_tokens'])}p/{int(r['completion_tokens'])}c)</small></td>"
            f"<td>{_html.escape(str(r['latency_ms']))} ms</td>"
            f"<td>{int(r['shm_slabs_used'])}</td>"
            f"<td><code>{_html.escape(defect_str)}</code></td>"
            f"<td><code>{_html.escape(mth_str)}</code></td>"
            f"<td><small>{_html.escape(', '.join(str(m) for m in r['models_used']))}</small></td>"
            f"</tr>"
        )

    html = f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<title>EINSOF-II + MVM Progressive Benchmark Lab</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; background:#0f172a; color:#e2e8f0; margin:24px; }}
  h1 {{ color:#38bdf8; margin-bottom:4px; }}
  .meta {{ color:#94a3b8; margin-bottom:20px; font-size:14px; }}
  .cards {{ display:flex; gap:14px; flex-wrap:wrap; margin-bottom:20px; }}
  .card {{ background:#1e293b; border:1px solid #334155; border-radius:10px; padding:14px 18px; min-width:160px; }}
  .card .val {{ font-size:24px; font-weight:700; color:#f8fafc; }}
  .card .lbl {{ font-size:12px; color:#94a3b8; text-transform:uppercase; }}
  table {{ width:100%; border-collapse:collapse; background:#1e293b; border-radius:10px; overflow:hidden; }}
  th, td {{ padding:10px 12px; border-bottom:1px solid #334155; text-align:left; font-size:13px; }}
  th {{ background:#0b1220; color:#38bdf8; }}
  code {{ background:#0b1220; padding:2px 5px; border-radius:4px; color:#fbbf24; }}
</style>
</head>
<body>
  <h1>EINSOF-II + MVM Swarm Progressive Benchmark Lab (L1 &rarr; L5)</h1>
  <div class="meta">Timestamp: {_html.escape(str(summary['timestamp']))} | Endpoint: <code>{_html.escape(str(summary['endpoint']))}</code> | Cost: <b>$0.00 USD</b></div>
  <div class="cards">
    <div class="card"><div class="lbl">Tasks Passed</div><div class="val">{summary['tasks_passed']} / {summary['tasks_total']}</div></div>
    <div class="card"><div class="lbl">Checks Passed</div><div class="val">{summary['checks_passed']} / {summary['checks_total']}</div></div>
    <div class="card"><div class="lbl">Total Tokens</div><div class="val">{summary['total_tokens']}</div></div>
    <div class="card"><div class="lbl">Ghost SHM Slabs</div><div class="val">{summary['total_shm_slabs']}</div></div>
    <div class="card"><div class="lbl">Wall Time</div><div class="val">{summary['total_latency_ms']} ms</div></div>
  </div>
  <table>
    <thead>
      <tr>
        <th>Nivel</th><th>Tarea / Dominio</th><th>Estado</th><th>Checks</th>
        <th>Tokens</th><th>Latencia</th><th>SHM</th><th>Defecto Stiefel</th><th>Mathesis RC</th><th>Modelos</th>
      </tr>
    </thead>
    <tbody>
      {''.join(rows_html)}
    </tbody>
  </table>
</body>
</html>
"""
    out_path.write_text(html, encoding="utf-8")


def persist_to_pg16(summary: Dict[str, Any]) -> bool:
    payload_obj = {
        "timestamp": summary["timestamp"],
        "endpoint": summary["endpoint"],
        "tasks_passed": summary["tasks_passed"],
        "tasks_total": summary["tasks_total"],
        "checks_passed": summary["checks_passed"],
        "checks_total": summary["checks_total"],
        "total_tokens": summary["total_tokens"],
        "total_shm_slabs": summary["total_shm_slabs"],
        "total_latency_ms": summary["total_latency_ms"],
        "json_path": summary["json_path"],
        "html_path": summary["html_path"],
    }
    payload_json = json.dumps(payload_obj, ensure_ascii=False)
    try:
        import psycopg  # type: ignore
        with psycopg.connect("dbname=polydim_active_db user=postgres host=127.0.0.1 port=5432", connect_timeout=5) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO active_vault (category, key_name, value) VALUES (%s, %s, %s) "
                    "ON CONFLICT (category, key_name) DO UPDATE SET value = EXCLUDED.value, updated_at = NOW();",
                    ("benchmarks", "EINSOF_MVM_LAB_LATEST_RUN", payload_json),
                )
            conn.commit()
        return True
    except ImportError:
        sql = (
            "INSERT INTO active_vault (category, key_name, value) "
            "VALUES ('benchmarks', 'EINSOF_MVM_LAB_LATEST_RUN', :'payload') "
            "ON CONFLICT (category, key_name) DO UPDATE SET value = EXCLUDED.value, updated_at = NOW();\n"
        )
        proc = subprocess.run(
            ["psql", "-U", "postgres", "-d", "polydim_active_db", "-v", f"payload={payload_json}"],
            input=sql,
            capture_output=True,
            text=True,
            timeout=15,
        )
        return proc.returncode == 0
    except Exception:
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="EINSOF-II + MVM Progressive Benchmark Lab (L1-L5)")
    parser.add_argument("--levels", default="L1,L2,L3,L4,L5", help="Comma-separated levels to run")
    parser.add_argument("--no-ab", action="store_true", help="Skip L5 Arm B 1D monolith baseline")
    parser.add_argument("--persist-pg16", action="store_true", help="Persist run summary to PostgreSQL 16")
    args = parser.parse_args()

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    levels = [x.strip().upper() for x in args.levels.split(",") if x.strip()]

    t_start = time.perf_counter()
    engine = EinsofMvmSwarmEngine()
    all_results: List[TaskResult] = []
    try:
        if "L1" in levels:
            all_results.extend(run_l1_atomic(engine))
        if "L2" in levels:
            all_results.extend(run_l2_sequential(engine, work_dir=WORK_DIR))
        if "L3" in levels:
            all_results.extend(run_l3_parallel_swarm(engine, work_dir=WORK_DIR))
        if "L4" in levels:
            all_results.extend(run_l4_self_healing(engine, max_rounds=3))
        if "L5" in levels:
            all_results.extend(run_l5_end_to_end_ab(engine, work_dir=WORK_DIR, run_ab=not args.no_ab))
    finally:
        engine.close()

    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    json_path = RESULTS_DIR / f"lab_run_{ts}.json"
    html_path = RESULTS_DIR / "einsof_mvm_dashboard.html"

    summary: Dict[str, Any] = {
        "timestamp": datetime.datetime.now().isoformat(timespec="seconds"),
        "endpoint": engine.client.active_endpoint,
        "roster": engine.roster,
        "tasks_passed": sum(1 for r in all_results if r.passed),
        "tasks_total": len(all_results),
        "checks_passed": sum(r.checks_passed for r in all_results),
        "checks_total": sum(r.checks_total for r in all_results),
        "total_tokens": sum(r.total_tokens for r in all_results),
        "total_shm_slabs": sum(r.shm_slabs_used for r in all_results),
        "total_latency_ms": round((time.perf_counter() - t_start) * 1000.0, 2),
        "json_path": str(json_path),
        "html_path": str(html_path),
        "results": [asdict(r) for r in all_results],
    }

    json_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    render_html_dashboard(summary, html_path)

    pg_ok = persist_to_pg16(summary) if args.persist_pg16 else None

    print(f"=== EINSOF-II + MVM PROGRESSIVE LAB ({summary['endpoint']}) ===")
    for r in all_results:
        status = "PASS" if r.passed else "FAIL"
        defect = f"{r.max_stiefel_defect:.2e}" if r.max_stiefel_defect is not None else "-"
        print(
            f"[{status}] {r.level} | {r.task_id:<36} | checks={r.checks_passed}/{r.checks_total} "
            f"| tok={r.total_tokens:<4} | ms={r.latency_ms:<8} | shm={r.shm_slabs_used} | stiefel={defect} | mth={r.mathesis_exit_code}"
        )
    print(
        f"TOTAL: tasks={summary['tasks_passed']}/{summary['tasks_total']} | "
        f"checks={summary['checks_passed']}/{summary['checks_total']} | "
        f"tokens={summary['total_tokens']} | shm_slabs={summary['total_shm_slabs']} | "
        f"wall_ms={summary['total_latency_ms']} | pg16={pg_ok}"
    )
    print(f"JSON: {json_path}")
    print(f"HTML: {html_path}")
    return 0 if summary["tasks_passed"] == summary["tasks_total"] else 1


if __name__ == "__main__":
    sys.exit(main())
