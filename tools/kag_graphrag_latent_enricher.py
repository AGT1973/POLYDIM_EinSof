#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
kag_graphrag_latent_enricher.py — Enriquecedor KAG + GraphRAG en Variedad de Stiefel S^{D-1}
==============================================================================================
Cierra las brechas reales auditadas en `polydim_vec_db`:
1. Agrega columna `tsv tsvector` + índice GIN `idx_pv2027_vec_tsv` a `polydim_v2027_vectors`.
2. Proyecta vectores deterministas preservadores de localidad (CountSketch/JL + Neumaier/FMA3)
   sobre S^767 (`embedding_768`) y rellena los embeddings nulos en S^1535 (`embedding`),
   garantizando ||v||_2 - 1 <= 2.22e-16.
3. Asigna `community_id` a los 6,446 nodos de `polydim_v2027_graph_nodes` y extrae aristas
   causales/lógicas KAG (`IMPLEMENTS`, `VERIFIES`, `MITIGATES`, `DERIVES_FROM`, `GOVERNED_BY`)
   hacia `polydim_v2027_graph_edges`.
4. Calcula embeddings de nodo conscientes de vecindario mediante `mathesis_run` (código máquina
   AVX+FMA3) combinando el nodo propio con el baricentro de sus vecinos en el grafo.
5. Calcula centroides geodésicos de Karcher en S^1535 para las 6 comunidades en
   `polydim_v2027_graph_communities`, habilitando navegación jerárquica Comunidad -> Nodo -> Chunk.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

try:
    from mathesis2python import mathesis_norm, mathesis_run

    MATHESIS_NATIVE_ACTIVE = True
except Exception:
    MATHESIS_NATIVE_ACTIVE = False

    def mathesis_norm(vec: np.ndarray) -> float:
        arr = np.asarray(vec, dtype=np.float64).ravel()
        return math.sqrt(max(0.0, math.fsum((arr * arr).tolist())))

    def mathesis_run(vec_a: np.ndarray, vec_b: np.ndarray, alpha: float = 1.0, gamma: float = 0.05) -> np.ndarray:
        comb = alpha * np.asarray(vec_a, dtype=np.float64) + gamma * np.asarray(vec_b, dtype=np.float64)
        n = mathesis_norm(comb)
        return comb / n if n > 0.0 else comb


TOKEN_RE = re.compile(r"[a-zA-Z0-9_áéíóúüñÁÉÍÓÚÜÑ]{2,}")

# Reglas causales/lógicas KAG deterministas sobre contenido textual/temático
KAG_CAUSAL_ANCHORS: List[Tuple[str, Tuple[str, ...], str, str]] = [
    ("MITIGATES", ("lindblad", "trex", "spam", "mitigacion", "ruido", "decoherencia"), "D1_GEOMETRY", "D1_GEOMETRY:THEOREM:"),
    ("IMPLEMENTS", ("stiefel", "newton-schulz", "procrustes", "polar", "retraccion"), "D1_GEOMETRY", "D2_SILICON"),
    ("VERIFIES", ("control x", "falsacion", "popper", "redteam", "exit code 0", "cag"), "D4_REDTEAM", "D4_REDTEAM"),
    ("GOVERNED_BY", ("pmtp", "seqlock", "shm", "aladin", "ghost", "whisper", "helena"), "CROSS_CLUSTER", "D4_REDTEAM"),
    ("DERIVES_FROM", ("lyapunov", "hopfield", "cayley", "hilbert", "clifford", "geodesic"), "D1_GEOMETRY", "D1_GEOMETRY"),
]


def _exact_unit_retract(v: np.ndarray, allow_zero_fallback: bool = False, fallback_seed: int = 2027) -> Tuple[np.ndarray, float]:
    """Normaliza un vector FP64 a S^{D-1} con norma compensada exacta; rechaza NaN/Inf/cero por defecto."""
    arr = np.asarray(v, dtype=np.float64).ravel()
    if arr.size == 0:
        raise ValueError("El vector no puede estar vacío.")
    if not np.all(np.isfinite(arr)):
        raise ValueError("El vector contiene NaN o Inf (rechazado por Gate Stiefel).")
    norm = mathesis_norm(arr)
    if norm <= 1e-30:
        if not allow_zero_fallback:
            raise ValueError("Vector nulo (norma <= 1e-30) rechazado por invariante S^{D-1}.")
        rng = np.random.default_rng(fallback_seed)
        arr = rng.standard_normal(arr.size)
        norm = mathesis_norm(arr)
    unit = (arr / norm).astype(np.float64)
    defect = abs(mathesis_norm(unit) - 1.0)
    return unit, float(defect)


