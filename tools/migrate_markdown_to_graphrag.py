# -*- coding: utf-8 -*-
"""
POLYDIM-EINSOF — Migrador e Ingestor Universal de Markdown a pgvector & GraphRAG
================================================================================
Sello de Calibración: 19.11.2026 | Ecosistema POLYDIM-EINSOF | Ariel García Traba

PROPÓSITO:
Permite a la IA del alumno escanear, parsear e ingestar automáticamente cualquier
archivo `.md` (documentación, tesis, apuntes de clase, especificaciones) en:
  1. pgvector: tabla `polydim_embeddings` (vector de 1536 dimensiones sobre Stiefel S^1535)
  2. GraphRAG: tablas `einsof_graph_nodes` y `einsof_graph_edges` con relaciones causales.

IDEMPOTENCIA Y ACTUALIZACIÓN:
- Si un archivo `.md` es editado o modificado, detecta el cambio por hash SHA-256 y
  actualiza el nodo y el vector sin duplicar registros ni romper las aristas del grafo.
"""

import os
import sys
import re
import time
import json
import hashlib
import argparse
from pathlib import Path
from typing import Optional
import numpy as np

# Dimension canónica del espacio latente Stiefel
CANONICAL_DIM = 1536
MASTER_NODE_ID = 9999 # Nodo Raíz Ecosistema Einsof

DB_HOST = os.environ.get("PGHOST", "127.0.0.1")
DB_PORT = int(os.environ.get("PGPORT", "5432"))
DB_USER = os.environ.get("PGUSER", "postgres")
DB_PASS = os.environ.get("PGPASSWORD")


def get_connection():
    import psycopg2
    kwargs = dict(
        host=DB_HOST,
        port=DB_PORT,
        user=DB_USER,
        dbname="polydim_vec_db",
        connect_timeout=3,
    )
    if DB_PASS is not None:
        kwargs["password"] = DB_PASS
    conn = psycopg2.connect(**kwargs)
    conn.autocommit = False
    return conn


def text_to_stiefel_vector(text: str, dim: int = CANONICAL_DIM) -> np.ndarray:
    """
    Reutiliza la proyección determinista preservadora de localidad de `kag_graphrag_latent_enricher`
    para eliminar el silo vectorial incompatible entre migración Markdown y búsqueda KAG.
    """
    tools_dir = str(Path(__file__).resolve().parent)
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    from kag_graphrag_latent_enricher import text_to_locality_stiefel

    vec, _ = text_to_locality_stiefel(text, dim=dim)
    return vec


def parse_markdown_sections(filepath: Path) -> list:
    """
    Divide un archivo Markdown en secciones semánticas respetando la jerarquía de títulos (#, ##, ###).
    """
    with open(filepath, 'r', encoding='utf-8', errors='replace') as f:
        content = f.read()

    lines = content.split('\n')
    sections = []
    current_title = filepath.stem.replace('_', ' ').title()
    current_lines = []
    header_regex = re.compile(r'^(#{1,3})\s+(.+)$')

    for line in lines:
        match = header_regex.match(line)
        if match:
            if current_lines:
                text_chunk = '\n'.join(current_lines).strip()
                if len(text_chunk) > 30:
                    sections.append({
                        "title": current_title,
                        "content": text_chunk,
                        "file": filepath.name,
                        "rel_path": str(filepath)
                    })
                current_lines = []
            current_title = match.group(2).strip()
        current_lines.append(line)

    if current_lines:
        text_chunk = '\n'.join(current_lines).strip()
        if len(text_chunk) > 30:
            sections.append({
                "title": current_title,
                "content": text_chunk,
                "file": filepath.name,
                "rel_path": str(filepath)
            })

    # Si el archivo no tiene títulos o es corto, tratar como una única sección
    if not sections and len(content.strip()) > 30:
        sections.append({
            "title": filepath.stem,
            "content": content.strip(),
            "file": filepath.name,
            "rel_path": str(filepath)
        })

    return sections


def _canonical_rel_key(filepath: Path, root_dir: Optional[Path] = None) -> tuple[str, str]:
    """Resuelve root y archivo, bloquea escapes por symlink y devuelve (rel_posix, rel_key_casefold)."""
    fp_res = filepath.resolve()
    root_res = (root_dir if root_dir is not None else filepath.parent).resolve()
    if not fp_res.is_relative_to(root_res):
        raise ValueError(f"Symlink/ruta fuera de la raíz permitida: {filepath} -> {fp_res} (root={root_res})")
    rel_posix = fp_res.relative_to(root_res).as_posix()
    return rel_posix, rel_posix.casefold()


