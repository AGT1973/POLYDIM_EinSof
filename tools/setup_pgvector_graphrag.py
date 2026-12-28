# -*- coding: utf-8 -*-
"""
POLYDIM-EINSOF — Auto-Instalador y Verificador de pgvector y GraphRAG (Estándar 2030)
=====================================================================================
Sello de Calibración: 19.11.2026 | Ecosistema POLYDIM-EINSOF | Ariel García Traba

PROPÓSITO DE SILICIO:
Permite que cualquier IA (Google Antigravity, Cursor, Claude Code, Windsurf) configure
autónomamente la persistencia sin amnesia del alumno:
  1. Base de datos activa: `polydim_active_db` (active_vault, checkpoints, telemetría).
  2. Base de datos vectorial: `polydim_vec_db` con extensión pgvector (0.8.x).
  3. Motor GraphRAG completo:
     - einsof_graph_nodes (nodos de conocimiento, teoremas y acciones de sabios)
     - einsof_graph_edges (aristas topológicas y relaciones dialécticas)
     - einsof_graph_communities (comunidades jerárquicas / clusters Leiden)
     - einsof_graph_node_communities (asociación n:m)
     - polydim_embeddings (vector 1536 con índice HNSW cosine)
  4. Smoke-test de silicio: inserción, búsqueda geodésica y verificación con Exit Code 0.
  5. Fallback automático a SQLite local si PostgreSQL no está disponible en sandboxes.
"""

import os
import sys
import time
import json
import getpass
import argparse
import platform
import subprocess
from pathlib import Path

# Credenciales para PostgreSQL local (sin contraseñas hardcodeadas; usar PGPASSWORD o peer/.pgpass)
DB_HOST = os.environ.get("PGHOST", "127.0.0.1")
DB_PORT = int(os.environ.get("PGPORT", "5432"))
DB_USER = os.environ.get("PGUSER", "postgres")
DB_PASS = os.environ.get("PGPASSWORD", "")

CANONICAL_DIM = 1536


def _confirm_step(cmd_desc: str, assume_yes: bool = False) -> bool:
    if assume_yes:
        return True
    if not sys.stdin or not sys.stdin.isatty():
        print(f"  [!] Modo no interactivo sin --yes: paso omitido -> {cmd_desc}")
        return False
    try:
        ans = input(f"  [?] Ejecutar `{cmd_desc}`? [s/N]: ").strip().lower()
    except EOFError:
        ans = ""
    return ans in ("s", "si", "sí", "y", "yes")


def check_python_psycopg(assume_yes: bool = False):
    try:
        import psycopg2
        return psycopg2
    except ImportError:
        cmd = [sys.executable, "-m", "pip", "install", "-q", "psycopg2-binary>=2.9,<3.0"]
        if not _confirm_step(" ".join(cmd), assume_yes=assume_yes):
            return None
        print("[*] Instalando psycopg2-binary...")
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        except subprocess.TimeoutExpired:
            print("[!] Timeout (60s) instalando psycopg2-binary.")
            return None
        if res.returncode != 0:
            print(f"[!] Error instalando psycopg2-binary: {res.stderr}")
            return None
        import psycopg2
        return psycopg2


def get_pg_connection(dbname="postgres", assume_yes: bool = False):
    global DB_PASS
    psycopg2 = check_python_psycopg(assume_yes=assume_yes)
    if not psycopg2:
        return None
    try:
        kw = dict(host=DB_HOST, port=DB_PORT, user=DB_USER, dbname=dbname, connect_timeout=3)
        if DB_PASS:
            kw["password"] = DB_PASS
        conn = psycopg2.connect(**kw)
        conn.autocommit = True
        return conn
    except Exception:
        if not DB_PASS and sys.stdin and sys.stdin.isatty():
            try:
                entered = getpass.getpass(f"[?] Contraseña PostgreSQL para {DB_USER}@{DB_HOST}:{DB_PORT} (Enter para omitir): ")
                if entered:
                    DB_PASS = entered
                    conn = psycopg2.connect(host=DB_HOST, port=DB_PORT, user=DB_USER, password=DB_PASS, dbname=dbname, connect_timeout=3)
                    conn.autocommit = True
                    return conn
            except Exception:
                pass
        return None


