#!/usr/bin/env python3
"""Read-only fail-closed health check for PostgreSQL 16 + pgvector + GraphRAG (Pieces 9 & 10).

Connects using PG* environment variables or standard local defaults (no secrets stored).
Validates extension `vector`, HNSW index validity (`indisvalid AND indisready`), expected tables
(including `polydim_embeddings`), embedding dimensions, NULL counts, and `active_vault` uniqueness.
Exits 1 by default if any health invariant fails (use --no-strict to force exit 0).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Dict, List


EXPECTED_VEC_TABLES = (
    "polydim_embeddings",
    "polydim_v2027_vectors",
    "knowledge_vectors",
    "polydim_theorems",
    "polydim_v2027_graph_nodes",
)


def _connect(dbname: str):
    host = os.environ.get("PGHOST", "127.0.0.1")
    port = int(os.environ.get("PGPORT", "5432"))
    user = os.environ.get("PGUSER", "postgres")
    password = os.environ.get("PGPASSWORD", "")
    kwargs: Dict[str, Any] = {
        "host": host,
        "port": port,
        "user": user,
        "dbname": dbname,
        "connect_timeout": 5,
        "options": "-c statement_timeout=10000",
    }
    if password:
        kwargs["password"] = password
    try:
        import psycopg  # type: ignore
        return psycopg.connect(**kwargs), "psycopg3"
    except ImportError:
        import psycopg2  # type: ignore
        return psycopg2.connect(**kwargs), "psycopg2"


def inspect_db(dbname: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {"dbname": dbname, "ok": False, "failures": []}
    try:
        conn, driver = _connect(dbname)
    except Exception as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"
        out["failures"].append("connection_failed")
        return out
    try:
        out["driver"] = driver
        with conn.cursor() as cur:
            cur.execute("SELECT version()")
            out["pg_version"] = str(cur.fetchone()[0]).split(",")[0]
            cur.execute("SELECT extname, extversion FROM pg_extension WHERE extname IN ('vector', 'pg_trgm', 'pg_search') ORDER BY extname")
            out["extensions"] = {r[0]: r[1] for r in cur.fetchall()}
            cur.execute(
                "SELECT count(*) FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
            )
            out["public_tables"] = int(cur.fetchone()[0])
            cur.execute(
                "SELECT c.relname, i.indisvalid, i.indisready "
                "FROM pg_index i "
                "JOIN pg_class c ON c.oid = i.indexrelid "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'public' AND pg_get_indexdef(i.indexrelid) ILIKE '%USING hnsw%' "
                "ORDER BY c.relname"
            )
            hnsw_rows = cur.fetchall()
            out["hnsw_indexes"] = len(hnsw_rows)
            out["hnsw_valid_ready"] = sum(1 for _, valid, ready in hnsw_rows if valid and ready)
            invalid_hnsw = [name for name, valid, ready in hnsw_rows if not (valid and ready)]
            out["hnsw_invalid"] = invalid_hnsw
            if invalid_hnsw:
                out["failures"].append(f"invalid_hnsw_indexes:{invalid_hnsw}")

            cur.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public' AND (table_name ILIKE '%graph%' OR table_name ILIKE '%edge%' "
                "OR table_name ILIKE '%node%' OR table_name ILIKE '%vec%' OR table_name = 'polydim_embeddings') "
                "ORDER BY table_name LIMIT 30"
            )
            out["graph_or_vec_tables"] = [r[0] for r in cur.fetchall()]

            if dbname == "polydim_vec_db":
                if "vector" not in out["extensions"]:
                    out["failures"].append("missing_vector_extension")
                table_stats: Dict[str, Any] = {}
                for tbl in EXPECTED_VEC_TABLES:
                    cur.execute("SELECT to_regclass(%s)", (f"public.{tbl}",))
                    if cur.fetchone()[0] is None:
                        table_stats[tbl] = {"exists": False}
                        if tbl == "polydim_embeddings":
                            out["failures"].append("missing_table:polydim_embeddings")
                        continue
                    cur.execute(f'SELECT count(*), count(*) FILTER (WHERE embedding IS NULL) FROM public."{tbl}"')
                    total_rows, null_rows = cur.fetchone()
                    dims: List[int] = []
                    if "vector" in out["extensions"] and total_rows > null_rows:
                        cur.execute(
                            f'SELECT DISTINCT vector_dims(embedding) FROM public."{tbl}" '
                            "WHERE embedding IS NOT NULL ORDER BY 1"
                        )
                        dims = [int(r[0]) for r in cur.fetchall() if r[0] is not None]
                    table_stats[tbl] = {
                        "exists": True,
                        "rows": int(total_rows),
                        "null_embeddings": int(null_rows),
                        "dims": dims,
                    }
                    if total_rows == 0 and tbl == "polydim_embeddings":
                        out["failures"].append("empty_table:polydim_embeddings")
                    if len(dims) > 1:
                        out["failures"].append(f"mixed_dims:{tbl}:{dims}")
                out["vector_tables"] = table_stats

            if dbname == "polydim_active_db":
                cur.execute("SELECT to_regclass('public.active_vault')")
                if cur.fetchone()[0] is None:
                    out["failures"].append("missing_table:active_vault")
                else:
                    cur.execute("SELECT count(*) FROM public.active_vault")
                    out["active_vault_rows"] = int(cur.fetchone()[0])
                    cur.execute(
                        "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                        "WHERE conrelid = 'public.active_vault'::regclass AND contype = 'u'"
                    )
                    uniques = [str(r[0]) for r in cur.fetchall()]
                    out["active_vault_unique_constraints"] = uniques
                    if not any("category" in u and "key_name" in u for u in uniques):
                        out["failures"].append("missing_unique_category_key_name")

        out["ok"] = len(out["failures"]) == 0
    except Exception as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"
        out["failures"].append("inspection_exception")
    finally:
        conn.close()
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="Check PostgreSQL 16 + pgvector + GraphRAG health (read-only, fail-closed).")
    parser.add_argument("--dbs", nargs="+", default=["polydim_active_db", "polydim_vec_db"])
    parser.add_argument("--strict", action="store_true", default=True, help="Exit non-zero if any DB check fails (default: True).")
    parser.add_argument("--no-strict", action="store_true", help="Always exit 0 even if checks fail.")
    args = parser.parse_args()

    results = [inspect_db(db) for db in args.dbs]
    all_ok = all(r["ok"] for r in results)
    report = {"all_ok": all_ok, "databases": results}
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if not args.no_strict and not all_ok:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
