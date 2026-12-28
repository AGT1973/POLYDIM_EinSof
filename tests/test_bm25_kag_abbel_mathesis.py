#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
test_bm25_kag_abbel_mathesis.py — Suite de Verificación Empírica + Control X Popperiano
=======================================================================================
Valida tanto lógica pura offline (CI/CD sin PostgreSQL) como ejecución en vivo contra `polydim_vec_db`:
  1. Selector dual consciente de hardware (`hybrid_bm25_rrf.py`):
     - Ruta Windows nativa (`windows_okapi_tsvector_rrf`) auto-activada y ejecutada en vivo (si PG16 disponible).
     - Ruta Linux (`linux_pg_search_rrf`): generación SQL RRF exacta + activación automática simulada + fail-closed.
  2. Cobertura completa en `polydim_vec_db` (cuando PG16 local está activo):
     - Cero embeddings nulos en `polydim_v2027_vectors`, `polydim_v2027_graph_nodes` y `polydim_v2027_graph_communities`.
     - Defecto Stiefel <= 1e-15 en nodos y comunidades.
  3. Navegación jerárquica KAG + GraphRAG + Puente bidireccional ABBEL <-> Mathesis.
  4. Control X Popperiano (Falsación Negativa Obligatoria):
     - Pruebas offline puras: Okapi BM25, RRF, Karcher Stiefel, rechazo de NaN/cero (`ValueError`).
     - Pruebas en vivo PG16: ruido gaussiano ortogonal + query inexistente DEBE abstenerse (`abstained=True`).
"""

from __future__ import annotations
import pytest
pytestmark = pytest.mark.slow

import os
import sys
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import pytest

try:
    import psycopg2
except ImportError:
    psycopg2 = None  # type: ignore[assignment]

ROOT_DIR = Path(__file__).resolve().parent.parent
TOOLS_DIR = ROOT_DIR / "tools"
for p in (str(ROOT_DIR), str(TOOLS_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from abbel_mathesis_bridge import SEQLOCK_AVAILABLE, abbel_belief_to_mathesis, mathesis_to_abbel_posterior
from hybrid_bm25_rrf import (
    build_pg_search_rrf_sql,
    compute_okapi_bm25_scores,
    detect_retrieval_hardware,
    fuse_rrf,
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
    if psycopg2 is None:
        raise RuntimeError("psycopg2 no instalado")
    return psycopg2.connect(
        host=os.environ.get("PGHOST", "127.0.0.1"),
        port=int(os.environ.get("PGPORT", "5432")),
        dbname=os.environ.get("PGDATABASE", "polydim_vec_db"),
        user=os.environ.get("PGUSER", "postgres"),
        password=os.environ.get("PGPASSWORD"),
        connect_timeout=2,
    )


def _pg16_available() -> bool:
    if psycopg2 is None:
        return False
    try:
        conn = _connect_vec_db()
        conn.close()
        return True
    except Exception:
        return False


HAS_PG16 = _pg16_available()
REQUIRES_PG16 = pytest.mark.skipif(not HAS_PG16, reason="PostgreSQL 16 polydim_vec_db no disponible en este entorno CI")


@REQUIRES_PG16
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

        with pytest.raises(RuntimeError):
            search_bm25_rrf_pg_search(conn, q, query_vec=qvec)
    finally:
        conn.close()


def test_02_linux_pg_search_backend_activation_and_sql():
    mock_cur = MagicMock()
    mock_cur.fetchone.return_value = ("PostgreSQL 16.4 (Debian 16.4-1.pgdg13+1) on x86_64-pc-linux-gnu",)
    mock_cur.fetchall.side_effect = [
        [("pg_search",), ("plpgsql",), ("vector",)],
        [("pg_search",), ("plpgsql",), ("vector",)],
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


@REQUIRES_PG16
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


@REQUIRES_PG16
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
            publish_shm=SEQLOCK_AVAILABLE,
        )
        assert in_state["stiefel_defect"] <= 1e-15

        out_state = mathesis_to_abbel_posterior(
            conn,
            posterior_vec=None if SEQLOCK_AVAILABLE else in_state["posterior_vec"],
            slab_tag="test_abbel_mathesis_slab" if SEQLOCK_AVAILABLE else None,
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


def test_05_offline_stiefel_karcher_bm25_rrf_and_control_x():
    v1, d1 = text_to_locality_stiefel("Stiefel Lindblad TREX Procrustes", dim=1536)
    v2, d2 = text_to_locality_stiefel("Stiefel Procrustes retraccion polar", dim=1536)
    assert d1 <= 1e-15 and d2 <= 1e-15
    assert float(np.dot(v1, v2)) > 0.25

    v_nb, d_nb = kag_neighborhood_retract(v1, [(v2, 1.0)], alpha=0.75, gamma=0.25)
    assert d_nb <= 1e-15

    centroid, d_c = compute_stiefel_karcher_centroid([v1, v2], iters=3)
    assert d_c <= 1e-15
    assert float(np.dot(centroid, v1)) > 0.7

    bm25 = compute_okapi_bm25_scores("stiefel procrustes", [(1, "stiefel procrustes"), (2, "platano manzana naranja")])
    assert bm25[1] > 0.0 and bm25[2] == 0.0

    fused = fuse_rrf([(1, 0.9), (2, 0.1)], [(1, bm25[1])], top_k=2)
    assert fused[0]["id"] == 1 and fused[0]["rrf_score"] > fused[1]["rrf_score"]

    # Control X offline: NaN / cero DEBEN rechazarse con ValueError
    with pytest.raises(ValueError):
        abbel_belief_to_mathesis("test", "test", prior_vec=np.full(1536, np.nan))
    with pytest.raises(ValueError):
        abbel_belief_to_mathesis("test", "test", prior_vec=np.zeros(1536))


@REQUIRES_PG16
def test_06_control_x_live_pg16_abstention():
    conn = _connect_vec_db()
    try:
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

        with pytest.raises(ValueError):
            hybrid_search_auto(conn, "test", query_vec=np.zeros(768))
    finally:
        conn.close()
