#!/usr/bin/env python3
"""Read-only health check for PostgreSQL 16 + pgvector + GraphRAG (Pieces 9 & 10).

Connects using PG* environment variables or standard local defaults (no secrets stored).
Exits 0 if healthy or cleanly reports connection failure with exit code 1 when --strict is set.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Dict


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
    out: Dict[str, Any] = {"dbname": dbname, "ok": False}
    try:
        conn, driver = _connect(dbname)
    except Exception as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"
        return out
    try:
        out["driver"] = driver
        with conn.cursor() as cur:
            cur.execute("SELECT version()")
            out["pg_version"] = str(cur.fetchone()[0]).split(",")[0]
            cur.execute("SELECT extname, extversion FROM pg_extension WHERE extname IN ('vector', 'pg_trgm') ORDER BY extname")
            out["extensions"] = {r[0]: r[1] for r in cur.fetchall()}
            cur.execute(
                "SELECT count(*) FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
            )
            out["public_tables"] = int(cur.fetchone()[0])
            cur.execute(
                "SELECT count(*) FROM pg_indexes "
                "WHERE schemaname = 'public' AND indexdef ILIKE '%USING hnsw%'"
            )
            out["hnsw_indexes"] = int(cur.fetchone()[0])
            cur.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public' AND (table_name ILIKE '%graph%' OR table_name ILIKE '%edge%' OR table_name ILIKE '%node%' OR table_name ILIKE '%vec%') "
                "ORDER BY table_name LIMIT 20"
            )
            out["graph_or_vec_tables"] = [r[0] for r in cur.fetchall()]
        out["ok"] = True
    except Exception as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        conn.close()
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="Check PostgreSQL 16 + pgvector + GraphRAG health (read-only).")
    parser.add_argument("--dbs", nargs="+", default=["polydim_active_db", "polydim_vec_db"])
    parser.add_argument("--strict", action="store_true", help="Exit non-zero if any DB is unreachable.")
    args = parser.parse_args()

    results = [inspect_db(db) for db in args.dbs]
    all_ok = all(r["ok"] for r in results)
    report = {"all_ok": all_ok, "databases": results}
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if args.strict and not all_ok:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