def create_database_if_missing(db_name: str, assume_yes: bool = False) -> bool:
    conn = get_pg_connection("postgres", assume_yes=assume_yes)
    if not conn:
        return False
    psycopg2 = check_python_psycopg(assume_yes=assume_yes)
    if not psycopg2:
        conn.close()
        return False
    from psycopg2 import sql
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s;", (db_name,))
            if not cur.fetchone():
                if not _confirm_step(f'CREATE DATABASE "{db_name}" en PostgreSQL', assume_yes=assume_yes):
                    return False
                print(f"[*] Creando base de datos `{db_name}`...")
                cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db_name)))
                print(f"[+] Base de datos `{db_name}` creada exitosamente.")
            else:
                print(f"[OK] Base de datos `{db_name}` ya existe.")
        return True
    except Exception as e:
        print(f"[X] Error creando base `{db_name}`: {e}")
        return False
    finally:
        conn.close()


def setup_pgvector_extension(conn_vec) -> bool:
    print("[*] Activando extensión pgvector (`vector`)...")
    with conn_vec.cursor() as cur:
        try:
            cur.execute("CREATE EXTENSION IF NOT EXISTS vector;")
            cur.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector';")
            row = cur.fetchone()
            if row:
                print(f"[+] Extensión pgvector v{row[0]} verificada en silicio.")
                return True
        except Exception as e:
            print(f"[X] Error activando extensión vector: {e}")
            return False
    return False


