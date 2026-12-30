"""End-to-end Silicon Benchmark & Red-Team Verification for the 3-Part T2 Transducer."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time

import numpy as np

sys.path.insert(0, r"E:\PMTP")
sys.path.insert(0, r"E:\PMTP\transducer_t2")

from pmtp_shm_bus import PmtpShmBus  # noqa: E402
from egress_vec_to_nlp_dart import (  # noqa: E402
    DART_RENDERER_SCRIPT,
    load_verified_mvm_sideband,
    render_dart_graphic,
    verbalize_with_exact_reinjection,
)
from ingress_nlp_to_vec import (  # noqa: E402
    IngressTransducer2a,
    make_frozen_reference_r0,
    project_stiefel_fp64_with_gauge_pin,
)
from llm_vector_adapter import LlmVectorAdapterPart1, MicroTransformerReasoner  # noqa: E402
from schema_t2 import validate_no_raw_payload  # noqa: E402


def main() -> None:
    out_dir = r"E:\PMTP\transducer_t2\runs"
    os.makedirs(out_dir, exist_ok=True)
    bus = PmtpShmBus(prefix=f"pmtp_t2_{os.getpid()}", max_slabs=16, max_dim=4096)

    try:
        human_input = (
            'Analiza el presupuesto de nodos: latencia_ms=14.25, ahorro_pct=98.95, '
            'exacto={"nodos": 2, "defecto": 1e-15} y grafica resultados.'
        )

        # === PART 2a: NLP -> Dual-Lane Vectors -> PmtpShmBus ===
        ingress = IngressTransducer2a(bus=bus, sideband_dir=out_dir, d_latent=128, m_slots=4, k_stiefel=4)
        env_2a, m_2a = ingress.encode_and_publish(
            human_text=human_input,
            trace_id="t2_demo_001",
            slab_id_neural=1,
            slab_id_mvm=2,
        )
        validate_no_raw_payload(env_2a.to_dict())

        # === PART 1: Compare polar_wr (0 LoRA) vs cocom_lora on same real PmtpShmBus slab ===
        model_a = MicroTransformerReasoner(vocab_size=512, d_model=192, n_heads=6, n_layers=2)
        p1_polar = LlmVectorAdapterPart1(bus=bus, model=model_a, model_id="micro_a_192", d_bus=128, mode="polar_wr")
        env_out_polar, m_polar = p1_polar.run_from_envelope(
            env_2a, slab_id_out=3, latent_thought_steps=2, requested_kv_fingerprint="wrong_hash_0000"
        )

        p1_lora = LlmVectorAdapterPart1(bus=bus, model=model_a, model_id="micro_a_192", d_bus=128, mode="cocom_lora")
        env_out_lora, m_lora = p1_lora.run_from_envelope(
            env_2a, slab_id_out=4, latent_thought_steps=2, requested_kv_fingerprint=p1_lora.fingerprint
        )

        # === PART 2b: Dart Graphical Egress (0 LLM tokens) + Optional ALADIN Prose Egress ===
        dart_report = render_dart_graphic(
            envelope=env_out_polar,
            title="T2 Dual-Lane MVM Verification",
            series=[
                {"label": "Ingress 2a (ms)", "value": m_2a["ingress_ms"], "unit": "ms"},
                {"label": "Part 1 polar_wr (ms)", "value": m_polar["part1_ms"], "unit": "ms"},
                {"label": "Part 1 cocom_lora (ms)", "value": m_lora["part1_ms"], "unit": "ms"},
                {"label": "Ahorro ref (%)", "value": 98.95, "unit": "%"},
            ],
            out_dir=out_dir,
            chart_type="bar",
        )
        sideband, _ = load_verified_mvm_sideband(env_out_polar)
        prose_report = verbalize_with_exact_reinjection(
            template=sideband["scrubbed_template"],
            exact_literals=sideband["exact_literals"],
            use_ollama_url="http://192.168.100.21:11434",
            ollama_model="polydim-comms-slm:latest",
        )

        # === RED-TEAM TESTS (Bulldog) ===
        red_team = {}

        # RT1: Gauge O(k) invariance under random orthogonal rotation Q in O(k)
        rng = np.random.default_rng(42)
        q_rand, _ = np.linalg.qr(rng.standard_normal((4, 4)))
        r0 = make_frozen_reference_r0(128, 4)
        z_base, def_base, _ = project_stiefel_fp64_with_gauge_pin(r0 + 0.05 * rng.standard_normal((128, 4)), r0)
        z_rot, def_rot, _ = project_stiefel_fp64_with_gauge_pin(z_base @ q_rand, r0)
        red_team["rt1_gauge_ok_err"] = float(np.linalg.norm(z_base - z_rot, ord="fro"))
        red_team["rt1_pass"] = red_team["rt1_gauge_ok_err"] < 1e-12

        # RT2: Dart MUST reject raw latent vectors (fail-closed)
        bad_spec_path = os.path.join(out_dir, "rt2_bad_raw_latent.json")
        with open(bad_spec_path, "w", encoding="utf-8") as f:
            json.dump({"schema_ver": "pmtp.t2.v1", "kind": "typed_scene_spec", "latent_vector": [0.1, 0.2]}, f)
        dart_exe = shutil.which("dart") or r"C:\tools\dart-sdk\bin\dart.EXE"
        bad_proc = subprocess.run(
            [dart_exe, "run", DART_RENDERER_SCRIPT, bad_spec_path, os.path.join(out_dir, "rt2_never.html")],
            stdin=subprocess.DEVNULL,
            capture_output=True, text=True,
        )
        red_team["rt2_dart_reject_rc"] = bad_proc.returncode
        red_team["rt2_pass"] = (bad_proc.returncode == 2 and "RAW_LATENT_FORBIDDEN" in bad_proc.stderr)

        # RT3: MCP control plane MUST reject raw_text smuggling
        try:
            validate_no_raw_payload({"schema_ver": "pmtp.t2.v1", "raw_text": "smuggled", "slabs": []})
            red_team["rt3_pass"] = False
        except ValueError as e:
            red_team["rt3_pass"] = "MCP_CONTROL_PLANE_VIOLATION" in str(e)

        # RT4: KV fastpath guard rejects mismatched fingerprint, accepts exact match
        red_team["rt4_pass"] = (m_polar["kv_fastpath_allowed"] is False) and (m_lora["kv_fastpath_allowed"] is True)

        # RT5: FP64 Stiefel defect <= 1e-12
        red_team["rt5_pass"] = m_2a["stiefel_defect_fp64"] <= 1e-12 and def_base <= 1e-12 and def_rot <= 1e-12

        summary = {
            "part_2a_ingress": m_2a,
            "part_1_polar_wr": m_polar,
            "part_1_cocom_lora": m_lora,
            "part_2b_dart": dart_report,
            "part_2b_prose": prose_report,
            "red_team": red_team,
            "all_red_team_pass": all(v for k, v in red_team.items() if k.endswith("_pass")),
        }
        report_path = os.path.join(out_dir, "t2_benchmark_report.json")
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        if not summary["all_red_team_pass"]:
            sys.exit(1)
    finally:
        bus.cleanup()


if __name__ == "__main__":
    main()
