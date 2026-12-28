#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
abbel_mathesis_bridge.py — Puente Bidireccional ABBEL (UC Berkeley) <-> Mathesis / KAG
=======================================================================================
Implementa las entradas y salidas explícitas entre:
  - Patrón ABBEL (Acting through Belief Bottlenecks Expressed in Language, UC Berkeley/BAIR):
    estado de creencia compacto (prior_belief + observation -> posterior_belief).
  - Núcleo continuo Mathesis (variedad de Stiefel S^{D-1}, `mathesis_run` AVX+FMA3,
    `PmtpSeqlockBuffer` zero-copy) y KAG/GraphRAG en PostgreSQL 16.

Entrada (ABBEL -> Mathesis):
  `abbel_belief_to_mathesis(prior_belief, observation, ...)`:
    Proyecta la creencia previa y la nueva observación a S^{1535}, ejecuta síntesis
    dialéctica de Lyapunov (`mathesis_run`) en código máquina AVX+FMA3 y publica el
    tensor resultante en `PmtpSeqlockBuffer` (zero-copy SHM).

Salida (Mathesis -> ABBEL):
  `mathesis_to_abbel_posterior(conn, posterior_vec, ...)`:
    Verifica ortonormalidad/esfericidad (defecto <= 1e-15), enruta el estado continuo
    por Comunidad -> Nodos -> Aristas causales KAG en `polydim_vec_db`, y colapsa un
    cuello de botella de creencia posterior auditado, compacto y trazable.