def ingest_file(filepath: Path, conn, root_dir: Optional[Path] = None) -> int:
    """
    Ingesta o actualiza un archivo Markdown en pgvector y GraphRAG con identidad canónica
    por ruta relativa POSIX (inmune a homónimos), contención de symlinks y SAVEPOINT.
    """
    rel_posix, rel_key = _canonical_rel_key(filepath, root_dir=root_dir)
    fp_res = filepath.resolve()
    raw_bytes = fp_res.read_bytes()
    file_hash = hashlib.sha256(raw_bytes).hexdigest()
    doc_hash16 = hashlib.sha256(rel_key.encode('utf-8')).hexdigest()[:16]
    doc_node_name = f"DOC:{doc_hash16}"

    sections = parse_markdown_sections(fp_res)
    ingested_count = 0

    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT node_id, properties->>'file_hash' FROM einsof_graph_nodes WHERE name = %s ORDER BY node_id;",
                (doc_node_name,),
            )
            existing = cur.fetchone()
            if existing and existing[1] == file_hash:
                return 0

            props_json = json.dumps({
                "filepath": str(fp_res),
                "file": fp_res.name,
                "rel_path": rel_posix,
                "rel_path_key": rel_key,
                "file_hash": file_hash,
                "updated_at": time.time(),
            })

            if existing:
                doc_node_id = existing[0]
                cur.execute(
                    """
                    UPDATE einsof_graph_nodes
                    SET topic = %s, theorem_text = %s, properties = %s::jsonb
                    WHERE node_id = %s;
                    """,
                    (rel_posix, f"Documento canónico {rel_posix}", props_json, doc_node_id),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO einsof_graph_nodes (name, node_type, domain, topic, theorem_text, properties)
                    VALUES (%s, 'markdown_document', 'DOCUMENTATION', %s, %s, %s::jsonb)
                    RETURNING node_id;
                    """,
                    (doc_node_name, rel_posix, f"Documento canónico {rel_posix}", props_json),
                )
                row = cur.fetchone()
                doc_node_id = row[0] if row else None

            # Limpiar SOLO secciones/vectores pertenecientes a esta ruta relativa canónica (jamás por basename)
            cur.execute("DELETE FROM polydim_embeddings WHERE metadata->>'rel_path_key' = %s;", (rel_key,))
            cur.execute(
                "DELETE FROM einsof_graph_nodes WHERE node_type = 'markdown_section' AND properties->>'rel_path_key' = %s;",
                (rel_key,),
            )

            if not sections:
                conn.commit()
                return 0

            # Conectar el documento al nodo maestro del ecosistema si existe, protegido con SAVEPOINT
            if doc_node_id:
                cur.execute("SAVEPOINT sp_master_edge;")
                try:
                    cur.execute("SELECT 1 FROM einsof_graph_nodes WHERE node_id = %s;", (MASTER_NODE_ID,))
                    if cur.fetchone() is not None:
                        cur.execute(
                            """
                            INSERT INTO einsof_graph_edges (source_id, target_id, relation_type, weight, properties)
                            VALUES (%s, %s, 'DOCUMENTED_IN', 1.0, '{"origin": "markdown_migration"}'::jsonb)
                            ON CONFLICT (source_id, target_id, relation_type) DO NOTHING;
                            """,
                            (doc_node_id, MASTER_NODE_ID),
                        )
                    cur.execute("RELEASE SAVEPOINT sp_master_edge;")
                except Exception:
                    cur.execute("ROLLBACK TO SAVEPOINT sp_master_edge;")
                    cur.execute("RELEASE SAVEPOINT sp_master_edge;")

            # 2. Ingestar cada sección como chunk vectorial y nodo hijo
            for idx, sec in enumerate(sections):
                chunk_hash = hashlib.sha256(sec["content"].encode('utf-8')).hexdigest()
                sec_node_name = f"SEC:{doc_hash16}:{idx:03d}_{sec['title'][:24]}"

                # Generar embedding Stiefel continuo S^1535 con localidad compartida KAG
                vec = text_to_stiefel_vector(sec["content"], dim=CANONICAL_DIM)
                vec_json = json.dumps(vec.tolist())

                # Inserción en GraphRAG (einsof_graph_nodes)
                cur.execute("""
                    INSERT INTO einsof_graph_nodes (name, node_type, domain, topic, theorem_text, properties)
                    VALUES (%s, 'markdown_section', 'DOCUMENTATION', %s, %s, %s)
                    RETURNING node_id;
                """, (sec_node_name, sec["title"], sec["content"][:500], json.dumps({
                    "file": fp_res.name,
                    "rel_path": rel_posix,
                    "rel_path_key": rel_key,
                    "section_idx": idx,
                    "chunk_hash": chunk_hash
                })))
                sec_node_id = cur.fetchone()[0]

                # Conectar arista: Documento -> Sección
                if doc_node_id and sec_node_id:
                    cur.execute("""
                        INSERT INTO einsof_graph_edges (source_id, target_id, relation_type, weight, properties)
                        VALUES (%s, %s, 'CONTAINS_SECTION', 1.0, '{"weight": 1.0}'::jsonb)
                        ON CONFLICT (source_id, target_id, relation_type) DO NOTHING;
                    """, (doc_node_id, sec_node_id))

                # Inserción en pgvector (polydim_embeddings) como literal JSON vector estándar
                cur.execute("""
                    INSERT INTO polydim_embeddings (entity_type, entity_id, entity_ref, content_raw, embedding, stiefel_norm, metadata)
                    VALUES ('markdown_chunk', %s, %s, %s, %s::vector, 1.0, %s);
                """, (sec_node_id, sec_node_name, sec["content"], vec_json, json.dumps({
                    "file": fp_res.name,
                    "rel_path": rel_posix,
                    "rel_path_key": rel_key,
                    "title": sec["title"],
                    "chunk_hash": chunk_hash
                })))
                ingested_count += 1

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return ingested_count


_EXCLUDED_DIR_NAMES = {"_HISTORICO", "venv", ".venv", "build", "__pycache__"}


def _discover_markdown_files(target_path: Path) -> list[Path]:
    """Enumera `.md` filtrando ocultos solo en la ruta relativa al root y bloqueando symlinks externos."""
    root_res = (target_path.parent if target_path.is_file() else target_path).resolve()
    if target_path.is_file():
        candidates = [target_path] if target_path.suffix.lower() == ".md" else []
    elif target_path.is_dir():
        candidates = sorted(target_path.glob("**/*.md"))
    else:
        return []

    kept: list[Path] = []
    for f in candidates:
        try:
            f_res = f.resolve()
            if not f_res.is_relative_to(root_res):
                continue
            rel_parts = f_res.relative_to(root_res).parts
        except Exception:
            continue
        dir_parts = rel_parts[:-1]
        fname = rel_parts[-1] if rel_parts else ""
        if fname.startswith(".") or any(p.startswith(".") or p in _EXCLUDED_DIR_NAMES for p in dir_parts):
            continue
        kept.append(f)
    return kept


def scan_and_migrate(target_path: Path, conn) -> int:
    print(f"[*] Escaneando archivos Markdown en: {target_path}...")
    if not target_path.exists():
        print(f"[X] Ruta no encontrada: {target_path}")
        return 1
    root_res = (target_path.parent if target_path.is_file() else target_path).resolve()
    md_files = _discover_markdown_files(target_path)

    print(f"[*] Total de archivos Markdown encontrados: {len(md_files)}")
    total_chunks = 0
    failed = 0
    t0 = time.perf_counter()

    for idx, f in enumerate(md_files):
        try:
            chunks = ingest_file(f, conn, root_dir=root_res)
            total_chunks += chunks
            print(f"  [{idx+1}/{len(md_files)}] {f.name:<40} -> {chunks} secciones ingestadas.")
        except Exception as e:
            failed += 1
            conn.rollback()
            print(f"  [X] Error en {f.name}: {e}")

    dt = time.perf_counter() - t0
    print("\n" + "=" * 70)
    print(f"  MIGRACION COMPLETADA: {len(md_files)} archivos | {total_chunks} secciones | fallos={failed} en {dt:.2f} s")
    print("=" * 70 + "\n")
    return failed


def print_status(conn):
    cur = conn.cursor()
    cur.execute("SELECT count(*) FROM polydim_embeddings WHERE entity_type = 'markdown_chunk';")
    n_chunks = cur.fetchone()[0]
    cur.execute("SELECT count(*) FROM einsof_graph_nodes WHERE node_type IN ('markdown_document', 'markdown_section');")
    n_nodes = cur.fetchone()[0]
    cur.execute("SELECT count(*) FROM einsof_graph_edges WHERE relation_type IN ('CONTAINS_SECTION', 'DOCUMENTED_IN');")
    n_edges = cur.fetchone()[0]
    print("\n" + "=" * 70)
    print("  ESTADO DE PERSISTENCIA GRAPHRAG & PGVECTOR (MARKDOWN)")
    print("=" * 70)
    print(f"  Vectores en polydim_embeddings (chunks) : {n_chunks}")
    print(f"  Nodos en einsof_graph_nodes             : {n_nodes}")
    print(f"  Aristas en einsof_graph_edges           : {n_edges}")
    print("=" * 70 + "\n")


def main():
    parser = argparse.ArgumentParser(description="Migrador Universal de Markdown a pgvector y GraphRAG")
    parser.add_argument("--dir", type=str, help="Directorio con archivos .md para escanear y migrar")
    parser.add_argument("--file", type=str, help="Archivo .md específico para migrar")
    parser.add_argument("--all", action="store_true", help="Migra todos los .md de docs/, teoria/ y raíz")
    parser.add_argument("--status", action="store_true", help="Muestra el estado de nodos y vectores ingestados")
    args = parser.parse_args()

    conn = get_connection()
    if not conn:
        print("[X] Error: No se pudo conectar a PostgreSQL `polydim_vec_db`.")
        sys.exit(1)

    total_failed = 0
    if args.status:
        print_status(conn)
    elif args.file:
        total_failed += scan_and_migrate(Path(args.file).resolve(), conn)
    elif args.dir:
        total_failed += scan_and_migrate(Path(args.dir).resolve(), conn)
    elif args.all:
        base_dir = Path(__file__).resolve().parent.parent
        for sub in ["docs", "teoria"]:
            p = base_dir / sub
            if p.exists():
                total_failed += scan_and_migrate(p, conn)
        for root_md in base_dir.glob("*.md"):
            total_failed += scan_and_migrate(root_md, conn)
    else:
        print_status(conn)
    if total_failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
