#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
test_bm25_kag_abbel_mathesis.py — Suite de Verificación Empírica + Control X Popperiano
=======================================================================================
Valida en silicio real contra `polydim_vec_db`:
  1. Selector dual consciente de hardware (`hybrid_bm25_rrf.py`):
     - Ruta Windows nativa (`windows_okapi_tsvector_rrf`) auto-activada y ejecutada en vivo.
     - Ruta Linux (`linux_pg_search_rrf`): generación SQL RRF exacta + rechazo fail-closed en Windows
       + activación automática cuando un perfil simulado Linux reporta extensión `pg_search`.
  2. Cobertura completa en `polydim_vec_db`:
     - Cero embeddings nulos en `polydim_v2027_vectors`, `polydim_v2027_graph_nodes` y `polydim_v2027_graph_communities`.
     - Defecto Stiefel <= 1e-15 en nodos y comunidades calculados con `mathesis_run` (AVX+FMA3).
  3. Navegación jerárquica KAG + GraphRAG:
     - Enrutamiento Comunidad -> Nodos -> Aristas causales multi-hop (`kag_graph_latent_search`).
  4. Puente bidireccional ABBEL (UC Berkeley) <-> Mathesis:
     - Entrada `abbel_belief_to_mathesis` -> `mathesis_run` / `PmtpSeqlockBuffer` -> Salida `mathesis_to_abbel_posterior`.
  5. Control X Popperiano (Falsación Negativa Obligatoria):
     - Consulta aleatoria inexistente / ruido gaussiano ortogonal DEBE disparar abstención (`abstained=True`).
     - Tensor corrupto con NaN o norma cero DEBE ser rechazado explícitamente (`ValueError`).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import psycopg2