def setup_graphrag_schema(conn_vec) -> bool:
    print("[*] Desplegando esquema GraphRAG (einsof_graph_nodes, einsof_graph_edges, comunidades)...")
    with conn_vec.cursor() as cur:
        # 1. Nodos de Grafo (domain VARCHAR(128) alineado con PG16 vivo — V-06)
        cur.execute("""
        CREATE TABLE IF NOT EXISTS einsof_graph_nodes (
            node_id BIGSERIAL PRIMARY KEY,
            theorem_id BIGINT UNIQUE,
            name VARCHAR(512) NOT NULL,
            node_type VARCHAR(64) NOT NULL,
            domain VARCHAR(128) NOT NULL,
            home_node INT NOT NULL DEFAULT 1,
            topic VARCHAR(256),
            theorem_text TEXT,
            properties JSONB,
            created_at TIMESTAMPTZ DEFAULT clock_timestamp()
        );
        ALTER TABLE einsof_graph_nodes ALTER COLUMN domain TYPE VARCHAR(128);
        CREATE INDEX IF NOT EXISTS idx_egn_domain ON einsof_graph_nodes(domain);
        CREATE INDEX IF NOT EXISTS idx_egn_home_node ON einsof_graph_nodes(home_node);
        CREATE INDEX IF NOT EXISTS idx_egn_topic ON einsof_graph_nodes(topic);
        """)

        # 2. Aristas de Grafo
        cur.execute("""
        CREATE TABLE IF NOT EXISTS einsof_graph_edges (
            edge_id BIGSERIAL PRIMARY KEY,
            source_id BIGINT NOT NULL REFERENCES einsof_graph_nodes(node_id) ON DELETE CASCADE,
            target_id BIGINT NOT NULL REFERENCES einsof_graph_nodes(node_id) ON DELETE CASCADE,
            relation_type VARCHAR(64) NOT NULL,
            weight FLOAT8 NOT NULL DEFAULT 1.0,
            properties JSONB,
            created_at TIMESTAMPTZ DEFAULT clock_timestamp(),
            CONSTRAINT uq_edge UNIQUE (source_id, target_id, relation_type)
        );
        CREATE INDEX IF NOT EXISTS idx_ege_source ON einsof_graph_edges(source_id);
        CREATE INDEX IF NOT EXISTS idx_ege_target ON einsof_graph_edges(target_id);
        CREATE INDEX IF NOT EXISTS idx_ege_rel ON einsof_graph_edges(relation_type);
        """)

        # 3. Comunidades Topológicas (Leiden / Jerárquicas)
        cur.execute("""
        CREATE TABLE IF NOT EXISTS einsof_graph_communities (
            community_id BIGSERIAL PRIMARY KEY,
            level INT NOT NULL,
            domain VARCHAR(128) NOT NULL,
            title VARCHAR(256) NOT NULL,
            summary TEXT NOT NULL,
            member_count INT NOT NULL DEFAULT 0,
            key_invariants JSONB,
            created_at TIMESTAMPTZ DEFAULT clock_timestamp()
        );
        ALTER TABLE einsof_graph_communities ALTER COLUMN domain TYPE VARCHAR(128);
        CREATE INDEX IF NOT EXISTS idx_egc_level ON einsof_graph_communities(level);
        CREATE INDEX IF NOT EXISTS idx_egc_domain ON einsof_graph_communities(domain);
        """)

        # 4. Asignación Nodo -> Comunidad
        cur.execute("""
        CREATE TABLE IF NOT EXISTS einsof_graph_node_communities (
            node_id BIGINT REFERENCES einsof_graph_nodes(node_id) ON DELETE CASCADE,
            community_id BIGINT REFERENCES einsof_graph_communities(community_id) ON DELETE CASCADE,
            membership_weight FLOAT8 DEFAULT 1.0,
            PRIMARY KEY (node_id, community_id)
        );
        """)

        # 5. Tabla Vectorial Principal: polydim_embeddings
        cur.execute(f"""
        CREATE TABLE IF NOT EXISTS polydim_embeddings (
            id BIGSERIAL PRIMARY KEY,
            entity_type VARCHAR(64) NOT NULL,
            entity_id BIGINT,
            entity_ref VARCHAR(256),
            content_raw TEXT NOT NULL,
            embedding vector({CANONICAL_DIM}),
            stiefel_norm DOUBLE PRECISION,
            metadata JSONB,
            created_at TIMESTAMPTZ DEFAULT now(),
            updated_at TIMESTAMPTZ DEFAULT now()
        );
        CREATE INDEX IF NOT EXISTS idx_pe_entity_type ON polydim_embeddings(entity_type);
        CREATE INDEX IF NOT EXISTS idx_pe_entity_id ON polydim_embeddings(entity_id);
        """)

        # 6. Tabla de Teoremas: polydim_theorems (paridad exacta con PG16 vivo — V-06)
        cur.execute(f"""
        CREATE TABLE IF NOT EXISTS polydim_theorems (
            id BIGSERIAL PRIMARY KEY,
            cycle INT DEFAULT 1,
            version VARCHAR(64) DEFAULT 'V1',
            topic VARCHAR(128) NOT NULL,
            theorem TEXT NOT NULL,
            status VARCHAR(64) DEFAULT 'VERIFIED',
            redteam_note TEXT,
            staging_ref TEXT,
            created_at TIMESTAMPTZ DEFAULT now(),
            script_verified BOOLEAN,
            script_exit_code INT,
            script_path TEXT,
            script_log_ref TEXT,
            perplexity_verified BOOLEAN,
            perplexity_theory_eval TEXT,
            perplexity_model TEXT,
            verification_timestamp TIMESTAMPTZ,
            embedding vector({CANONICAL_DIM}),
            latent_stiefel_norm DOUBLE PRECISION
        );
        """)

        # 7. Crear índice HNSW Cosine (fail-closed: prohibido silenciar errores — V-08)
        try:
            cur.execute("""
            CREATE INDEX IF NOT EXISTS idx_pe_embedding_hnsw
            ON polydim_embeddings USING hnsw (embedding vector_cosine_ops);
            """)
        except Exception as exc:
            print(f"[X] Error creando índice HNSW idx_pe_embedding_hnsw: {exc}")
            return False

    print("[+] Esquema GraphRAG y tablas vectoriales certificadas.")
    return True


