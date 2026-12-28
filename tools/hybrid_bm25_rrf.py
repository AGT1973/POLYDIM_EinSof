#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
hybrid_bm25_rrf.py — Motor Dual BM25 + HNSW + RRF Consciente de Hardware (POLYDIM-EINSOF)
===========================================================================================
Implementa AMBAS rutas de recuperación híbrida y activa automáticamente la que corresponde
al hardware / sistema operativo y capacidades reales de PostgreSQL 16:

1. `search_bm25_rrf_pg_search`:
   Ruta nativa SQL para nodos Linux / Debian (p. ej. ALADIN 192.168.100.21, Docker o WSL2)
   donde la extensión Rust/pgrx `pg_search` (ParadeDB) está instalada junto a `pgvector`.

2. `search_bm25_rrf_windows_hybrid`:
   Ruta nativa segura para Windows (PostgreSQL 16.4 MSVC 64-bit, sin soporte `pgrx`/`pg_search`),
   combinando:
     - Búsqueda densa HNSW (`vector_cosine_ops`) en `polydim_vec_db`
     - Pre-filtrado léxico nativo PG16 (`tsvector`/`GIN` + `ts_rank_cd` + coincidencia literal)
     - Re-puntuación exacta Okapi BM25 (k1=1.5, b=0.75) sobre el pool de candidatos
     - Fusión Reciprocal Rank Fusion (RRF) + compuerta de certeza / abstención Jev+RAG

