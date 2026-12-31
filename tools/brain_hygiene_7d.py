#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
brain_hygiene_7d.py — Evaluador de Hipertrofia y Volcado a 7 Días (pgvector + _HISTORICO)
==========================================================================================
Regla 17.4 & Regla 16 (Cero borrado destructivo / Costo $0 USD):
  - `--eval`: Audita C:\\Users\\eluithi\\.gemini\\antigravity\\brain\\ y detecta sesiones con
    transcript.jsonl > 1 MB, steps > 60, o tamaño total > 20 MB, además de elegibles >= 7 días.
  - `--compact-7d`: Para conversaciones con inactividad >= N días (default 7):
      1. Extrae un resumen estructural determinista (0 tokens LLM) desde transcript.jsonl y
         artefactos .md.
      2. Persiste de forma idempotente en PostgreSQL 16 (`polydim_vec_db`: `facts`,
         `polydim_v2027_vectors`, `polydim_v2027_graph_nodes`) con proyección Stiefel Neumaier
         (1536D) y embedding opcional 768D vía ALADIN `nomic-embed-text:latest` si responde.
      3. Mueve artefactos pesados (`steps/*/output.txt > 100 KB`, logs > 1 MB,
         `transcript_full.jsonl`, binarios `*.safetensors/*.pt/*.bin/*.ckpt`) a
         `E:\\_HISTORICO\\BRAIN_ARCHIVE_7D\\<conv_id>\\` preservando `transcript.jsonl` y `.md`.
  - `--dry-run`: Simula todo el proceso sin modificar archivos ni PostgreSQL.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

def _resolve_default_archive_root() -> Path:
    env_override = os.environ.get("POLYDIM_ARCHIVE_ROOT", "").strip()
    if env_override:
        return Path(env_override)
    if os.name == "nt":
        win_root = Path("E:/_HISTORICO/BRAIN_ARCHIVE_7D")
        if Path("E:/").exists():
            return win_root
    return Path.home() / "_HISTORICO" / "BRAIN_ARCHIVE_7D"


DEFAULT_BRAIN_ROOT = Path(os.environ.get("POLYDIM_BRAIN_ROOT", "").strip() or (Path.home() / ".gemini" / "antigravity" / "brain"))
DEFAULT_ARCHIVE_ROOT = _resolve_default_archive_root()

DB_HOST = os.environ.get("PGHOST", "localhost")
DB_PORT = int(os.environ.get("PGPORT", "5432"))
DB_USER = os.environ.get("PGUSER", "postgres")
DB_PASS = os.environ.get("PGPASSWORD", "")

ALADIN_EMBED_URL = os.environ.get("ALADIN_OLLAMA_EMBED_URL", "http://192.168.100.21:11434/api/embeddings")
ALADIN_EMBED_MODEL = "nomic-embed-text:latest"
MAX_EMBED_RESPONSE_BYTES = 64 * 1024

HEAVY_EXTENSIONS = {".safetensors", ".pt", ".pth", ".bin", ".ckpt", ".gguf", ".onnx", ".zip", ".tar", ".gz"}
STEP_OUTPUT_CAP_BYTES = 100 * 1024
LOG_CAP_BYTES = 1 * 1024 * 1024


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, f"Redirect {code} blocked", headers, fp)


def _is_reparse_link(path: Path) -> bool:
    """Detecta symlinks POSIX/Windows y junctions NTFS (V-07)."""
    if path.is_symlink():
        return True
    is_junction = getattr(os.path, "isjunction", None)
    if callable(is_junction):
        try:
            if is_junction(str(path)):
                return True
        except OSError:
            return True
    return False