def setup_active_vault_schema(conn_active) -> bool:
    print("[*] Desplegando esquema activo en `polydim_active_db` (active_vault)...")
    with conn_active.cursor() as cur:
        cur.execute("""
        CREATE TABLE IF NOT EXISTS active_vault (
            id BIGSERIAL PRIMARY KEY,
            category VARCHAR(128) NOT NULL,
            key_name VARCHAR(256) NOT NULL,
            value TEXT NOT NULL,
            notes TEXT,
            updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT active_vault_category_key_name_key UNIQUE (category, key_name)
        );
        CREATE INDEX IF NOT EXISTS idx_active_cat_key ON active_vault(category, key_name);
        """)
    print("[+] active_vault certificado en silicio.")
    return True


def run_silicon_smoke_test(conn_vec) -> bool:
    """Smoke-test transaccional con ROLLBACK garantizado (sin ID centinela fijo ni DELETE — V-08)."""
    print("\n[5/5] Ejecutando smoke-test de silicio en GraphRAG + pgvector (transacción con ROLLBACK)...")
    t0 = time.perf_counter()
    prev_autocommit = conn_vec.autocommit
    dist = 999.0
    try:
        conn_vec.autocommit = False
        with conn_vec.cursor() as cur:
            cur.execute("""
                INSERT INTO einsof_graph_nodes (name, node_type, domain, topic, theorem_text, properties)
                VALUES ('SMOKE_TEST_NODE', 'system_test', 'silicon_proof', 'Verificación pgvector y GraphRAG', 'Nodo testigo de auto-instalación', '{"test": true}'::jsonb)
                RETURNING node_id;
            """)
            test_node_id = cur.fetchone()[0]

            import numpy as np
            rng = np.random.default_rng(20261228)
            vec = rng.standard_normal(CANONICAL_DIM).astype(np.float64)
            vec /= np.linalg.norm(vec)
            vec_list = vec.tolist()

            cur.execute("""
                INSERT INTO polydim_embeddings (entity_type, entity_id, entity_ref, content_raw, embedding, stiefel_norm, metadata)
                VALUES ('smoke_test', %s, 'SMOKE_TEST_NODE', 'Contenido testigo', %s::vector, 1.0, '{"test": true}'::jsonb)
                RETURNING id;
            """, (test_node_id, vec_list))
            emb_id = cur.fetchone()[0]

            cur.execute("""
                SELECT embedding <=> %s::vector AS distance
                FROM polydim_embeddings
                WHERE id = %s;
            """, (vec_list, emb_id))
            res = cur.fetchone()
            dist = float(res[0]) if res and res[0] is not None else 999.0
        conn_vec.rollback()
    except Exception as exc:
        try:
            conn_vec.rollback()
        except Exception:
            pass
        print(f"  [X] Smoke-test falló: {exc}")
        return False
    finally:
        conn_vec.autocommit = prev_autocommit

    if not (dist < 1e-6):
        print(f"  [X] Smoke-test falló: self-distance={dist:.2e} >= 1e-6")
        return False

    lat_ms = (time.perf_counter() - t0) * 1000
    print(f"  [OK] Smoke-test superado y revertido (ROLLBACK) en {lat_ms:.2f} ms.")
    print(f"  [OK] Distancia coseno del auto-vector: {dist:.2e} (< 1e-6, cota FP32 pgvector)")
    return True