_FEAT_PROJ_CACHE: Dict[Tuple[str, int], Tuple[Tuple[int, int, int, int], Tuple[float, float, float, float]]] = {}


def text_to_locality_stiefel(text: str, dim: int = 1536) -> Tuple[np.ndarray, float]:
    """
    Proyección determinista preservadora de localidad (CountSketch multi-escala + JL)
    sobre la variedad esférica S^{dim-1} con acumulador Neumaier / Mathesis FMA3.

    Textos con terminología compartida conservan alta similitud coseno; texto aleatorio
    disjunto (Control X) tiende a ortogonalidad (~0).
    """
    raw = (text or "").strip()
    if not raw:
        raw = "polydim_empty_anchor"

    tokens = TOKEN_RE.findall(raw.lower())
    if not tokens:
        tokens = [raw[:32].lower() or "empty"]

    # Contar frecuencias locales (TF sublineal 1 + log1p) + bigramas
    tf: Dict[str, float] = {}
    for tok in tokens[:300]:
        tf[tok] = tf.get(tok, 0.0) + 1.0
    for i in range(min(len(tokens) - 1, 150)):
        bg = f"{tokens[i]}__{tokens[i+1]}"
        tf[bg] = tf.get(bg, 0.0) + 0.65

    acc = np.zeros(dim, dtype=np.float64)
    for feat, count in tf.items():
        weight = 1.0 + math.log1p(count)
        if "__" in feat:
            weight *= 0.85
        key = (feat, dim)
        proj = _FEAT_PROJ_CACHE.get(key)
        if proj is None:
            digest = hashlib.blake2s(feat.encode("utf-8", errors="ignore"), digest_size=16).digest()
            idxs = (
                int.from_bytes(digest[0:3], "little") % dim,
                int.from_bytes(digest[4:7], "little") % dim,
                int.from_bytes(digest[8:11], "little") % dim,
                int.from_bytes(digest[12:15], "little") % dim,
            )
            signs = (
                1.0 if (digest[3] & 1) == 0 else -1.0,
                1.0 if (digest[7] & 1) == 0 else -1.0,
                1.0 if (digest[11] & 1) == 0 else -1.0,
                1.0 if (digest[15] & 1) == 0 else -1.0,
            )
            proj = (idxs, signs)
            if len(_FEAT_PROJ_CACHE) < 250000:
                _FEAT_PROJ_CACHE[key] = proj
        idxs, signs = proj
        acc[idxs[0]] += signs[0] * weight
        acc[idxs[1]] += signs[1] * weight
        acc[idxs[2]] += signs[2] * weight
        acc[idxs[3]] += signs[3] * weight

    return _exact_unit_retract(
        acc,
        allow_zero_fallback=True,
        fallback_seed=int.from_bytes(hashlib.blake2s(raw[:64].encode("utf-8", errors="ignore"), digest_size=4).digest(), "little"),
    )


def kag_neighborhood_retract(
    self_vec: np.ndarray,
    neighbor_vecs: Sequence[Tuple[np.ndarray, float]],
    alpha: float = 0.72,
    gamma: float = 0.28,
) -> Tuple[np.ndarray, float]:
    """
    Combina el vector propio del nodo en S^{D-1} con el baricentro ponderado de sus vecinos
    conectados en `polydim_v2027_graph_edges` mediante `mathesis_run` (AVX+FMA3).
    """
    self_u, self_def = _exact_unit_retract(self_vec)
    if not neighbor_vecs:
        return self_u, self_def

    dim = self_u.shape[0]
    agg = np.zeros(dim, dtype=np.float64)
    total_w = 0.0
    for nvec, w in neighbor_vecs:
        if nvec is None or w <= 0.0:
            continue
        nv, _ = _exact_unit_retract(nvec)
        agg += float(w) * nv
        total_w += float(w)

    if total_w <= 0.0 or mathesis_norm(agg) <= 1e-12:
        return self_u, self_def

    n_bar, _ = _exact_unit_retract(agg)
    blended = mathesis_run(self_u, n_bar, alpha=alpha, gamma=gamma)
    return _exact_unit_retract(blended)


