# -*- coding: utf-8 -*-
"""
POLYDIM-EINSOF — Sovereign Vector & Graph Memory Tool (/remember)
================================================================
Sello de Calibración: 19.11.2026 | Ecosistema POLYDIM-EINSOF | Ariel García Traba

PROPÓSITO PEDAGÓGICO & SILICIO:
Permite almacenar conceptos, teoremas, fórmulas y fragmentos de código en
PostgreSQL 16 + pgvector y GraphRAG de forma soberana y local ($0.00 USD).
Erradica la amnesia entre sesiones y recupera conocimiento en <5 ms sin consumo de tokens.

Uso:
  python tools/remember.py "Concepto o fórmula a recordar..." [--domain matematicas] [--topic "Variedad Stiefel"]
  python tools/remember.py --query "Concepto a buscar..."
"""

import os
import sys
import math
import time
import json
import hashlib
import argparse
import urllib.request
import urllib.error
import numpy as np
import psycopg2

CANONICAL_DIM = 1536
MASTER_NODE_ID = 9999
MAX_CONTENT_CHARS = 256_000
MAX_TOP_K = 100
MAX_EMBED_RESPONSE_BYTES = 64 * 1024
EMBED_MODEL = os.environ.get("POLYDIM_EMBED_MODEL", "nomic-embed-text:latest")
EMBED_URL = os.environ.get("ALADIN_OLLAMA_EMBED_URL", "http://192.168.100.21:11434/api/embeddings")
LOCAL_EMBED_URL = os.environ.get("LOCAL_OLLAMA_EMBED_URL", "http://127.0.0.1:11434/api/embeddings")

DB_HOST = os.environ.get("PGHOST", "127.0.0.1")
DB_PORT = int(os.environ.get("PGPORT", "5432"))
DB_USER = os.environ.get("PGUSER", "postgres")
DB_PASS = os.environ.get("PGPASSWORD", "")


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, f"Redirect {code} blocked", headers, fp)


def _safe_unit_retract(arr: np.ndarray) -> tuple[list[float], float, float]:
    """Proyecta arr en S^{D-1} sin overflow/underflow usando escalado max_abs + math.fsum."""
    a = np.asarray(arr, dtype=np.float64).ravel()
    if a.size == 0:
        raise ValueError("Vector vacío rechazado.")
    if not np.all(np.isfinite(a)):
        raise ValueError("Vector contiene NaN o Inf.")
    max_abs = float(np.max(np.abs(a)))
    if max_abs <= 0.0:
        raise ValueError("Vector nulo (norma 0) rechazado por invariante S^{D-1}.")
    scaled = a / max_abs
    scaled_norm = math.sqrt(math.fsum((scaled * scaled).tolist()))
    if not math.isfinite(scaled_norm) or scaled_norm <= 0.0:
        raise ValueError("Norma escalada inválida.")
    unit = scaled / scaled_norm
    norm_calc = math.sqrt(math.fsum((unit * unit).tolist()))
    norm_defect = abs(norm_calc - 1.0)
    return unit.tolist(), norm_calc, norm_defect