Selector automático: `detect_retrieval_hardware()` + `hybrid_search_auto()`.
"""

from __future__ import annotations

import math
import os
import platform
import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np


DEFAULT_RRF_K = 60
DEFAULT_BM25_K1 = 1.5
DEFAULT_BM25_B = 0.75

# Tablas soportadas y sus columnas reales verificadas en polydim_vec_db
TABLE_CONFIGS: Dict[str, Dict[str, Optional[str]]] = {
    "polydim_v2027_vectors": {
        "id_col": "id",
        "ref_col": "entity_ref",
        "title_col": "title",
        "text_col": "content_raw",
        "vec_col": "embedding_768",
        "fallback_vec_col": "embedding",
        "tsv_col": "tsv",
    },
    "polydim_v2027_graph_nodes": {
        "id_col": "node_id",
        "ref_col": "node_key",
        "title_col": "name",
        "text_col": "summary",
        "vec_col": "embedding",
        "fallback_vec_col": None,
        "tsv_col": "tsv",
    },
    "polydim_embeddings": {
        "id_col": "id",
        "ref_col": "entity_ref",
        "title_col": "entity_ref",
        "text_col": "content_raw",
        "vec_col": "embedding",
        "fallback_vec_col": None,
        "tsv_col": None,
    },
    "catedra_2027_chunks": {
        "id_col": "id",
        "ref_col": "rel_path",
        "title_col": "section_kind",
        "text_col": "content",
        "vec_col": "embedding",
        "fallback_vec_col": None,
        "tsv_col": "tsv",
    },
}


@dataclass(frozen=True)
class HardwareRetrievalProfile:
    """Perfil de hardware, SO y capacidades PostgreSQL detectado en tiempo de ejecución."""

    os_name: str
    arch: str
    cpu_count: int
    pg_version: str
    pg_is_windows_msvc: bool
    installed_extensions: Tuple[str, ...]
    has_pgvector: bool
    has_pg_search: bool
    has_pg_trgm: bool
    selected_backend: str
    reason: str


def _neumaier_unit_sphere(vec: Sequence[float]) -> np.ndarray:
    """Proyecta un vector FP64 sobre S^{D-1} sin overflow/underflow usando (x/max_abs)/scaled_norm + fsum."""
    arr = np.asarray(vec, dtype=np.float64).ravel()
    if arr.size == 0:
        raise ValueError("El vector de consulta no puede estar vacío.")
    if not np.all(np.isfinite(arr)):
        raise ValueError("El vector de consulta contiene NaN o Inf.")
    max_abs = float(np.max(np.abs(arr)))
    if max_abs <= 0.0:
        raise ValueError("Vector nulo (norma 0) rechazado por invariante S^{D-1}.")
    scaled = arr / max_abs
    scaled_norm = math.sqrt(math.fsum((scaled * scaled).tolist()))
    if not math.isfinite(scaled_norm) or scaled_norm <= 0.0:
        raise ValueError("Vector degenerado: norma escalada inválida.")
    unit = scaled / scaled_norm
    if not np.all(np.isfinite(unit)):
        raise ValueError("Resultado no finito tras normalización S^{D-1}.")
    return unit


def _escape_like_pattern(token: str) -> str:
    """Escapa caracteres comodín SQL LIKE en orden estricto: \\ -> % -> _."""
    escaped = token.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _tokenize(text: str) -> List[str]:
    """Tokenizador determinista Unicode/NFC multilingüe y matemático para Okapi BM25."""
    normalized = unicodedata.normalize("NFC", (text or "")).lower()
    # Conserva identificadores con '_' (ej. entity_ref), palabras Unicode NFC (ç, ß, acentos) y símbolos matemáticos
    raw = re.findall(r"(?:\w+|[\u0370-\u03ff\u2200-\u22ff\u00b1\u00b2\u00b3\u2070-\u209f]+|[+\-*/=^<>≤≥≠≈∈∉∑∏∫√∇∂ψφλμσπ]+)", normalized, flags=re.UNICODE)
    out: List[str] = []
    for tok in raw:
        if len(tok) >= 2:
            out.append(tok)
        elif any(ch in "πψφλμσ∇∂∑∏∫√±=+-*/<>≤≥≠≈∈" or ("\u0370" <= ch <= "\u03ff") or ("\u2200" <= ch <= "\u22ff") for ch in tok):
            out.append(tok)
        elif tok.isalpha():
            # Variables matemáticas de 1 letra (ej. 'x', 'y') solo si la entrada es corta/expresión
            if len(normalized) <= 64:
                out.append(tok)
    return out


def detect_retrieval_hardware(conn: Any) -> HardwareRetrievalProfile:
    """
    Inspecciona el hardware/SO y las extensiones reales de PostgreSQL 16
    para seleccionar automáticamente entre `pg_search` (Linux) o híbrido Windows.
    """
    os_name = platform.system()
    arch = platform.machine()
    cpu_count = os.cpu_count() or 1

    with conn.cursor() as cur:
        cur.execute("SELECT version();")
        pg_version = str(cur.fetchone()[0])
        cur.execute("SELECT extname FROM pg_extension ORDER BY extname;")
        exts = tuple(str(r[0]) for r in cur.fetchall())

    pg_is_windows_msvc = ("Visual C++" in pg_version) or ("mingw" in pg_version.lower()) or (os_name == "Windows")
    has_pgvector = "vector" in exts
    has_pg_search = "pg_search" in exts
    has_pg_trgm = "pg_trgm" in exts

    if not has_pgvector:
        raise RuntimeError("La base de datos no tiene instalada la extensión obligatoria `vector` (pgvector).")

    if has_pg_search:
        selected = "linux_pg_search_rrf"
        reason = "Extensión ParadeDB `pg_search` + `pgvector` activa en PostgreSQL (ruta Linux/Docker/ALADIN)."
    else:
        selected = "windows_okapi_tsvector_rrf"
        reason = (
            "PostgreSQL sin `pg_search` (Windows MSVC / pgrx no soportado nativamente en Windows); "
            "activado híbrido HNSW + PG16 tsvector/ts_rank_cd + Okapi BM25 + RRF."
        )

    return HardwareRetrievalProfile(
        os_name=os_name,
        arch=arch,
        cpu_count=cpu_count,
        pg_version=pg_version,
        pg_is_windows_msvc=pg_is_windows_msvc,
        installed_extensions=exts,
        has_pgvector=has_pgvector,
        has_pg_search=has_pg_search,
        has_pg_trgm=has_pg_trgm,
        selected_backend=selected,
        reason=reason,
    )


def compute_okapi_bm25_scores(
    query_text: str,
    documents: Sequence[Tuple[int, str]],
    k1: float = DEFAULT_BM25_K1,
    b: float = DEFAULT_BM25_B,
) -> Dict[int, float]:
    """
    Calcula puntuaciones Okapi BM25 exactas (saturación TF k1 y normalización de longitud b)
    sobre una colección de pares (doc_id, texto).
    """
    q_terms = _tokenize(query_text)
    if not q_terms or not documents:
        return {doc_id: 0.0 for doc_id, _ in documents}

    tokenized_docs: Dict[int, List[str]] = {}
    doc_freq: Dict[str, int] = {}
    total_len = 0

    for doc_id, text in documents:
        tokens = _tokenize(text)
        tokenized_docs[doc_id] = tokens
        total_len += len(tokens)
        seen = set(tokens)
        for term in set(q_terms):
            if term in seen:
                doc_freq[term] = doc_freq.get(term, 0) + 1

    n_docs = len(documents)
    avgdl = (total_len / n_docs) if n_docs > 0 else 1.0
    if avgdl <= 0.0:
        avgdl = 1.0

    scores: Dict[int, float] = {}
    for doc_id, tokens in tokenized_docs.items():
        dl = len(tokens)
        tf_map: Dict[str, int] = {}
        for t in tokens:
            tf_map[t] = tf_map.get(t, 0) + 1

        score = 0.0
        for q in q_terms:
            df = doc_freq.get(q, 0)
            if df == 0:
                continue
            idf = math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))
            tf = tf_map.get(q, 0)
            if tf == 0:
                continue
            denom = tf + k1 * (1.0 - b + b * (dl / avgdl))
            score += idf * ((tf * (k1 + 1.0)) / denom)
        scores[doc_id] = score

    return scores


def fuse_rrf(
    dense_ranked: Sequence[Tuple[int, float]],
    lexical_ranked: Sequence[Tuple[int, float]],
    rrf_k: int = DEFAULT_RRF_K,
    weight_dense: float = 1.0,
    weight_lexical: float = 1.0,
    top_k: int = 10,
) -> List[Dict[str, Any]]:
    """Fusión Reciprocal Rank Fusion (RRF) determinista sobre rankings denso y léxico."""
    if not isinstance(rrf_k, int) or isinstance(rrf_k, bool) or rrf_k < 1:
        raise ValueError(f"rrf_k debe ser entero >= 1 (recibido {rrf_k!r}).")
    if not (math.isfinite(weight_dense) and weight_dense >= 0.0):
        raise ValueError(f"weight_dense debe ser finito >= 0 (recibido {weight_dense!r}).")
    if not (math.isfinite(weight_lexical) and weight_lexical >= 0.0):
        raise ValueError(f"weight_lexical debe ser finito >= 0 (recibido {weight_lexical!r}).")
    if not isinstance(top_k, int) or isinstance(top_k, bool) or top_k < 0:
        raise ValueError(f"top_k debe ser entero >= 0 (recibido {top_k!r}).")

    dense_ranks: Dict[int, Tuple[int, float]] = {}
    for idx, (doc_id, sim) in enumerate(dense_ranked, start=1):
        sim_f = float(sim)
        if not math.isfinite(sim_f):
            raise ValueError(f"cosine_similarity no finita para doc_id={doc_id}: {sim}")
        dense_ranks[doc_id] = (idx, sim_f)

    lex_ranks: Dict[int, Tuple[int, float]] = {}
    for idx, (doc_id, bm25) in enumerate(lexical_ranked, start=1):
        bm25_f = float(bm25)
        if not math.isfinite(bm25_f):
            raise ValueError(f"bm25_score no finito para doc_id={doc_id}: {bm25}")
        if bm25_f > 0.0:
            lex_ranks[doc_id] = (idx, bm25_f)

    all_ids = set(dense_ranks.keys()) | set(lex_ranks.keys())
    fused: List[Dict[str, Any]] = []
    for doc_id in all_ids:
        d_info = dense_ranks.get(doc_id)
        l_info = lex_ranks.get(doc_id)
        rrf_score = 0.0
        if d_info is not None and weight_dense > 0.0:
            rrf_score += weight_dense / (rrf_k + d_info[0])
        if l_info is not None and weight_lexical > 0.0:
            rrf_score += weight_lexical / (rrf_k + l_info[0])
        if rrf_score <= 0.0:
            continue
        fused.append(
            {
                "id": doc_id,
                "rrf_score": rrf_score,
                "dense_rank": d_info[0] if d_info else None,
                "cosine_similarity": d_info[1] if d_info else None,
                "lexical_rank": l_info[0] if l_info else None,
                "bm25_score": l_info[1] if l_info else 0.0,
            }
        )

    fused.sort(
        key=lambda x: (
            -x["rrf_score"],
            -(x["bm25_score"] if x["bm25_score"] is not None else 0.0),
            -(x["cosine_similarity"] if x["cosine_similarity"] is not None else float("-inf")),
            x["id"],
        )
    )
    return fused[:top_k]


def build_pg_search_rrf_sql(
    table_name: str,
    bm25_index_name: Optional[str] = None,
    rrf_k: int = DEFAULT_RRF_K,
) -> str:
    """
    Construye la consulta SQL nativa para Linux/ALADIN con ParadeDB `pg_search` + `pgvector` HNSW + RRF.
    """
    cfg = TABLE_CONFIGS[table_name]
    id_col = cfg["id_col"]
    ref_col = cfg["ref_col"]
    title_col = cfg["title_col"]
    text_col = cfg["text_col"]
    vec_col = cfg["vec_col"]
    idx_hint = bm25_index_name or f"idx_{table_name}_bm25"

    return f"""
    WITH bm25_candidates AS (
        SELECT
            {id_col} AS doc_id,
            paradedb.score({id_col}) AS bm25_score,
            ROW_NUMBER() OVER (ORDER BY paradedb.score({id_col}) DESC) AS lex_rank
        FROM public.{table_name}
        WHERE {id_col} @@@ paradedb.parse(%s)
        ORDER BY bm25_score DESC
        LIMIT %s
    ),
    dense_candidates AS (
        SELECT
            {id_col} AS doc_id,
            1.0 - ({vec_col} <=> %s::vector) AS cosine_similarity,
            ROW_NUMBER() OVER (ORDER BY {vec_col} <=> %s::vector ASC) AS dense_rank
        FROM public.{table_name}
        WHERE {vec_col} IS NOT NULL
        ORDER BY {vec_col} <=> %s::vector ASC
        LIMIT %s
    ),
    fused AS (
        SELECT
            COALESCE(b.doc_id, d.doc_id) AS doc_id,
            (COALESCE(1.0 / (%s + b.lex_rank), 0.0) + COALESCE(1.0 / (%s + d.dense_rank), 0.0)) AS rrf_score,
            b.lex_rank,
            b.bm25_score,
            d.dense_rank,
            d.cosine_similarity
        FROM bm25_candidates b
        FULL OUTER JOIN dense_candidates d ON b.doc_id = d.doc_id
    )
    SELECT
        t.{id_col},
        t.{ref_col},
        t.{title_col},
        LEFT(t.{text_col}, 400) AS snippet,
        f.rrf_score,
        f.lex_rank,
        f.bm25_score,
        f.dense_rank,
        f.cosine_similarity
    FROM fused f
    JOIN public.{table_name} t ON t.{id_col} = f.doc_id
    ORDER BY f.rrf_score DESC
    LIMIT %s;
    """.strip()


def search_bm25_rrf_pg_search(
    conn: Any,
    query_text: str,
    query_vec: Optional[Sequence[float]] = None,
    table_name: str = "polydim_v2027_vectors",
    top_k: int = 10,
    candidate_pool: int = 40,
    rrf_k: int = DEFAULT_RRF_K,
    min_rrf_score: float = 0.0,
) -> Dict[str, Any]:
    """
    FUNCIÓN 1 (Linux / ALADIN / Docker): Ejecuta BM25 nativo SQL (`pg_search`) + HNSW + RRF.
    Falla explícitamente si `pg_search` no está instalada en el PostgreSQL conectado.
    """
    if table_name not in TABLE_CONFIGS:
        raise ValueError(f"Tabla no soportada: {table_name}")

    profile = detect_retrieval_hardware(conn)
    if not profile.has_pg_search:
        raise RuntimeError(
            "search_bm25_rrf_pg_search requiere la extensión `pg_search` (Linux/ALADIN/Docker), "
            f"pero este nodo solo tiene {profile.installed_extensions}."
        )

    if query_vec is None:
        raise ValueError("Se requiere `query_vec` normalizado en S^{D-1} para la rama HNSW.")

    unit_vec = _neumaier_unit_sphere(query_vec).tolist()
    sql = build_pg_search_rrf_sql(table_name, rrf_k=rrf_k)
    params = (
        query_text,
        candidate_pool,
        unit_vec,
        unit_vec,
        unit_vec,
        candidate_pool,
        rrf_k,
        rrf_k,
        top_k,
    )

    with conn.cursor() as cur:
        cur.execute(sql, params)
        rows = cur.fetchall()

    results = []
    for row in rows:
        rrf_val = float(row[4])
        if rrf_val < min_rrf_score:
            continue
        results.append(
            {
                "id": int(row[0]),
                "ref": row[1],
                "title": row[2],
                "snippet": row[3],
                "rrf_score": rrf_val,
                "lexical_rank": int(row[5]) if row[5] is not None else None,
                "bm25_score": float(row[6]) if row[6] is not None else 0.0,
                "dense_rank": int(row[7]) if row[7] is not None else None,
                "cosine_similarity": float(row[8]) if row[8] is not None else None,
            }
        )

    return {
        "backend": "linux_pg_search_rrf",
        "table": table_name,
        "abstained": len(results) == 0,
        "count": len(results),
        "results": results,
    }


def search_bm25_rrf_windows_hybrid(
    conn: Any,
    query_text: str,
    query_vec: Optional[Sequence[float]] = None,
    table_name: str = "polydim_v2027_vectors",
    top_k: int = 10,
    candidate_pool: int = 50,
    rrf_k: int = DEFAULT_RRF_K,
    min_cosine_gate: float = -1.0,
    min_bm25_gate: float = 0.0,
) -> Dict[str, Any]:
    """
    FUNCIÓN 2 (Windows PG 16.4 nativo / sin `pg_search`):
    Combina HNSW (`pgvector`) + FTS PG16 (`tsvector`/`ts_rank_cd` + `ILIKE` literal)
    + Okapi BM25 exacto ($k_1=1.5, b=0.75$) + Reciprocal Rank Fusion (RRF).
    """
    if table_name not in TABLE_CONFIGS:
        raise ValueError(f"Tabla no soportada: {table_name}")

    cfg = TABLE_CONFIGS[table_name]
    id_col = cfg["id_col"]
    ref_col = cfg["ref_col"]
    title_col = cfg["title_col"]
    text_col = cfg["text_col"]
    vec_col = cfg["vec_col"]
    if query_vec is not None and len(query_vec) == 1536 and cfg.get("fallback_vec_col"):
        vec_col = cfg["fallback_vec_col"]
    tsv_col = cfg["tsv_col"]

    tokens = _tokenize(query_text)
    if tsv_col:
        with conn.cursor() as chk_cur:
            chk_cur.execute(
                "SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name=%s AND column_name=%s;",
                (table_name, tsv_col),
            )
            has_tsv = chk_cur.fetchone() is not None
    else:
        has_tsv = False

    ts_expr = (
        f"t.{tsv_col}"
        if has_tsv
        else f"to_tsvector('simple', COALESCE(t.{title_col},'') || ' ' || COALESCE(t.{text_col},''))"
    )

    dense_ranked: List[Tuple[int, float]] = []
    docs_by_id: Dict[int, Dict[str, Any]] = {}

    with conn.cursor() as cur:
        # 1. Rama densa HNSW (pgvector)
        if query_vec is not None:
            unit_vec = _neumaier_unit_sphere(query_vec).tolist()
            cur.execute(
                f"""
                SELECT
                    t.{id_col},
                    t.{ref_col},
                    t.{title_col},
                    COALESCE(t.{text_col}, '') AS full_text,
                    1.0 - (t.{vec_col} <=> %s::vector) AS cos_sim
                FROM public.{table_name} t
                WHERE t.{vec_col} IS NOT NULL
                ORDER BY t.{vec_col} <=> %s::vector ASC
                LIMIT %s;
                """,
                (unit_vec, unit_vec, candidate_pool),
            )
            for row in cur.fetchall():
                doc_id = int(row[0])
                cos_sim = float(row[4])
                if cos_sim >= min_cosine_gate:
                    dense_ranked.append((doc_id, cos_sim))
                docs_by_id[doc_id] = {
                    "id": doc_id,
                    "ref": row[1],
                    "title": row[2],
                    "full_text": row[3],
                }

        # 2. Rama léxica PG16 nativa (websearch_to_tsquery + ILIKE literal escapado con ESCAPE '\')
        if tokens:
            like_patterns = [_escape_like_pattern(tok) for tok in tokens[:4]]
            like_clauses = " OR ".join([f"(t.{text_col} ILIKE %s ESCAPE '\\' OR COALESCE(t.{title_col},'') ILIKE %s ESCAPE '\\')" for _ in like_patterns])
            like_params: List[Any] = []
            for pat in like_patterns:
                like_params.extend([pat, pat])

            cur.execute(
                f"""
                SELECT
                    t.{id_col},
                    t.{ref_col},
                    t.{title_col},
                    COALESCE(t.{text_col}, '') AS full_text,
                    ts_rank_cd({ts_expr}, websearch_to_tsquery('simple', %s)) AS ts_score
                FROM public.{table_name} t
                WHERE ({ts_expr} @@ websearch_to_tsquery('simple', %s))
                   OR ({like_clauses})
                ORDER BY ts_score DESC, t.{id_col} ASC
                LIMIT %s;
                """,
                [query_text, query_text, *like_params, candidate_pool * 2],
            )
            for row in cur.fetchall():
                doc_id = int(row[0])
                if doc_id not in docs_by_id:
                    docs_by_id[doc_id] = {
                        "id": doc_id,
                        "ref": row[1],
                        "title": row[2],
                        "full_text": row[3],
                    }

    # 3. Okapi BM25 exacto sobre el pool de candidatos
    doc_pairs = [(doc_id, f"{info['title'] or ''} {info['full_text']}") for doc_id, info in docs_by_id.items()]
    bm25_map = compute_okapi_bm25_scores(query_text, doc_pairs)
    lexical_ranked = sorted(
        [(doc_id, score) for doc_id, score in bm25_map.items() if score > min_bm25_gate],
        key=lambda x: (-x[1], x[0]),
    )

    # 4. Compuerta de certeza / abstención si no hay evidencia ni léxica ni densa sobre umbral
    if not dense_ranked and not lexical_ranked:
        return {
            "backend": "windows_okapi_tsvector_rrf",
            "table": table_name,
            "abstained": True,
            "count": 0,
            "results": [],
        }

    # 5. Fusión RRF
    fused = fuse_rrf(dense_ranked, lexical_ranked, rrf_k=rrf_k, top_k=top_k)
    enriched: List[Dict[str, Any]] = []
    for item in fused:
        meta = docs_by_id[item["id"]]
        enriched.append(
            {
                "id": item["id"],
                "ref": meta["ref"],
                "title": meta["title"],
                "snippet": meta["full_text"][:320].replace("\n", " "),
                "rrf_score": item["rrf_score"],
                "lexical_rank": item["lexical_rank"],
                "bm25_score": item["bm25_score"],
                "dense_rank": item["dense_rank"],
                "cosine_similarity": item["cosine_similarity"],
            }
        )

    return {
        "backend": "windows_okapi_tsvector_rrf",
        "table": table_name,
        "abstained": len(enriched) == 0,
        "count": len(enriched),
        "results": enriched,
    }


def hybrid_search_auto(
    conn: Any,
    query_text: str,
    query_vec: Optional[Sequence[float]] = None,
    table_name: str = "polydim_v2027_vectors",
    top_k: int = 10,
    candidate_pool: int = 50,
    rrf_k: int = DEFAULT_RRF_K,
    force_backend: Optional[str] = None,
    min_cosine_gate: float = -1.0,
) -> Dict[str, Any]:
    """
    Selector único consciente de hardware: detecta el entorno real de PG16 y activa
    automáticamente `search_bm25_rrf_pg_search` (Linux/ALADIN) o
    `search_bm25_rrf_windows_hybrid` (Windows nativo).
    """
    profile = detect_retrieval_hardware(conn)
    chosen = force_backend or profile.selected_backend

    if chosen == "linux_pg_search_rrf":
        out = search_bm25_rrf_pg_search(
            conn=conn,
            query_text=query_text,
            query_vec=query_vec,
            table_name=table_name,
            top_k=top_k,
            candidate_pool=candidate_pool,
            rrf_k=rrf_k,
        )
    elif chosen == "windows_okapi_tsvector_rrf":
        out = search_bm25_rrf_windows_hybrid(
            conn=conn,
            query_text=query_text,
            query_vec=query_vec,
            table_name=table_name,
            top_k=top_k,
            candidate_pool=candidate_pool,
            rrf_k=rrf_k,
            min_cosine_gate=min_cosine_gate,
        )
    else:
        raise ValueError(f"Backend desconocido: {chosen}")

    out["hardware_profile"] = {
        "os": profile.os_name,
        "arch": profile.arch,
        "cpu_count": profile.cpu_count,
        "pg_is_windows_msvc": profile.pg_is_windows_msvc,
        "installed_extensions": list(profile.installed_extensions),
        "selected_backend": chosen,
        "reason": profile.reason,
    }
    return out


def kag_graph_latent_search(
    conn: Any,
    query_text: str,
    query_vec: Optional[Sequence[float]] = None,
    top_k: int = 5,
    hops: int = 2,
    min_rrf_score: float = 0.015,
    min_cosine_gate: float = 0.0,
) -> Dict[str, Any]:
    """
    Recuperación jerárquica KAG + GraphRAG sobre PostgreSQL 16:
      1. Enruta por centroides de comunidades en S^{1535} (`polydim_v2027_graph_communities`).
      2. Ejecuta `hybrid_search_auto` (BM25 + HNSW + RRF) sobre `polydim_v2027_graph_nodes`.
      3. Aplica compuerta de certeza Jev+RAG (`min_rrf_score` / abstención si no hay soporte).
      4. Expande subgrafo causal multi-salto (`1..hops`) sobre `polydim_v2027_graph_edges`
         devolviendo la traza explicable paso a paso.
    """
    if query_vec is None:
        from kag_graphrag_latent_enricher import text_to_locality_stiefel

        q_vec_arr, _ = text_to_locality_stiefel(query_text, dim=1536)
        q_vec: Sequence[float] = q_vec_arr.tolist()
    else:
        q_vec = _neumaier_unit_sphere(query_vec).tolist()

    communities: List[Dict[str, Any]] = []
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT community_id, namespace, title, 1.0 - (embedding <=> %s::vector) AS cos_sim
            FROM public.polydim_v2027_graph_communities
            WHERE embedding IS NOT NULL
            ORDER BY embedding <=> %s::vector ASC
            LIMIT 3;
            """,
            (q_vec, q_vec),
        )
        for cid, ns, title, sim in cur.fetchall():
            communities.append(
                {
                    "community_id": int(cid),
                    "namespace": ns,
                    "title": title,
                    "cosine_similarity": float(sim),
                }
            )

    node_res = hybrid_search_auto(
        conn=conn,
        query_text=query_text or "",
        query_vec=q_vec,
        table_name="polydim_v2027_graph_nodes",
        top_k=top_k,
        candidate_pool=max(30, top_k * 8),
        min_cosine_gate=min_cosine_gate,
    )

    filtered_nodes = [
        r
        for r in node_res["results"]
        if (r["rrf_score"] >= min_rrf_score)
        and ((r["bm25_score"] or 0.0) > 0.0 or (r["cosine_similarity"] or 0.0) >= max(0.05, min_cosine_gate))
    ]

    if not filtered_nodes:
        return {
            "backend": node_res["backend"],
            "abstained": True,
            "communities": communities,
            "nodes": [],
            "causal_paths": [],
            "hardware_profile": node_res["hardware_profile"],
        }

    # Enriquecer metadata de dominio/comunidad y enrutar activamente por las comunidades seleccionadas
    seed_ids = [n["id"] for n in filtered_nodes]
    matched_cids = {c["community_id"] for c in communities}
    domain_map: Dict[int, str] = {}
    comm_map: Dict[int, Optional[int]] = {}
    with conn.cursor() as cur:
        cur.execute(
            "SELECT node_id, domain, community_id FROM public.polydim_v2027_graph_nodes WHERE node_id = ANY(%s);",
            (seed_ids,),
        )
        for nid, dom, ncid in cur.fetchall():
            domain_map[int(nid)] = dom
            comm_map[int(nid)] = int(ncid) if ncid is not None else None

    for n in filtered_nodes:
        n["domain"] = domain_map.get(n["id"], "unknown")
        n["community_id"] = comm_map.get(n["id"])
        n["community_matched"] = n["community_id"] in matched_cids

    # Priorizar nodos dentro de las comunidades enrutadas (sin descartar coincidencias léxicas exactas si el pool es disjunto)
    in_comm = [n for n in filtered_nodes if n["community_matched"]]
    community_routed = bool(in_comm)
    if community_routed:
        filtered_nodes = in_comm + [n for n in filtered_nodes if not n["community_matched"]]
        seed_ids = [n["id"] for n in filtered_nodes]

    # Expansión multi-hop causal sobre polydim_v2027_graph_edges
    causal_paths: List[Dict[str, Any]] = []
    frontier = set(seed_ids)
    visited_edges = set()
    with conn.cursor() as cur:
        for hop_idx in range(1, max(1, hops) + 1):
            if not frontier:
                break
            cur.execute(
                """
                SELECT
                    e.edge_id, e.source_id, s.name, e.relation_type, e.target_id, t.name, e.weight
                FROM public.polydim_v2027_graph_edges e
                JOIN public.polydim_v2027_graph_nodes s ON s.node_id = e.source_id
                JOIN public.polydim_v2027_graph_nodes t ON t.node_id = e.target_id
                WHERE e.source_id = ANY(%s) OR e.target_id = ANY(%s)
                ORDER BY e.weight DESC, e.edge_id ASC
                LIMIT 20;
                """,
                (list(frontier), list(frontier)),
            )
            next_frontier = set()
            for eid, sid, sname, rtype, tid, tname, wt in cur.fetchall():
                if eid in visited_edges:
                    continue
                visited_edges.add(eid)
                causal_paths.append(
                    {
                        "hop": hop_idx,
                        "edge_id": int(eid),
                        "source_id": int(sid),
                        "source_name": sname,
                        "relation_type": rtype,
                        "target_id": int(tid),
                        "target_name": tname,
                        "weight": float(wt),
                    }
                )
                if sid not in frontier:
                    next_frontier.add(int(sid))
                if tid not in frontier:
                    next_frontier.add(int(tid))
            frontier = next_frontier

    return {
        "backend": node_res["backend"],
        "abstained": False,
        "community_routed": community_routed,
        "communities": communities,
        "nodes": filtered_nodes,
        "causal_paths": causal_paths,
        "hardware_profile": node_res["hardware_profile"],
    }