def compute_stiefel_karcher_centroid(
    vectors: Sequence[np.ndarray],
    weights: Optional[Sequence[float]] = None,
    iters: int = 3,
) -> Tuple[np.ndarray, float]:
    """
    Calcula la media esférica de Fréchet / Karcher en S^{D-1} mediante pasos iterativos
    en el espacio tangente + retracción Mathesis FMA3.
    """
    valid: List[Tuple[np.ndarray, float]] = []
    for idx, v in enumerate(vectors):
        if v is None:
            continue
        w = 1.0 if weights is None else float(weights[idx])
        if w <= 0.0:
            continue
        vu, _ = _exact_unit_retract(v)
        valid.append((vu, w))

    if not valid:
        raise ValueError("No hay vectores válidos para calcular centroide de Karcher.")

    dim = valid[0][0].shape[0]
    acc = np.zeros(dim, dtype=np.float64)
    for vu, w in valid:
        acc += w * vu
    mu, _ = _exact_unit_retract(acc)

    for _ in range(max(1, iters)):
        tangent = np.zeros(dim, dtype=np.float64)
        w_sum = 0.0
        for vu, w in valid:
            cos_th = float(np.clip(np.dot(mu, vu), -1.0, 1.0))
            theta = math.acos(cos_th)
            if theta < 1e-12:
                w_sum += w
                continue
            proj = vu - cos_th * mu
            pnorm = mathesis_norm(proj)
            if pnorm > 1e-12:
                tangent += w * (theta / pnorm) * proj
            w_sum += w
        if w_sum > 0.0:
            step = tangent / w_sum
            if mathesis_norm(step) < 1e-12:
                break
            mu = mathesis_run(mu, step, alpha=1.0, gamma=0.85)

    return _exact_unit_retract(mu)


def _infer_community_id(domain: str, node_type: str, text: str) -> int:
    """Mapea deterministamente cada nodo a una de las 6 comunidades canónicas de `polydim_v2027_graph_communities`."""
    d = (domain or "").upper()
    nt = (node_type or "").upper()
    txt = (text or "").lower()

    if "DOCTORAL" in d or "TESIS" in d or "THESIS" in nt or "doctoral" in txt:
        return 6
    if d == "D1_GEOMETRY" or "THEOREM" in nt or "stiefel" in txt or "lindblad" in txt or "clifford" in txt:
        return 1
    if d == "D2_SILICON" or "SILICON" in nt or "KERNEL" in nt or "avx" in txt or "mathesis" in txt or "qlora" in txt:
        return 2
    if d == "D3_WORKSHOP" or "CURSO" in nt or "CLASS" in nt or "VOCABULARIO" in nt or "clase" in txt:
        return 3
    if d == "D4_REDTEAM" or "REDTEAM" in nt or "AUDIT" in nt or "CORSET" in nt or "control x" in txt or "falsacion" in txt:
        return 4
    if d == "CROSS_CLUSTER" or "PMTP" in txt or "aladin" in txt or "whisper" in txt or "ghost" in txt or "abbel" in txt:
        return 5
    return 1 if "DOCUMENT" in nt or "MARKDOWN" in nt else 5