"""

from __future__ import annotations

import json
import math
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from kag_graphrag_latent_enricher import (
    MATHESIS_NATIVE_ACTIVE,
    _exact_unit_retract,
    mathesis_norm,
    mathesis_run,
    text_to_locality_stiefel,
)
from hybrid_bm25_rrf import kag_graph_latent_search

try:
    from mathesis2python import mathesis_publish_seqlock, mathesis_read_seqlock
    from pmtp.pmtp_seqlock_abi import PmtpSeqlockBuffer as _SeqlockProbe  # noqa: F401

    SEQLOCK_AVAILABLE = True
except Exception:
    SEQLOCK_AVAILABLE = False


_ACTIVE_SHM_SLABS: Dict[str, Any] = {}


def abbel_belief_to_mathesis(
    prior_belief_text: str,
    observation_text: str,
    prior_vec: Optional[Sequence[float]] = None,
    alpha: float = 0.68,
    gamma: float = 0.32,
    dim: int = 1536,
    slab_tag: Optional[str] = "abbel_belief_state",
    publish_shm: bool = False,
) -> Dict[str, Any]:
    """
    ENTRADA ABBEL -> MATHESIS:
    Convierte un ciclo de actualización de creencia ABBEL (prior + nueva observación)
    en un estado continuo contraído en S^{D-1} vía `mathesis_run` (AVX+FMA3).
    """
    if not (math.isfinite(alpha) and math.isfinite(gamma) and alpha >= 0.0 and gamma >= 0.0 and (alpha + gamma) > 0.0):
        raise ValueError(f"alpha y gamma deben ser finitos >= 0 con alpha+gamma > 0 (recibido alpha={alpha}, gamma={gamma}).")

    if prior_vec is not None:
        v_prior, _ = _exact_unit_retract(np.asarray(prior_vec, dtype=np.float64))
    else:
        v_prior, _ = text_to_locality_stiefel(prior_belief_text, dim=dim)

    v_obs, _ = text_to_locality_stiefel(observation_text, dim=dim)
    v_post_raw = mathesis_run(v_prior, v_obs, alpha=alpha, gamma=gamma)
    v_post, defect = _exact_unit_retract(v_post_raw)

    shm_published = False
    if publish_shm:
        if not slab_tag:
            raise ValueError("publish_shm=True requiere `slab_tag` no vacío.")
        if not SEQLOCK_AVAILABLE:
            raise RuntimeError("publish_shm=True solicitado pero PmtpSeqlockBuffer no está disponible.")
        prev = _ACTIVE_SHM_SLABS.pop(slab_tag, None)
        if prev is not None and hasattr(prev, "close"):
            prev.close()
        buf = mathesis_publish_seqlock(slab_tag, v_post, is_immutable=False)
        if buf is None:
            raise RuntimeError(f"Falló publicación Seqlock SHM para slab_tag={slab_tag!r}.")
        # Mantener vivo el descriptor mmap en Windows mientras exista el slab activo
        _ACTIVE_SHM_SLABS[slab_tag] = buf
        shm_published = True

    return {
        "direction": "ABBEL_TO_MATHESIS",
        "dim": int(v_post.shape[0]),
        "stiefel_defect": defect,
        "mathesis_native_active": MATHESIS_NATIVE_ACTIVE,
        "shm_published": shm_published,
        "slab_tag": slab_tag if shm_published else None,
        "posterior_vec": v_post,
    }


def mathesis_to_abbel_posterior(
    conn: Any,
    posterior_vec: Optional[Sequence[float]] = None,
    query_hint: str = "",
    slab_tag: Optional[str] = None,
    dim: int = 1536,
    top_k: int = 5,
    hops: int = 2,
    min_rrf_score: float = 0.015,
    max_belief_chars: int = 1200,
) -> Dict[str, Any]:
    """
    SALIDA MATHESIS -> ABBEL:
    Lee el estado latente desde tensor o `PmtpSeqlockBuffer`, verifica la invariante
    esférica S^{D-1} (<= 1e-15), navega Comunidad -> Nodos -> Aristas KAG en PG16 y
    devuelve un estado de creencia posterior compacto, trazable y auditable.
    """
    if posterior_vec is None and slab_tag and SEQLOCK_AVAILABLE:
        posterior_vec = mathesis_read_seqlock(slab_tag, dimension=dim, zerocopy=False)
    if posterior_vec is None:
        raise ValueError("Se requiere `posterior_vec` o un `slab_tag` válido en PmtpSeqlockBuffer.")

    raw_arr = np.asarray(posterior_vec, dtype=np.float64).ravel()
    if raw_arr.size == 0 or not np.all(np.isfinite(raw_arr)):
        raise ValueError("posterior_vec de entrada vacío o no finito (rechazado antes de retraer).")
    raw_norm = mathesis_norm(raw_arr)
    raw_defect = abs(raw_norm - 1.0)
    if raw_defect > 1e-12:
        raise ValueError(
            f"Violación de invariante Stiefel en INPUT Mathesis->ABBEL: norm={raw_norm:.12g}, defect={raw_defect:.3e} (> 1e-12)."
        )

    v_post, defect = _exact_unit_retract(raw_arr)
    if defect > 1e-15:
        raise RuntimeError(f"Violación de invariante Stiefel post-retracción: defect={defect:.3e}")

    kag_out = kag_graph_latent_search(
        conn=conn,
        query_text=query_hint,
        query_vec=v_post,
        top_k=top_k,
        hops=hops,
        min_rrf_score=min_rrf_score,
    )

    if kag_out["abstained"] or not kag_out["nodes"]:
        belief_summary = "ABSTENCION_KAG: Ninguna evidencia supera la compuerta de certeza RRF/coseno."
    else:
        bullets: List[str] = []
        for idx, node in enumerate(kag_out["nodes"][:3], start=1):
            bullets.append(f"[{idx}] {node['title']} ({node['domain']}, RRF={node['rrf_score']:.4f})")
        for edge in kag_out["causal_paths"][:3]:
            bullets.append(
                f"ARISTA {edge['relation_type']}: {edge['source_name']} -> {edge['target_name']} (w={edge['weight']:.2f})"
            )
        belief_summary = " | ".join(bullets)[:max_belief_chars]

    return {
        "direction": "MATHESIS_TO_ABBEL",
        "stiefel_defect": defect,
        "abstained": kag_out["abstained"],
        "communities_routed": kag_out["communities"],
        "supporting_nodes": [
            {
                "node_id": n["id"],
                "ref": n["ref"],
                "title": n["title"],
                "rrf_score": n["rrf_score"],
                "cosine_similarity": n["cosine_similarity"],
                "bm25_score": n["bm25_score"],
            }
            for n in kag_out["nodes"]
        ],
        "causal_trace": kag_out["causal_paths"],
        "posterior_belief_summary": belief_summary,
        "backend": kag_out["backend"],
    }


if __name__ == "__main__":
    import psycopg2

    conn = psycopg2.connect(
        host=os.environ.get("PGHOST", "127.0.0.1"),
        port=int(os.environ.get("PGPORT", "5432")),
        dbname=os.environ.get("PGDATABASE", "polydim_vec_db"),
        user=os.environ.get("PGUSER", "postgres"),
        password=os.environ.get("PGPASSWORD"),
    )
    try:
        in_state = abbel_belief_to_mathesis(
            prior_belief_text="El sistema requiere retracción Stiefel y verificación Control X.",
            observation_text="Lindblad TREX invierte ruido QPU con invariancia en variedad S^{D-1}.",
            publish_shm=False,
        )
        out_state = mathesis_to_abbel_posterior(
            conn,
            posterior_vec=in_state["posterior_vec"],
            query_hint="Stiefel Lindblad TREX",
            top_k=3,
            hops=2,
        )
        out_state["input_dim"] = in_state["dim"]
        out_state["input_stiefel_defect"] = in_state["stiefel_defect"]
        print(json.dumps(out_state, ensure_ascii=False, indent=2))
    finally:
        conn.close()