if __name__ == "__main__":
    import argparse
    import json
    import psycopg2

    ap = argparse.ArgumentParser(description="POLYDIM Dual BM25 + HNSW + RRF (Hardware-Aware)")
    ap.add_argument("--query", default="Stiefel Lindblad TREX", help="Consulta léxica")
    ap.add_argument("--table", default="polydim_v2027_vectors", choices=sorted(TABLE_CONFIGS.keys()))
    ap.add_argument("--top-k", type=int, default=5)
    ap.add_argument("--probe-only", action="store_true", help="Solo detectar hardware/extensiones PG16")
    ap.add_argument("--kag", action="store_true", help="Ejecutar búsqueda jerárquica KAG + GraphRAG")
    args = ap.parse_args()

    conn = psycopg2.connect(
        host=os.environ.get("PGHOST", "127.0.0.1"),
        port=int(os.environ.get("PGPORT", "5432")),
        dbname=os.environ.get("PGDATABASE", "polydim_vec_db"),
        user=os.environ.get("PGUSER", "postgres"),
        password=os.environ.get("PGPASSWORD"),
        connect_timeout=5,
        options="-c statement_timeout=10000",
    )
    try:
        prof = detect_retrieval_hardware(conn)
        if args.probe_only:
            print(json.dumps(prof.__dict__, ensure_ascii=False, indent=2))
        elif args.kag:
            res = kag_graph_latent_search(conn, args.query, top_k=args.top_k, hops=2)
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            from kag_graphrag_latent_enricher import text_to_locality_stiefel

            dim = 768 if args.table == "polydim_v2027_vectors" else 1536
            qvec, _ = text_to_locality_stiefel(args.query, dim=dim)
            res = hybrid_search_auto(conn, args.query, query_vec=qvec, table_name=args.table, top_k=args.top_k)
            print(json.dumps(res, ensure_ascii=False, indent=2))
    finally:
        conn.close()