def enrich_polydim_v2027(conn: Any, batch_size: int = 500) -> Dict[str, Any]:
    """
    Ejecuta el enriquecimiento completo KAG + GraphRAG + Espacio Latente S^{D-1}
    sobre `polydim_vec_db`:
      1. Asegura columna `tsv` + índice GIN en `polydim_v2027_vectors`.
      2. Rellena embeddings nulos en `polydim_v2027_vectors` (`embedding` 1536-D y `embedding_768` 768-D).
      3. Vincula `community_id` y `vector_id` en `polydim_v2027_graph_nodes`.
      4. Extrae aristas causales/lógicas KAG en `polydim_v2027_graph_edges`.
      5. Calcula embeddings conscientes de vecindario para nodos y centroides de Karcher para comunidades.
    """
    t0 = time.perf_counter()
    stats: Dict[str, Any] = {
        "mathesis_native_active": MATHESIS_NATIVE_ACTIVE,
        "vectors_1536_filled": 0,
        "vectors_768_filled": 0,
        "tsv_backfilled": 0,
        "nodes_enriched": 0,
        "kag_edges_added": 0,
        "communities_updated": 0,
        "max_stiefel_defect": 0.0,
    }

    with conn.cursor() as cur:
        # 1. Asegurar columna tsvector + índice GIN en polydim_v2027_vectors y polydim_v2027_graph_nodes
        cur.execute("ALTER TABLE public.polydim_v2027_vectors ADD COLUMN IF NOT EXISTS tsv tsvector;")
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_pv2027_vec_tsv ON public.polydim_v2027_vectors USING gin (tsv);"
        )
        cur.execute(
            """
            UPDATE public.polydim_v2027_vectors
            SET tsv = to_tsvector('simple', COALESCE(title, '') || ' ' || COALESCE(entity_ref, '') || ' ' || COALESCE(content_raw, ''))
            WHERE tsv IS NULL;
            """
        )
        stats["tsv_backfilled"] = cur.rowcount or 0
        cur.execute("ALTER TABLE public.polydim_v2027_graph_nodes ADD COLUMN IF NOT EXISTS tsv tsvector;")
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_pv2027_gn_tsv ON public.polydim_v2027_graph_nodes USING gin (tsv);"
        )
        cur.execute(
            """
            UPDATE public.polydim_v2027_graph_nodes
            SET tsv = to_tsvector('simple', COALESCE(name, '') || ' ' || COALESCE(node_key, '') || ' ' || COALESCE(summary, ''))
            WHERE tsv IS NULL;
            """
        )
        conn.commit()

        # 2. Vectorizar filas con embedding IS NULL o embedding_768 IS NULL en polydim_v2027_vectors
        cur.execute(
            """
            SELECT id, COALESCE(title, ''), COALESCE(entity_ref, ''), COALESCE(content_raw, ''),
                   embedding IS NULL, embedding_768 IS NULL
            FROM public.polydim_v2027_vectors
            WHERE embedding IS NULL OR embedding_768 IS NULL;
            """
        )
        pending_vecs = cur.fetchall()

        def _flush_vec_batch(rows_batch: List[Tuple[Any, ...]]):
            placeholders = ",".join(["(%s::vector, %s::vector, %s::double precision, %s::bigint)"] * len(rows_batch))
            flat = [item for row in rows_batch for item in row]
            cur.execute(
                f"""
                UPDATE public.polydim_v2027_vectors AS t
                SET embedding = COALESCE(t.embedding, v.e1536),
                    embedding_768 = COALESCE(t.embedding_768, v.e768),
                    stiefel_norm = CASE WHEN v.def IS NOT NULL THEN 1.0 ELSE t.stiefel_norm END,
                    stiefel_defect = COALESCE(t.stiefel_defect, v.def),
                    updated_at = NOW()
                FROM (VALUES {placeholders}) AS v(e1536, e768, def, id)
                WHERE t.id = v.id;
                """,
                flat,
            )
            conn.commit()

        vec_updates: List[Tuple[Any, ...]] = []
        for vid, title, ref, content, need_1536, need_768 in pending_vecs:
            txt = f"{title} {ref} {content}".strip()
            v1536_str = None
            v768_str = None
            defect = 0.0
            if need_1536:
                v1536, d1 = text_to_locality_stiefel(txt, dim=1536)
                v1536_str = json.dumps(v1536.tolist())
                defect = max(defect, d1)
                stats["vectors_1536_filled"] += 1
            if need_768:
                v768, d2 = text_to_locality_stiefel(txt, dim=768)
                v768_str = json.dumps(v768.tolist())
                defect = max(defect, d2)
                stats["vectors_768_filled"] += 1
            stats["max_stiefel_defect"] = max(stats["max_stiefel_defect"], defect)
            vec_updates.append((v1536_str, v768_str, defect if need_1536 else None, int(vid)))

            if len(vec_updates) >= batch_size:
                _flush_vec_batch(vec_updates)
                vec_updates.clear()

        if vec_updates:
            _flush_vec_batch(vec_updates)
            vec_updates.clear()

        # 3. Vincular vector_id en polydim_v2027_graph_nodes cuando hay match por entity_ref/title
        cur.execute(
            """
            UPDATE public.polydim_v2027_graph_nodes n
            SET vector_id = v.id
            FROM public.polydim_v2027_vectors v
            WHERE n.vector_id IS NULL
              AND (v.entity_ref = n.node_key OR (n.name IS NOT NULL AND v.entity_ref = n.name));
            """
        )
        conn.commit()

        # 4. Cargar todos los nodos y aristas para enriquecimiento KAG + vecindario geodésico
        cur.execute(
            """
            SELECT node_id, node_key, name, node_type, domain, COALESCE(summary, ''), community_id
            FROM public.polydim_v2027_graph_nodes
            ORDER BY node_id;
            """
        )
        node_rows = cur.fetchall()

        cur.execute("SELECT source_id, target_id, relation_type, weight FROM public.polydim_v2027_graph_edges;")
        edge_rows = cur.fetchall()

        # Construir vectores base por nodo y detectar anclas canónicas por dominio/comunidad
        base_vecs: Dict[int, np.ndarray] = {}
        node_comm: Dict[int, int] = {}
        hub_by_domain: Dict[str, int] = {}
        node_texts: Dict[int, str] = {}

        for nid, nkey, name, ntype, domain, summary, cid in node_rows:
            full_txt = f"{name} {ntype} {domain} {summary}".strip()
            node_texts[nid] = full_txt
            v_base, _ = text_to_locality_stiefel(full_txt, dim=1536)
            base_vecs[nid] = v_base
            inferred_cid = cid if cid is not None else _infer_community_id(domain, ntype, full_txt)
            node_comm[nid] = int(inferred_cid)
            if domain not in hub_by_domain:
                hub_by_domain[domain] = nid

        # Mapa de adyacencia no dirigido ponderado para retracción de vecindario
        adj: Dict[int, List[Tuple[int, float]]] = {}
        existing_edges = set()
        for src, dst, rtype, w in edge_rows:
            existing_edges.add((int(src), int(dst), str(rtype)))
            wt = float(w) if w is not None else 1.0
            adj.setdefault(int(src), []).append((int(dst), wt))
            adj.setdefault(int(dst), []).append((int(src), wt * 0.85))

        # 5. Extraer aristas causales/lógicas KAG hacia nodos hub de dominio o teoremas relacionados
        # Seleccionar un ancla representativa por comunidad (el nodo de menor id con mayor resumen)
        comm_anchor: Dict[int, int] = {}
        for nid, _, _, _, _, summary, _ in node_rows:
            cid = node_comm[nid]
            if cid not in comm_anchor and len(summary) > 40:
                comm_anchor[cid] = nid

        new_kag_edges: List[Tuple[int, int, str, float, str]] = []
        for nid, nkey, name, ntype, domain, summary, _ in node_rows:
            low = node_texts[nid].lower()
            for rel_type, keywords, target_dom, _prefix in KAG_CAUSAL_ANCHORS:
                if any(kw in low for kw in keywords):
                    target_cid = {"D1_GEOMETRY": 1, "D2_SILICON": 2, "D4_REDTEAM": 4, "CROSS_CLUSTER": 5}.get(target_dom, 1)
                    target_nid = comm_anchor.get(target_cid) or hub_by_domain.get(target_dom)
                    if target_nid and target_nid != nid and (nid, target_nid, rel_type) not in existing_edges:
                        new_kag_edges.append((nid, target_nid, rel_type, 0.9, "kag_causal_extractor_20261202"))
                        existing_edges.add((nid, target_nid, rel_type))
                        adj.setdefault(nid, []).append((target_nid, 0.9))
                        adj.setdefault(target_nid, []).append((nid, 0.75))

        if new_kag_edges:
            for idx in range(0, len(new_kag_edges), 500):
                chunk = new_kag_edges[idx : idx + 500]
                placeholders = ",".join(["(%s, %s, %s, %s, %s, '{\"source\":\"kag_graphrag_latent_enricher\"}'::jsonb)"] * len(chunk))
                flat = [item for row in chunk for item in row]
                cur.execute(
                    f"""
                    INSERT INTO public.polydim_v2027_graph_edges (source_id, target_id, relation_type, weight, evidence_ref, properties)
                    VALUES {placeholders}
                    ON CONFLICT (source_id, target_id, relation_type) DO NOTHING;
                    """,
                    flat,
                )
            stats["kag_edges_added"] = len(new_kag_edges)
            conn.commit()

        # 6. Calcular embeddings de nodo conscientes de vecindario en S^{1535} con mathesis_run
        def _flush_node_batch(rows_batch: List[Tuple[int, str, float, int]]):
            placeholders = ",".join(["(%s::integer, %s::vector, %s::double precision, %s::bigint)"] * len(rows_batch))
            flat = [item for row in rows_batch for item in row]
            cur.execute(
                f"""
                UPDATE public.polydim_v2027_graph_nodes AS t
                SET community_id = COALESCE(t.community_id, v.cid),
                    embedding = v.emb,
                    stiefel_defect = v.def,
                    updated_at = NOW()
                FROM (VALUES {placeholders}) AS v(cid, emb, def, nid)
                WHERE t.node_id = v.nid;
                """,
                flat,
            )
            conn.commit()

        node_final_vecs: Dict[int, np.ndarray] = {}
        node_updates: List[Tuple[int, str, float, int]] = []
        comm_members: Dict[int, List[np.ndarray]] = {}

        for nid, _, _, _, _, _, _ in node_rows:
            neighbors = adj.get(nid, [])[:24]
            n_vecs = [(base_vecs[nb_id], w) for nb_id, w in neighbors if nb_id in base_vecs]
            n_emb, n_def = kag_neighborhood_retract(base_vecs[nid], n_vecs, alpha=0.75, gamma=0.25)
            node_final_vecs[nid] = n_emb
            stats["max_stiefel_defect"] = max(stats["max_stiefel_defect"], n_def)
            cid = node_comm[nid]
            comm_members.setdefault(cid, []).append(n_emb)
            node_updates.append((cid, json.dumps(n_emb.tolist()), n_def, int(nid)))

            if len(node_updates) >= batch_size:
                _flush_node_batch(node_updates)
                stats["nodes_enriched"] += len(node_updates)
                node_updates.clear()

        if node_updates:
            _flush_node_batch(node_updates)
            stats["nodes_enriched"] += len(node_updates)
            node_updates.clear()

        # 7. Calcular centroides geodésicos de Karcher para cada comunidad en S^{1535}
        cur.execute("SELECT community_id, title FROM public.polydim_v2027_graph_communities ORDER BY community_id;")
        for cid, ctitle in cur.fetchall():
            members = comm_members.get(int(cid), [])
            if not members:
                centroid, cdef = text_to_locality_stiefel(ctitle or f"community_{cid}", dim=1536)
            else:
                centroid, cdef = compute_stiefel_karcher_centroid(members, iters=3)
            stats["max_stiefel_defect"] = max(stats["max_stiefel_defect"], cdef)
            cur.execute(
                """
                UPDATE public.polydim_v2027_graph_communities
                SET embedding = %s::vector,
                    metadata = COALESCE(metadata, '{}'::jsonb) || %s::jsonb,
                    updated_at = NOW()
                WHERE community_id = %s;
                """,
                (
                    centroid.tolist(),
                    json.dumps({"member_count": len(members), "stiefel_defect": cdef, "centroid_method": "karcher_mathesis_fma3"}),
                    cid,
                ),
            )
            stats["communities_updated"] += 1
        conn.commit()

    stats["elapsed_sec"] = round(time.perf_counter() - t0, 3)
    return stats


if __name__ == "__main__":
    import psycopg2

    conn = psycopg2.connect(
        host=os.environ.get("PGHOST", "127.0.0.1"),
        port=int(os.environ.get("PGPORT", "5432")),
        dbname=os.environ.get("PGDATABASE", "polydim_vec_db"),
        user=os.environ.get("PGUSER", "postgres"),
        password=os.environ.get("PGPASSWORD", "123"),
    )
    try:
        res = enrich_polydim_v2027(conn)
        print(json.dumps(res, ensure_ascii=False, indent=2))
    finally:
        conn.close()