import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
TOOLS_DIR = ROOT_DIR / "tools"
for p in (str(ROOT_DIR), str(TOOLS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from abbel_mathesis_bridge import abbel_belief_to_mathesis, mathesis_to_abbel_posterior
from hybrid_bm25_rrf import (
    build_pg_search_rrf_sql,
    compute_okapi_bm25_scores,
    detect_retrieval_hardware,
    hybrid_search_auto,
    kag_graph_latent_search,
    search_bm25_rrf_pg_search,
)
from kag_graphrag_latent_enricher import (
    compute_stiefel_karcher_centroid,
    kag_neighborhood_retract,
    mathesis_norm,
    text_to_locality_stiefel,
)


def _connect_vec_db():
    return psycopg2.connect(
        host=os.environ.get("PGHOST", "127.0.0.1"),
        port=int(os.environ.get("PGPORT", "5432")),
        dbname=os.environ.get("PGDATABASE", "polydim_vec_db"),
        user=os.environ.get("PGUSER", "postgres"),
        password=os.environ.get("PGPASSWORD", "123"),
    )


def test_01_hardware_aware_dual_bm25_selector():
    conn = _connect_vec_db()
    try:
        prof = detect_retrieval_hardware(conn)
        assert prof.has_pgvector is True
        assert prof.has_pg_search is False
        assert prof.selected_backend == "windows_okapi_tsvector_rrf"

        q = "Stiefel Lindblad TREX"
        qvec, qdef = text_to_locality_stiefel(q, dim=768)
        assert qdef <= 1e-15

        res = hybrid_search_auto(conn, q, query_vec=qvec, table_name="polydim_v2027_vectors", top_k=5)
        assert res["backend"] == "windows_okapi_tsvector_rrf"
        assert res["abstained"] is False
        assert res["count"] == 5
        assert res["results"][0]["rrf_score"] > 0.0

        # Fail-closed cuando se intenta forzar pg_search en PostgreSQL Windows sin esa extensión
        with pytest.raises(RuntimeError):
            search_bm25_rrf_pg_search(conn, q, query_vec=qvec)
    finally:
        conn.close()


def test_02_linux_pg_search_backend_activation_and_sql():
    # Simula un nodo Linux/ALADIN con pg_search + vector instalados
    mock_cur = MagicMock()
    mock_cur.fetchone.return_value = ("PostgreSQL 16.4 (Debian 16.4-1.pgdg13+1) on x86_64-pc-linux-gnu",)
    mock_cur.fetchall.side_effect = [
        [("pg_search",), ("plpgsql",), ("vector",)],  # detect_retrieval_hardware (auto)
        [("pg_search",), ("plpgsql",), ("vector",)],  # detect_retrieval_hardware (dentro de search_bm25_rrf_pg_search)
        [
            (101, "ref_stiefel", "Teorema Stiefel", "Retraccion orden 4...", 0.03278, 1, 8.41, 1, 0.91),
        ],
    ]
    mock_conn = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = mock_cur

    prof = detect_retrieval_hardware(mock_conn)
    assert prof.selected_backend == "linux_pg_search_rrf"

    sql = build_pg_search_rrf_sql("polydim_v2027_vectors", rrf_k=60)
    assert "paradedb.score" in sql and "FULL OUTER JOIN" in sql and "<=>" in sql

    # Re-iniciar side_effect para la ejecución completa auto -> search_bm25_rrf_pg_search
    mock_cur.fetchall.side_effect = [
        [("pg_search",), ("plpgsql",), ("vector",)],
        [("pg_search",), ("plpgsql",), ("vector",)],
        [
            (101, "ref_stiefel", "Teorema Stiefel", "Retraccion orden 4...", 0.03278, 1, 8.41, 1, 0.91),
        ],
    ]
    qvec, _ = text_to_locality_stiefel("Stiefel Lindblad", dim=1536)
    res = hybrid_search_auto(mock_conn, "Stiefel Lindblad", query_vec=qvec, top_k=3)
    assert res["backend"] == "linux_pg_search_rrf"
    assert res["count"] == 1
    assert res["results"][0]["bm25_score"] == pytest.approx(8.41)


def test_03_polydim_v2027_zero_null_vectors_and_stiefel_invariant():
    conn = _connect_vec_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT count(*), count(embedding), count(embedding_768) FROM polydim_v2027_vectors;")
            v_tot, v_1536, v_768 = cur.fetchone()
            assert v_tot > 0 and v_1536 == v_tot and v_768 == v_tot

            cur.execute(
                "SELECT count(*), count(embedding), count(community_id), COALESCE(max(stiefel_defect), 0.0) FROM polydim_v2027_graph_nodes;"
            )
            n_tot, n_emb, n_cid, max_def = cur.fetchone()
            assert n_tot > 0 and n_emb == n_tot and n_cid == n_tot
            assert max_def <= 1e-15

            cur.execute("SELECT count(*), count(embedding) FROM polydim_v2027_graph_communities;")
            c_tot, c_emb = cur.fetchone()
            assert c_tot == 6 and c_emb == 6
    finally:
        conn.close()


def test_04_kag_multihop_and_abbel_mathesis_roundtrip():
    conn = _connect_vec_db()
    try:
        kag_res = kag_graph_latent_search(
            conn,
            query_text="Stiefel Lindblad TREX Procrustes",
            top_k=5,
            hops=2,
            min_rrf_score=0.015,
        )
        assert kag_res["abstained"] is False
        assert len(kag_res["communities"]) == 3
        assert len(kag_res["nodes"]) >= 1
        assert len(kag_res["causal_paths"]) >= 1

        in_state = abbel_belief_to_mathesis(
            prior_belief_text="El sistema opera en variedad Stiefel sin tokens 1D.",
            observation_text="Lindblad TREX invierte ruido SPAM y puertas Pauli en S^{D-1}.",
            slab_tag="test_abbel_mathesis_slab",
            publish_shm=True,
        )
        assert in_state["stiefel_defect"] <= 1e-15
        assert in_state["shm_published"] is True

        out_state = mathesis_to_abbel_posterior(
            conn,
            posterior_vec=None,
            slab_tag="test_abbel_mathesis_slab",
            query_hint="Stiefel Lindblad TREX",
            top_k=3,
            hops=2,
        )
        assert out_state["abstained"] is False
        assert out_state["stiefel_defect"] <= 1e-15
        assert len(out_state["causal_trace"]) >= 1
        assert "ABSTENCION" not in out_state["posterior_belief_summary"]
    finally:
        conn.close()


def test_05_control_x_popperian_falsification():
    conn = _connect_vec_db()
    try:
        # 1. Ruido gaussiano puro + query inexistente -> DEBE abstenerse (min_cosine_gate=0.35)
        rng = np.random.default_rng(999999)
        noise = rng.standard_normal(1536)
        noise = noise / mathesis_norm(noise)
        kag_noise = kag_graph_latent_search(
            conn,
            query_text="zxqv_entidad_ficticia_998877_nada",
            query_vec=noise,
            top_k=5,
            hops=2,
            min_rrf_score=0.015,
            min_cosine_gate=0.35,
        )
        assert kag_noise["abstained"] is True
        assert kag_noise["nodes"] == []

        # 2. Vector corrupto NaN / cero -> DEBE fallar explícitamente
        with pytest.raises(ValueError):
            abbel_belief_to_mathesis(
                prior_belief_text="test",
                observation_text="test",
                prior_vec=np.full(1536, np.nan),
            )
        with pytest.raises(ValueError):
            hybrid_search_auto(conn, "test", query_vec=np.zeros(768))

        # 3. Verificación Okapi BM25 puro no puntúa documentos sin coincidencias
        bm25 = compute_okapi_bm25_scores("stiefel procrustes", [(1, "stiefel procrustes"), (2, "platano manzana naranja")])
        assert bm25[1] > 0.0 and bm25[2] == 0.0
    finally:
        conn.close()
