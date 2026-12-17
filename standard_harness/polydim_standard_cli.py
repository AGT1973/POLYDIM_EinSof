#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CLI Unificado POLYDIM Standard-Format & Universal Harness
=========================================================
Uso:
  python -m standard_harness.polydim_standard_cli audit-safetensors <path>
  python -m standard_harness.polydim_standard_cli audit-gguf <path.gguf>
  python -m standard_harness.polydim_standard_cli generate-configs --out <dir> --model <model>
  python -m standard_harness.polydim_standard_cli serve --port 11435 --backend http://127.0.0.1:11434
  python -m standard_harness.polydim_standard_cli doctor
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from .harness_config_generator import SUPPORTED_HARNESSES, generate_all_harness_configs
from .standard_model_packager import (
    audit_gguf_standard,
    audit_safetensors_standard,
    merge_peft_safetensors_dir,
)
from .universal_harness_gateway import GatewayConfig, UniversalHarnessGateway


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="polydim-standard",
        description="POLYDIM Standard-Format (safetensors/GGUF) & 16+ Harness CLI (Zero Custom Loaders)",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_st = sub.add_parser("audit-safetensors", help="Audita un .safetensors o directorio HF para trust_remote_code=False")
    p_st.add_argument("path")

    p_gg = sub.add_parser("audit-gguf", help="Audita un archivo .gguf binario para compatibilidad llama.cpp/Ollama")
    p_gg.add_argument("path")
    p_gg.add_argument("--allow-missing-template", action="store_true")

    p_gen = sub.add_parser("generate-configs", help="Genera configuraciones drop-in para los 16 harnesses estándar")
    p_gen.add_argument("--out", default=str(Path(__file__).resolve().parent / "configs"))
    p_gen.add_argument("--gateway-url", default="http://127.0.0.1:11435")
    p_gen.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    p_gen.add_argument("--model", default="einsof-qwen-comm-slm:latest")

    p_srv = sub.add_parser("serve", help="Inicia el Gateway Universal OpenAI + Anthropic + Ollama")
    p_srv.add_argument("--host", default="127.0.0.1")
    p_srv.add_argument("--port", type=int, default=11435)
    p_srv.add_argument("--backend", default="http://127.0.0.1:11434")
    p_srv.add_argument("--backend-type", choices=("auto", "ollama", "openai"), default="auto")
    p_srv.add_argument("--default-model", default="einsof-qwen-comm-slm:latest")
    p_srv.add_argument("--api-key", default="")
    p_srv.add_argument(
        "--allow-unauthenticated-lan",
        action="store_true",
        help="Permite exponer en red no-loopback sin --api-key (no recomendado).",
    )

    p_doc = sub.add_parser("doctor", help="Diagnóstico en silicio del backend estándar local y modelos disponibles")
    p_doc.add_argument("--backend", default="http://127.0.0.1:11434")

    p_mrg = sub.add_parser("merge-peft", help="Fusiona base HF + adaptador PEFT en safetensors estándar (trust_remote_code=False)")
    p_mrg.add_argument("--base", required=True, help="Directorio del modelo base HF (safetensors + config.json)")
    p_mrg.add_argument("--adapter", required=True, help="Directorio del adaptador PEFT (adapter_config.json + adapter_model.safetensors)")
    p_mrg.add_argument("--out", required=True, help="Directorio de salida estándar")
    p_mrg.add_argument("--dtype", choices=("F32", "F16", "BF16", "F64"), default="F32")
    p_mrg.add_argument("--no-stiefel", action="store_true")

    args = parser.parse_args(argv)

    if args.cmd == "merge-peft":
        cert = merge_peft_safetensors_dir(
            base_dir=args.base,
            adapter_dir=args.adapter,
            out_dir=args.out,
            apply_stiefel_retraction=not args.no_stiefel,
            storage_dtype=args.dtype,
        )
        print(json.dumps(cert, indent=2, ensure_ascii=False))
        return 0 if cert["status"] == "CERTIFIED_STANDARD_SAFETENSORS" else 1

    if args.cmd == "audit-safetensors":
        res = audit_safetensors_standard(args.path)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res["standard_compliant"] else 1

    if args.cmd == "audit-gguf":
        res = audit_gguf_standard(args.path, require_chat_template=not args.allow_missing_template)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res["standard_compliant"] else 1

    if args.cmd == "generate-configs":
        gen = generate_all_harness_configs(
            output_dir=args.out,
            gateway_base_url=args.gateway_url,
            ollama_base_url=args.ollama_url,
            model_id=args.model,
        )
        print(json.dumps({"status": "OK", "harnesses_count": len(gen), "output_dir": args.out, "harnesses": list(gen.keys())}, indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "serve":
        is_loopback = args.host.strip().lower() in ("127.0.0.1", "localhost", "::1")
        if not is_loopback and not args.api_key.strip() and not args.allow_unauthenticated_lan:
            print(
                "[ERROR] Rehusado bind no-loopback "
                f"(--host {args.host}) sin --api-key. Usa --host 127.0.0.1 o provee --api-key <TOKEN>.",
                file=sys.stderr,
            )
            return 2
        if not is_loopback and not args.api_key.strip() and args.allow_unauthenticated_lan:
            print(
                f"[WARN] Gateway expuesto en {args.host}:{args.port} SIN autenticacion (--allow-unauthenticated-lan).",
                file=sys.stderr,
            )
        gw = UniversalHarnessGateway(
            GatewayConfig(
                host=args.host,
                port=args.port,
                backend_url=args.backend,
                backend_type=args.backend_type,
                default_model=args.default_model,
                api_key=args.api_key,
            )
        )
        print(f"[POLYDIM-STANDARD] Gateway http://{args.host}:{args.port} -> {args.backend} (0 custom loaders)", flush=True)
        gw.start(blocking=True)
        return 0

    if args.cmd == "doctor":
        gw = UniversalHarnessGateway(GatewayConfig(backend_url=args.backend))
        models = gw.list_backend_models()
        report = {
            "status": "OK" if models else "DEGRADED_NO_BACKEND",
            "backend_url": args.backend,
            "models_detected": len(models),
            "sample_models": models[:10],
            "supported_harnesses_count": len(SUPPORTED_HARNESSES),
            "supported_harnesses": list(SUPPORTED_HARNESSES),
            "custom_loader_required": False,
        }
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0 if models else 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