def _neumaier_unit_stiefel(text: str, dim: int = 1536) -> Tuple[List[float], float, float]:
    """Proyección determinista a S^(dim-1) sin overflow/underflow usando (x/max_abs)/scaled_norm + fsum."""
    h = hashlib.sha256(text[:400].encode("utf-8", errors="ignore")).digest()
    seed = int.from_bytes(h[:8], "big")
    rng = np.random.default_rng(seed % (2**31))
    base = rng.standard_normal(dim)

    ch = hashlib.sha256(text.encode("utf-8", errors="ignore")).digest()
    cseed = int.from_bytes(ch[:8], "big")
    rng2 = np.random.default_rng(cseed % (2**31))
    v = base + 0.15 * rng2.standard_normal(dim)

    max_abs = float(np.max(np.abs(v)))
    if not math.isfinite(max_abs) or max_abs <= 0.0:
        raise ValueError("Vector degenerado en _neumaier_unit_stiefel.")
    scaled = v / max_abs
    scaled_norm = math.sqrt(math.fsum((scaled * scaled).tolist()))
    v_unit = scaled / scaled_norm

    norm_calc = math.sqrt(math.fsum((v_unit * v_unit).tolist()))
    defect = abs(norm_calc - 1.0)
    return v_unit.tolist(), norm_calc, defect