def setup_sqlite_fallback():
    """Fallback ligero en SQLite (solo con --allow-sqlite explícito)."""
    import sqlite3
    db_path = Path.home() / ".polydim_local_fallback.db"
    print(f"\n[!] Activando modo de contingencia: SQLite Local en {db_path}...")
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("""
    CREATE TABLE IF NOT EXISTS active_vault (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        category TEXT NOT NULL,
        key_name TEXT NOT NULL,
        value TEXT NOT NULL,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (category, key_name)
    );
    """)
    cur.execute("""
    CREATE TABLE IF NOT EXISTS einsof_graph_nodes (
        node_id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        node_type TEXT NOT NULL,
        domain TEXT NOT NULL,
        topic TEXT,
        theorem_text TEXT,
        properties TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """)
    cur.execute("""
    CREATE TABLE IF NOT EXISTS polydim_embeddings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        entity_type TEXT NOT NULL,
        entity_id INTEGER,
        content_raw TEXT NOT NULL,
        embedding_json TEXT,
        metadata TEXT
    );
    """)
    conn.commit()
    conn.close()
    print("[+] Fallback SQLite inicializado con esquema UNIQUE(category, key_name).")
    return True


def main():
    parser = argparse.ArgumentParser(description="Instalador soberano pgvector + GraphRAG")
    parser.add_argument("--yes", "-y", action="store_true", help="Confirma pasos de instalacion y creacion de BD")
    parser.add_argument("--allow-sqlite", action="store_true", help="Permite fallback SQLite explícito si falta PG16 (exit code 2)")
    args, _ = parser.parse_known_args()
    assume_yes = bool(args.yes)

    print("""
======================================================================
  POLYDIM-EINSOF — AUTO-INSTALADOR SOBERANO PGVECTOR & GRAPHRAG
  Estándar Pedagógico 2030 | Ariel García Traba | Exit Code 0
======================================================================
""")
    conn_test = get_pg_connection("postgres", assume_yes=assume_yes)
    if not conn_test:
        print("[!] No se detectó un servidor PostgreSQL 16 activo en localhost:5432.")
        print("    Verificando si es posible conectarse a bases existentes...")
        conn_vec = get_pg_connection("polydim_vec_db", assume_yes=assume_yes)
        conn_act = get_pg_connection("polydim_active_db", assume_yes=assume_yes)
        if not conn_vec or not conn_act:
            if args.allow_sqlite:
                setup_sqlite_fallback()
                sys.exit(2)
            print("[X] PostgreSQL 16 requerido (fail-closed). Pase --allow-sqlite para fallback explícito.")
            sys.exit(1)
        conn_vec.close()
        conn_act.close()
    else:
        conn_test.close()

    # 1. Crear las dos bases de datos
    if not create_database_if_missing("polydim_active_db", assume_yes=assume_yes):
        sys.exit(1)
    if not create_database_if_missing("polydim_vec_db", assume_yes=assume_yes):
        sys.exit(1)

    # 2. Conectar a polydim_vec_db
    conn_vec = get_pg_connection("polydim_vec_db", assume_yes=assume_yes)
    if not conn_vec:
        print("[X] No se pudo conectar a `polydim_vec_db`.")
        sys.exit(1)

    try:
        # 3. Configurar pgvector y GraphRAG
        if not setup_pgvector_extension(conn_vec):
            sys.exit(1)
        if not setup_graphrag_schema(conn_vec):
            sys.exit(1)

        # 4. Conectar a polydim_active_db y configurar active_vault
        conn_active = get_pg_connection("polydim_active_db", assume_yes=assume_yes)
        if not conn_active:
            print("[X] No se pudo conectar a `polydim_active_db`.")
            sys.exit(1)
        try:
            if not setup_active_vault_schema(conn_active):
                sys.exit(1)
        finally:
            conn_active.close()

        # 5. Smoke-Test (ROLLBACK)
        if not run_silicon_smoke_test(conn_vec):
            sys.exit(1)
    finally:
        conn_vec.close()

    print("""
======================================================================
  INSTALACION Y CERTIFICACION GRAPHRAG + PGVECTOR COMPLETADA
  Exit Code 0 — Persistencia Soberana Operativa
======================================================================
""")


if __name__ == "__main__":
    main()