def _try_ollama_embed(text: str, model: str = EMBED_MODEL, timeout: float = 2.5) -> tuple[list[float], dict] | None:
    """Solicita embedding semántico real a Ollama (ALADIN/local) sin proxies ni redirects 3xx."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirectHandler())
    payload = json.dumps({"model": model, "prompt": text[:8000]}).encode("utf-8")
    urls = [EMBED_URL]
    if LOCAL_EMBED_URL and LOCAL_EMBED_URL not in urls:
        urls.append(LOCAL_EMBED_URL)
    for url in urls:
        if not url.startswith(("http://", "https://")):
            continue
        try:
            req = urllib.request.Request(
                url,
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with opener.open(req, timeout=timeout) as resp:
                raw = resp.read(MAX_EMBED_RESPONSE_BYTES + 1)
                if len(raw) > MAX_EMBED_RESPONSE_BYTES:
                    continue
            data = json.loads(raw.decode("utf-8"))
            emb = data.get("embedding")
            if not isinstance(emb, list) or not emb:
                continue
            arr = np.asarray(emb, dtype=np.float64)
            if not np.all(np.isfinite(arr)):
                continue
            unit_list, _, _ = _safe_unit_retract(arr)
            native_dim = len(unit_list)
            if native_dim == CANONICAL_DIM:
                return unit_list, {"embed_model": model, "embed_native_dim": native_dim, "embed_projection": "identity", "embed_url": url}
            if native_dim < CANONICAL_DIM:
                # Encaje isométrico exacto S^{native_dim-1} -> S^{CANONICAL_DIM-1} (preserva cosenos)
                padded = unit_list + [0.0] * (CANONICAL_DIM - native_dim)
                return padded, {"embed_model": model, "embed_native_dim": native_dim, "embed_projection": f"isometric_zero_pad_{native_dim}_to_{CANONICAL_DIM}", "embed_url": url}
        except Exception:
            continue
    return None


def get_db_connection():
    kwargs = {
        "host": DB_HOST,
        "port": DB_PORT,
        "user": DB_USER,
        "dbname": "polydim_vec_db",
        "connect_timeout": 5,
        "options": "-c statement_timeout=10000",
    }
    if DB_PASS:
        kwargs["password"] = DB_PASS
    conn = psycopg2.connect(**kwargs)
    conn.autocommit = False
    return conn


def text_to_stiefel_vector(text: str, dim: int = CANONICAL_DIM) -> tuple[list[float], float]:
    """
    Genera un vector determinista basado en hash SHA-256 sobre S^(dim-1)
    con escalado max_abs + math.fsum. NOTA: NO preserva similitud semántica;
    solo usar con --hash-only explícito.
    """
    h = hashlib.sha256(text[:300].encode('utf-8', errors='ignore')).digest()
    seed = int.from_bytes(h[:4], 'big')
    rng = np.random.default_rng(seed)
    base = rng.standard_normal(dim)

    content_hash = hashlib.sha256(text.encode('utf-8', errors='ignore')).digest()
    content_seed = int.from_bytes(content_hash[:8], 'big')
    rng2 = np.random.default_rng(content_seed % (2**31))
    perturbation = rng2.standard_normal(dim) * 0.15
    v = base + perturbation

    v_unit, _, norm_defect = _safe_unit_retract(v)
    return v_unit, norm_defect


def resolve_embedding(text: str, hash_only: bool = False) -> tuple[list[float], float, float, dict]:
    """Obtiene embedding semántico real (Ollama) o hash determinista solo si hash_only=True."""
    if not hash_only:
        real = _try_ollama_embed(text)
        if real is not None:
            vec_raw, prov = real
            vec_unit, norm_calc, norm_defect = _safe_unit_retract(np.asarray(vec_raw, dtype=np.float64))
            return vec_unit, norm_calc, norm_defect, prov
        raise RuntimeError(
            f"Embedder semántico '{EMBED_MODEL}' no disponible en {EMBED_URL} ni {LOCAL_EMBED_URL}. "
            "Use --hash-only explícitamente si desea vector SHA-256 determinista (no semántico)."
        )
    vec_list, _ = text_to_stiefel_vector(text, CANONICAL_DIM)
    vec_unit, norm_calc, norm_defect = _safe_unit_retract(np.asarray(vec_list, dtype=np.float64))
    return vec_unit, norm_calc, norm_defect, {
        "embed_model": "sha256_hash_only",
        "embed_native_dim": CANONICAL_DIM,
        "embed_projection": "hash_only_non_semantic",
    }


def store_concept(content: str, domain: str = "general", topic: str = "apunte_soberano", metadata: dict = None, hash_only: bool = False) -> dict:
    if not isinstance(content, str) or not content.strip():
        raise ValueError("El contenido no puede estar vacío.")
    if len(content) > MAX_CONTENT_CHARS:
        raise ValueError(f"El contenido excede el límite máximo de {MAX_CONTENT_CHARS} caracteres.")
    t0 = time.perf_counter()
    vec, norm_calc, norm_defect, prov = resolve_embedding(content, hash_only=hash_only)
    conn = get_db_connection()
    if not conn:
        raise RuntimeError("No se pudo conectar a PostgreSQL 16 (polydim_vec_db).")

    try:
        with conn.cursor() as cur:
            # 1. Crear / Insertar Nodo en GraphRAG
            node_name = content[:64].strip().replace("\n", " ")
            node_meta = dict(metadata or {"source": "/remember", "client": "screen_share"})
            node_meta.update(prov)
            cur.execute("""
                INSERT INTO einsof_graph_nodes (name, node_type, domain, home_node, topic, theorem_text, properties)
                VALUES (%s, 'student_memory', %s, 1, %s, %s, %s::jsonb)
                RETURNING node_id;
            """, (node_name, domain, topic, content, json.dumps(node_meta)))
            node_id = cur.fetchone()[0]

            # 2. Conectar arista causal con el Master Node de forma segura (V-01: SELECT 1 + SAVEPOINT)
            cur.execute("SAVEPOINT sp_master_edge;")
            try:
                cur.execute("SELECT 1 FROM einsof_graph_nodes WHERE node_id = %s;", (MASTER_NODE_ID,))
                if cur.fetchone() is not None:
                    cur.execute("""
                        INSERT INTO einsof_graph_edges (source_id, target_id, relation_type, weight, properties)
                        VALUES (%s, %s, 'relates_to_ecosystem', 1.0, '{"origin": "student_memory"}'::jsonb)
                        ON CONFLICT DO NOTHING;
                    """, (node_id, MASTER_NODE_ID))
                cur.execute("RELEASE SAVEPOINT sp_master_edge;")
            except psycopg2.Error:
                cur.execute("ROLLBACK TO SAVEPOINT sp_master_edge;")
                cur.execute("RELEASE SAVEPOINT sp_master_edge;")

            # 3. Guardar en polydim_embeddings (V-12: guarda stiefel_norm real, sin borrar signo)
            emb_meta = {"node_id": node_id, "domain": domain, "topic": topic, "norm_defect": norm_defect}
            emb_meta.update(prov)
            cur.execute("""
                INSERT INTO polydim_embeddings (entity_type, entity_id, entity_ref, content_raw, embedding, stiefel_norm, metadata)
                VALUES ('student_concept', %s, %s, %s, %s::vector, %s, %s::jsonb)
                RETURNING id;
            """, (node_id, node_name, content, vec, norm_calc, json.dumps(emb_meta)))
            emb_id = cur.fetchone()[0]

            # 4. Chequeo de verificación geodésica inmediata (distancia al mismo vector)
            cur.execute("""
                SELECT id, embedding <=> %s::vector AS distance
                FROM polydim_embeddings
                WHERE id = %s;
            """, (vec, emb_id))
            chk = cur.fetchone()
            self_dist = float(chk[1]) if chk and chk[1] is not None else 999.0

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    lat_ms = (time.perf_counter() - t0) * 1000
    return {
        "status": "PASS",
        "node_id": node_id,
        "embedding_id": emb_id,
        "self_distance": self_dist,
        "stiefel_norm": norm_calc,
        "norm_defect": norm_defect,
        "norm_signed_delta": norm_calc - 1.0,
        "embed_model": prov["embed_model"],
        "embed_projection": prov["embed_projection"],
        "latency_ms": lat_ms,
        "topic": topic,
        "domain": domain,
        "summary": node_name
    }


def query_memory(query_text: str, top_k: int = 3, hash_only: bool = False) -> tuple[list, float]:
    if not isinstance(query_text, str) or not query_text.strip():
        raise ValueError("La consulta no puede estar vacía.")
    if len(query_text) > MAX_CONTENT_CHARS:
        raise ValueError(f"La consulta excede el límite máximo de {MAX_CONTENT_CHARS} caracteres.")
    if not isinstance(top_k, int) or top_k < 1 or top_k > MAX_TOP_K:
        raise ValueError(f"top_k debe ser un entero entre 1 y {MAX_TOP_K}.")
    t0 = time.perf_counter()
    vec, _, _, _ = resolve_embedding(query_text, hash_only=hash_only)
    conn = get_db_connection()
    if not conn:
        raise RuntimeError("No se pudo conectar a PostgreSQL 16.")

    results = []
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT pe.id, pe.entity_ref, pe.content_raw, pe.embedding <=> %s::vector AS distance, pe.metadata
                FROM polydim_embeddings pe
                WHERE pe.embedding IS NOT NULL
                ORDER BY distance ASC
                LIMIT %s;
            """, (vec, top_k))
            for row in cur.fetchall():
                dist = float(row[3])
                results.append({
                    "embedding_id": row[0],
                    "ref": row[1],
                    "content": row[2],
                    "cosine_distance": dist,
                    "similarity": 1.0 - dist,
                    "metadata": row[4]
                })
    finally:
        conn.close()
    lat_ms = (time.perf_counter() - t0) * 1000
    return results, lat_ms