def _try_aladin_embed_768(text: str) -> Optional[List[float]]:
    """Intenta generar embedding 768D en ALADIN (sin proxies/3xx, tope 64 KB, filtro isfinite)."""
    try:
        if not ALADIN_EMBED_URL.startswith(("http://", "https://")):
            return None
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirectHandler())
        req = urllib.request.Request(
            ALADIN_EMBED_URL,
            data=json.dumps({"model": ALADIN_EMBED_MODEL, "prompt": text[:4000]}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with opener.open(req, timeout=2.0) as resp:
            raw = resp.read(MAX_EMBED_RESPONSE_BYTES + 1)
            if len(raw) > MAX_EMBED_RESPONSE_BYTES:
                return None
            data = json.loads(raw.decode("utf-8"))
            emb = data.get("embedding")
            if isinstance(emb, list) and len(emb) == 768:
                vals = [float(x) for x in emb]
                if not all(math.isfinite(x) for x in vals):
                    return None
                return vals
    except Exception:
        return None
    return None


def _pg_connect():
    import psycopg2

    kwargs: Dict[str, Any] = {
        "dbname": "polydim_vec_db",
        "host": DB_HOST,
        "port": DB_PORT,
        "user": DB_USER,
        "connect_timeout": 4,
    }
    if DB_PASS:
        kwargs["password"] = DB_PASS
    return psycopg2.connect(**kwargs)


def scan_brain_folder(conv_dir: Path, now_ts: float) -> Dict[str, Any]:
    total_bytes = 0
    latest_mtime = conv_dir.stat().st_mtime
    file_count = 0
    heavy_files: List[Tuple[Path, int, str]] = []

    transcript_path = conv_dir / ".system_generated" / "logs" / "transcript.jsonl"
    transcript_bytes = transcript_path.stat().st_size if transcript_path.is_file() else 0

    steps_dir = conv_dir / ".system_generated" / "steps"
    steps_count = 0
    if steps_dir.is_dir():
        try:
            steps_count = sum(1 for p in steps_dir.iterdir() if p.is_dir())
        except OSError:
            steps_count = 0

    for root, dirs, files in os.walk(conv_dir, followlinks=False):
        rpath = Path(root)
        # Bloquear traversal por symlinks y NTFS junctions (V-07)
        dirs[:] = [d for d in dirs if not _is_reparse_link(rpath / d)]
        for fname in files:
            fp = rpath / fname
            if _is_reparse_link(fp):
                continue
            try:
                st = fp.stat()
            except OSError:
                continue
            file_count += 1
            total_bytes += st.st_size
            if st.st_mtime > latest_mtime:
                latest_mtime = st.st_mtime

            rel = fp.relative_to(conv_dir)
            rel_posix = rel.as_posix()
            ext = fp.suffix.lower()
            reason = None
            if fname == "transcript_full.jsonl":
                reason = "transcript_full"
            elif fname == "docker_job_log.txt":
                reason = "docker_job_log"
            elif ext in HEAVY_EXTENSIONS:
                reason = f"binary_ext:{ext}"
            elif rel_posix.startswith(".system_generated/steps/") and fname == "output.txt" and st.st_size > STEP_OUTPUT_CAP_BYTES:
                reason = f"step_output>{STEP_OUTPUT_CAP_BYTES // 1024}KB"
            elif ext == ".log" and st.st_size > LOG_CAP_BYTES:
                reason = f"log>{LOG_CAP_BYTES // (1024 * 1024)}MB"
            elif rel_posix.startswith(".system_generated/logs/") and fname != "transcript.jsonl" and st.st_size > STEP_OUTPUT_CAP_BYTES:
                reason = "heavy_aux_log"

            if reason:
                heavy_files.append((fp, st.st_size, reason))

    age_days = max(0.0, (now_ts - latest_mtime) / 86400.0)
    total_mb = total_bytes / (1024.0 * 1024.0)
    transcript_mb = transcript_bytes / (1024.0 * 1024.0)
    hypertrophic = (
        transcript_bytes > 1 * 1024 * 1024
        or steps_count > 60
        or total_bytes > 20 * 1024 * 1024
    )
    heavy_bytes = sum(sz for _, sz, _ in heavy_files)

    return {
        "conv_id": conv_dir.name,
        "path": conv_dir,
        "file_count": file_count,
        "total_bytes": total_bytes,
        "total_mb": round(total_mb, 2),
        "transcript_bytes": transcript_bytes,
        "transcript_mb": round(transcript_mb, 2),
        "steps_count": steps_count,
        "age_days": round(age_days, 2),
        "latest_mtime_iso": datetime.fromtimestamp(latest_mtime, tz=timezone.utc).isoformat(),
        "hypertrophic": hypertrophic,
        "heavy_files": heavy_files,
        "heavy_mb": round(heavy_bytes / (1024.0 * 1024.0), 2),
    }


def extract_deterministic_summary(info: Dict[str, Any]) -> str:
    """Construye un resumen estructural compacto a 0 tokens LLM."""
    conv_dir: Path = info["path"]
    conv_id = info["conv_id"]
    transcript_path = conv_dir / ".system_generated" / "logs" / "transcript.jsonl"

    user_msgs: List[str] = []
    artifact_titles: List[str] = []
    step_count_lines = 0

    for md in sorted(conv_dir.glob("*.md")):
        if not md.name.startswith("metadata"):
            artifact_titles.append(md.name)

    if transcript_path.is_file():
        try:
            with transcript_path.open("r", encoding="utf-8", errors="ignore") as f:
                for idx, line in enumerate(f):
                    step_count_lines += 1
                    if idx > 5000:
                        break
                    s = line.strip()
                    if not s:
                        continue
                    try:
                        obj = json.loads(s)
                    except Exception:
                        continue
                    t = obj.get("type", "")
                    if t in ("USER_INPUT", "USER_REQUEST") or "user" in str(obj.get("role", "")).lower():
                        txt = str(obj.get("content") or obj.get("text") or "").strip().replace("\n", " ")
                        if txt and txt != "." and len(user_msgs) < 5:
                            user_msgs.append(txt[:180])
        except OSError:
            pass

    lines = [
        f"brain_session:{conv_id} | age_days={info['age_days']} | total_mb={info['total_mb']} | "
        f"steps={info['steps_count']} | files={info['file_count']} | mtime={info['latest_mtime_iso']}",
        f"artifacts={artifact_titles[:12]}",
        f"transcript_lines={step_count_lines} | user_prompts={user_msgs}",
    ]
    return "\n".join(lines)


def persist_to_pgvector(info: Dict[str, Any], summary_text: str, use_aladin_embed: bool = False) -> Dict[str, Any]:
    conv_id = info["conv_id"]
    entity_ref = f"brain_conv:{conv_id}"
    content_sha = hashlib.sha256(summary_text.encode("utf-8")).hexdigest()
    vec1536, stiefel_norm, stiefel_defect = _neumaier_unit_stiefel(summary_text, dim=1536)
    vec768 = _try_aladin_embed_768(summary_text) if use_aladin_embed else None

    vec1536_str = "[" + ",".join(f"{x:.17g}" for x in vec1536) + "]"
    vec768_str = ("[" + ",".join(f"{x:.17g}" for x in vec768) + "]") if vec768 else None
    # Nota FP32 de pgvector::vector (eps_32 ~ 1.19e-7): cota separada <= 1e-6 tras roundtrip en BD
    fp32_arr = np.asarray(vec1536, dtype=np.float32).astype(np.float64)
    fp32_defect = abs(math.sqrt(math.fsum((fp32_arr * fp32_arr).tolist())) - 1.0)

    meta = {
        "conv_id": conv_id,
        "age_days": info["age_days"],
        "total_mb": info["total_mb"],
        "steps_count": info["steps_count"],
        "heavy_mb_archived": info["heavy_mb"],
        "latest_mtime_iso": info["latest_mtime_iso"],
        "stiefel_defect_fp64": stiefel_defect,
        "stiefel_defect_fp32": fp32_defect,
        "embed_model_768": ALADIN_EMBED_MODEL if vec768 else None,
        "embed_model_1536": "sha256_hash_only",
        "source": "brain_hygiene_7d.py",
    }

    conn = _pg_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO polydim_v2027_vectors
                    (namespace, entity_type, entity_ref, title, content_raw, content_sha256,
                     embedding, embedding_768, stiefel_norm, stiefel_defect, silicon_exit, source_path, metadata)
                VALUES
                    ('brain_archive', 'conversation_summary', %s, %s, %s, %s,
                     %s::vector, %s::vector, %s, %s, 0, %s, %s::jsonb)
                ON CONFLICT (entity_ref) DO UPDATE SET
                    content_raw = EXCLUDED.content_raw,
                    content_sha256 = EXCLUDED.content_sha256,
                    embedding = EXCLUDED.embedding,
                    embedding_768 = COALESCE(EXCLUDED.embedding_768, polydim_v2027_vectors.embedding_768),
                    stiefel_norm = EXCLUDED.stiefel_norm,
                    stiefel_defect = EXCLUDED.stiefel_defect,
                    metadata = EXCLUDED.metadata,
                    updated_at = NOW()
                RETURNING id;
                """,
                (
                    entity_ref,
                    f"Brain Session {conv_id}",
                    summary_text,
                    content_sha,
                    vec1536_str,
                    vec768_str,
                    stiefel_norm,
                    stiefel_defect,
                    str(info["path"]),
                    json.dumps(meta),
                ),
            )
            vec_id = cur.fetchone()[0]

            cur.execute(
                """
                INSERT INTO polydim_v2027_graph_nodes
                    (node_key, name, node_type, domain, namespace, summary, vector_id,
                     embedding, stiefel_defect, properties)
                VALUES
                    (%s, %s, 'brain_session', 'polydim_2027', 'brain_archive', %s, %s,
                     %s::vector, %s, %s::jsonb)
                ON CONFLICT (node_key) DO UPDATE SET
                    summary = EXCLUDED.summary,
                    vector_id = EXCLUDED.vector_id,
                    embedding = EXCLUDED.embedding,
                    stiefel_defect = EXCLUDED.stiefel_defect,
                    properties = EXCLUDED.properties,
                    updated_at = NOW()
                RETURNING node_id;
                """,
                (
                    entity_ref,
                    f"Session {conv_id[:8]}",
                    summary_text[:1000],
                    vec_id,
                    vec1536_str,
                    stiefel_defect,
                    json.dumps(meta),
                ),
            )
            node_id = cur.fetchone()[0]

            cur.execute("SELECT id FROM facts WHERE fact_type = 'brain_session_archive' AND metric_key = %s LIMIT 1;", (conv_id,))
            existing_fact = cur.fetchone()
            if existing_fact:
                fact_id = existing_fact[0]
                cur.execute(
                    """
                    UPDATE facts SET
                        metric_val = %s,
                        detail = %s,
                        inserted_at = %s
                    WHERE id = %s;
                    """,
                    (str(info["total_mb"]), summary_text[:2000], datetime.now(timezone.utc).isoformat(), fact_id),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO facts
                        (fact_type, source_file, version, topic, metric_key, metric_val, metric_unit, detail, certified, inserted_at)
                    VALUES
                        ('brain_session_archive', %s, '7d-v1', 'brain_hygiene', %s, %s, 'MB', %s, 1, %s)
                    RETURNING id;
                    """,
                    (
                        str(info["path"]),
                        conv_id,
                        str(info["total_mb"]),
                        summary_text[:2000],
                        datetime.now(timezone.utc).isoformat(),
                    ),
                )
                fact_id = cur.fetchone()[0]
        conn.commit()
        return {"vector_id": vec_id, "node_id": node_id, "fact_id": fact_id, "stiefel_defect": stiefel_defect}
    finally:
        conn.close()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def archive_heavy_files(info: Dict[str, Any], archive_root: Path, dry_run: bool) -> Tuple[int, float]:
    """Archiva de forma atómica copy -> verify SHA-256 -> journal -> unlink (V-07)."""
    conv_dir: Path = info["path"]
    conv_root_resolved = conv_dir.resolve()
    archive_root_resolved = archive_root.resolve()
    dest_conv = (archive_root_resolved / info["conv_id"]).resolve()
    if archive_root_resolved not in dest_conv.parents:
        raise ValueError(f"Ruta de archivo fuera de archive_root: {dest_conv}")

    moved_count = 0
    moved_bytes = 0
    journal_entries: List[Dict[str, Any]] = []
    for fp, sz, reason in info["heavy_files"]:
        if _is_reparse_link(fp):
            continue
        fp_resolved = fp.resolve()
        if conv_root_resolved not in fp_resolved.parents:
            continue
        rel = fp.relative_to(conv_dir)
        target = (dest_conv / rel).resolve()
        if dest_conv not in target.parents:
            raise ValueError(f"Path traversal detectado en destino: {target}")
        if not dry_run:
            target.parent.mkdir(parents=True, exist_ok=True)
            src_sha = _sha256_file(fp)
            tmp_target = target.with_name(target.name + ".tmp_copy")
            shutil.copy2(str(fp), str(tmp_target))
            dst_sha = _sha256_file(tmp_target)
            if dst_sha != src_sha:
                tmp_target.unlink(missing_ok=True)
                raise IOError(f"SHA-256 mismatch archivando {fp}: src={src_sha[:12]} dst={dst_sha[:12]}")
            os.replace(str(tmp_target), str(target))
            journal_entries.append({
                "src": str(fp),
                "dst": str(target),
                "bytes": sz,
                "sha256": src_sha,
                "reason": reason,
                "archived_at": datetime.now(timezone.utc).isoformat(),
            })
            fp.unlink()
        moved_count += 1
        moved_bytes += sz
    if not dry_run and journal_entries:
        dest_conv.mkdir(parents=True, exist_ok=True)
        journal_path = dest_conv / "archive_journal.jsonl"
        with journal_path.open("a", encoding="utf-8", newline="\n") as jf:
            for ent in journal_entries:
                jf.write(json.dumps(ent, ensure_ascii=False) + "\n")
    return moved_count, round(moved_bytes / (1024.0 * 1024.0), 2)


def main() -> int:
    parser = argparse.ArgumentParser(description="POLYDIM Brain Hygiene & 7-Day pgvector Archiver")
    parser.add_argument("--brain-root", type=Path, default=DEFAULT_BRAIN_ROOT)
    parser.add_argument("--archive-root", type=Path, default=DEFAULT_ARCHIVE_ROOT)
    parser.add_argument("--eval", action="store_true", help="Audita tamaño, steps y conversaciones hipertróficas")
    parser.add_argument("--compact-7d", action="store_true", help="Indexa a PG16 y mueve pesados >= days a _HISTORICO")
    parser.add_argument("--days", type=float, default=7.0, help="Umbral de inactividad en días (default 7.0)")
    parser.add_argument("--dry-run", action="store_true", help="Simula sin escribir en PG16 ni mover archivos")
    parser.add_argument("--aladin-embed", action="store_true", help="Intenta generar embedding_768 en ALADIN")
    parser.add_argument("--exclude-conv", action="append", default=[], help="IDs de conversación a excluir")
    parser.add_argument("--json", action="store_true", help="Salida JSON compacta")
    args = parser.parse_args()

    if not args.eval and not args.compact_7d:
        args.eval = True

    if not args.brain_root.is_dir():
        print(f"[ERROR] brain_root no existe: {args.brain_root}", file=sys.stderr)
        return 1

    now_ts = time.time()
    excluded = set(args.exclude_conv)
    scanned: List[Dict[str, Any]] = []
    for entry in sorted(args.brain_root.iterdir()):
        if not entry.is_dir() or _is_reparse_link(entry) or entry.name in ("tempmediaStorage", ".system_generated"):
            continue
        if entry.name in excluded:
            continue
        scanned.append(scan_brain_folder(entry, now_ts))

    total_mb = round(sum(s["total_mb"] for s in scanned), 2)
    hypertrophic = sorted([s for s in scanned if s["hypertrophic"]], key=lambda x: x["total_bytes"], reverse=True)
    eligible_7d = sorted(
        [s for s in scanned if s["age_days"] >= args.days],
        key=lambda x: x["total_bytes"],
        reverse=True,
    )

    compacted_records: List[Dict[str, Any]] = []
    if args.compact_7d:
        for item in eligible_7d:
            summary = extract_deterministic_summary(item)
            pg_res: Dict[str, Any] = {"dry_run": True}
            if not args.dry_run:
                pg_res = persist_to_pgvector(item, summary, use_aladin_embed=args.aladin_embed)
            moved_n, moved_mb = archive_heavy_files(item, args.archive_root, dry_run=args.dry_run)
            compacted_records.append({
                "conv_id": item["conv_id"],
                "age_days": item["age_days"],
                "total_mb": item["total_mb"],
                "moved_files": moved_n,
                "moved_mb": moved_mb,
                "pg": pg_res,
            })

    report = {
        "status": "OK",
        "exit_code": 0,
        "brain_root": str(args.brain_root),
        "total_dirs": len(scanned),
        "total_mb": total_mb,
        "hypertrophic_count": len(hypertrophic),
        "hypertrophic_top10": [
            {
                "conv_id": h["conv_id"],
                "total_mb": h["total_mb"],
                "transcript_mb": h["transcript_mb"],
                "steps": h["steps_count"],
                "age_days": h["age_days"],
                "heavy_mb": h["heavy_mb"],
            }
            for h in hypertrophic[:10]
        ],
        "eligible_7d_count": len(eligible_7d),
        "eligible_7d_total_mb": round(sum(s["total_mb"] for s in eligible_7d), 2),
        "eligible_7d_reclaimable_mb": round(sum(s["heavy_mb"] for s in eligible_7d), 2),
        "compact_7d_executed": bool(args.compact_7d),
        "dry_run": bool(args.dry_run),
        "compacted_count": len(compacted_records),
        "reclaimed_mb": round(sum(c["moved_mb"] for c in compacted_records), 2),
    }

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(
            f"[BRAIN_HYGIENE] dirs={report['total_dirs']} | total={report['total_mb']} MB | "
            f"hypertrophic={report['hypertrophic_count']} | >= {args.days}d={report['eligible_7d_count']} "
            f"(reclaimable={report['eligible_7d_reclaimable_mb']} MB)"
        )
        for h in report["hypertrophic_top10"]:
            print(
                f"  - {h['conv_id']}: {h['total_mb']} MB | transcript={h['transcript_mb']} MB | "
                f"steps={h['steps']} | age={h['age_days']}d | heavy={h['heavy_mb']} MB"
            )
        if args.compact_7d:
            mode_tag = "DRY-RUN" if args.dry_run else "APPLIED"
            print(
                f"[COMPACT-7D:{mode_tag}] processed={report['compacted_count']} | "
                f"moved_to_archive={report['reclaimed_mb']} MB -> {args.archive_root}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