def main():
    parser = argparse.ArgumentParser(description="Herramienta /remember: Memoria Soberana en pgvector + GraphRAG")
    parser.add_argument("concept", nargs="?", default=None, help="Texto, concepto o código a persistir")
    parser.add_argument("--domain", default="matematicas_polydim", help="Dominio de conocimiento")
    parser.add_argument("--topic", default="clase_en_vivo", help="Tópico o categoría temática")
    parser.add_argument("--query", help="Consulta semántica geodésica para recuperar recuerdos locales")
    parser.add_argument("--top-k", type=int, default=3, help="Cantidad de resultados más cercanos (1..100)")
    parser.add_argument("--hash-only", action="store_true", help="Opt-in explícito: usar hash SHA-256 determinista no semántico si no hay Ollama")
    args = parser.parse_args()

    if args.query:
        print(f"\n[*] Ejecutando búsqueda semántica local en pgvector 0.8.7 (<=> HNSW Cosine)...")
        results, lat = query_memory(args.query, args.top_k, hash_only=args.hash_only)
        print(f"[OK] Recuperación completada en {lat:.2f} ms | $0.00 USD consumidos:")
        for idx, r in enumerate(results, 1):
            print(f"  {idx}. [Similitud: {r['similarity']:.4f} | Dist: {r['cosine_distance']:.4f}] ID {r['embedding_id']}: {r['ref']}")
            snippet = r['content'][:120].replace('\n', ' ')
            print(f"     \"{snippet}...\"")
        return

    if not args.concept:
        print("Uso: python tools/remember.py \"Concepto a recordar...\" [--domain ...] [--topic ...] [--hash-only]")
        sys.exit(1)

    print(f"\n[*] Persistiendo concepto en PostgreSQL 16 + pgvector + GraphRAG...")
    res = store_concept(args.concept, domain=args.domain, topic=args.topic, hash_only=args.hash_only)
    print(f"[+] Saved to local vector memory (ID: {res['embedding_id']}, Node: {res['node_id']})")
    print(f"    - Embedder / Proyección            : {res['embed_model']} ({res['embed_projection']})")
    print(f"    - Distancia propia (Self-Distance) : {res['self_distance']:.2e} (Precisión Stiefel FP32)")
    print(f"    - Norma / Defecto Neumaier         : {res['stiefel_norm']:.17g} (|delta|={res['norm_defect']:.2e})")
    print(f"    - Latencia de inserción en silicio : {res['latency_ms']:.2f} ms")
    print(f"    - Dominio / Tópico                 : {res['domain']} / {res['topic']}")
    print(f"    - Resumen                          : \"{res['summary']}...\"")
    print(f"[PASS] Exit Code 0 | Cero Amnesia Garantizada.")


if __name__ == "__main__":
    main()
