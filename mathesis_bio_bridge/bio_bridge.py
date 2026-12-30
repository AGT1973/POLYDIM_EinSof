#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
Mathesis Bio Bridge — OS-Aware Biopython, BLAST+, FastQC & DESeq2 Integration
=============================================================================
Connects 4 standard bioinformatics tools to POLYDIM/Mathesis (PmtpShmBus +
PmtpAdmissibilityGate + Mathesis/mthc.py) using automatic OS dispatch
(Windows native / Windows+WSL2 / Linux native / macOS native).

Strict Scientific Invariants:
  1. FastQC operates as biological Gate 1 (fail-closed on low Phred quality).
  2. Biopython / FASTA sequences are embedded into deterministic k-mer matrices,
     projected onto St(D, k), and relayed zero-copy via PmtpShmBus (with seq_id
     sidecar metadata).
  3. BLAST+ (-outfmt 6) hits are parsed into a numeric bitscore similarity slab.
     Never fakes BLAST hits if blastn/blastp is missing.
  4. DESeq2 requires STRICT RAW INTEGER COUNTS (Negative Binomial assumption).
     Float/NaN/negative/pre-projected matrices are rejected fail-closed BEFORE
     calling Rscript. Stiefel projection + Mathesis compilation happens ONLY
     AFTER DESeq2 on VST / log2FoldChange output.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import itertools
import json
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

SUITE_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(SUITE_ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from pmtp.pmtp_admissibility import PmtpAdmissibilityGate
from pmtp.pmtp_shm_bus import PmtpShmBus
try:
    from mthc import compile_mathesis
except ImportError:
    from Mathesis.mthc import compile_mathesis

from os_dispatch import (
    PlatformProfile,
    build_os_command,
    detect_platform_profile,
    to_wsl_path,
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _polar_stiefel_project(X: np.ndarray) -> Tuple[np.ndarray, float]:
    arr = np.asarray(X, dtype=np.float64)
    if arr.ndim == 1:
        arr = arr[:, None]
    if arr.size == 0 or not np.all(np.isfinite(arr)):
        raise ValueError("Non-finite or empty bio matrix rejected")
    if arr.shape[0] < arr.shape[1]:
        arr = arr.T
    U, s, Vt = np.linalg.svd(arr, full_matrices=False)
    if np.any(s <= 1e-14):
        raise ValueError(f"Rank-deficient bio matrix (min singular value={float(np.min(s)):.3e})")
    Q = PmtpAdmissibilityGate.canonical_gauge_fix(U @ Vt)
    defect = float(np.linalg.norm(Q.T @ Q - np.eye(Q.shape[1], dtype=np.float64), ord="fro"))
    return Q, defect


@dataclass
class BioBridgeReceipt:
    tool: str
    status: str  # "OK" | "VETOED_GATE1" | "TOOL_MISSING" | "ERROR"
    backend: str
    os_family: str
    slab_id: Optional[int] = None
    stiefel_defect: Optional[float] = None
    mathesis_exit_code: Optional[int] = None
    latency_ms: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)


# Embedded R script for real DESeq2 execution (invoked via native Rscript or WSL2 Rscript)
DESEQ2_R_SCRIPT = r"""
args <- commandArgs(trailingOnly = TRUE)
counts_csv <- args[1]
coldata_csv <- args[2]
design_str <- args[3]
out_res_csv <- args[4]
out_vst_csv <- args[5]

suppressPackageStartupMessages(library(DESeq2))
cts <- as.matrix(read.csv(counts_csv, row.names = 1, check.names = FALSE))
storage.mode(cts) <- "integer"
coldata <- read.csv(coldata_csv, row.names = 1, stringsAsFactors = TRUE)
coldata <- coldata[colnames(cts), , drop = FALSE]

dds <- DESeqDataSetFromMatrix(countData = cts, colData = coldata, design = as.formula(design_str))
dds <- DESeq(dds, quiet = TRUE)
res <- as.data.frame(results(dds))
write.csv(res, file = out_res_csv)

vsd <- varianceStabilizingTransformation(dds, blind = FALSE)
write.csv(assay(vsd), file = out_vst_csv)
"""


class MathesisBioBridge:
    """OS-aware bridge connecting Biopython, BLAST+, FastQC & DESeq2 to Mathesis/PMTP."""

    def __init__(self, shm_prefix: str = "mathesis_bio") -> None:
        self.profile: PlatformProfile = detect_platform_profile()
        self.gate = PmtpAdmissibilityGate(stiefel_tol=1e-12, grassmann_tol=1e-6, basis_cosine_min=0.99)
        self.bus = PmtpShmBus(
            prefix=shm_prefix,
            max_slabs=32,
            max_dim=131072,
            backend=self.profile.shm_backend,
        )
        self._next_slab_id = 1

    def _publish_stiefel_slab(self, mat: np.ndarray) -> Tuple[int, float, np.ndarray]:
        Q, _ = _polar_stiefel_project(mat)
        verdict = self.gate.evaluate(Q, reference=Q, mode="basis_fixed", mth_compilable=True)
        if not verdict.admitted:
            raise ValueError(f"Admissibility gate rejected bio tensor: {verdict.reason}")

        slab_id = self._next_slab_id
        self._next_slab_id += 1
        flat = np.ascontiguousarray(Q.ravel(), dtype=np.float64)
        self.bus.allocate_tensor_slab(slab_id=slab_id, num_elements=flat.size, dtype=np.float64)
        if not self.bus.publish_snapshot_atomic(slab_id=slab_id, data=flat):
            raise RuntimeError(f"SHM publish failed on slab_id={slab_id}")

        slot, _ = self.bus.acquire_reader_lease(slab_id=slab_id)
        try:
            info = self.bus.slabs[slab_id]
            offset = 64 + (slot * info["payload_bytes"])
            view = np.ndarray(shape=(info["num_elements"],), dtype=np.float64, buffer=info["shm"].buf, offset=offset)
            recovered = view.copy().reshape(Q.shape)
        finally:
            self.bus.release_reader_lease(slab_id=slab_id, slot=slot)
        return slab_id, float(verdict.stiefel_defect), recovered

    # ------------------------------------------------------------------
    # 1. FASTQC -> BIOLOGICAL GATE 1 (OS-dispatched FastQC or explicit Phred fallback)
    # ------------------------------------------------------------------
    def fastqc_gate(
        self,
        fastq_path: str | Path,
        min_mean_phred: float = 20.0,
        allow_builtin_fallback: bool = True,
    ) -> BioBridgeReceipt:
        t0 = time.perf_counter()
        fpath = Path(fastq_path).resolve()
        res = self.profile.tools["fastqc"]

        if res.available:
            with tempfile.TemporaryDirectory(prefix="fqc_") as tmp:
                cmd = build_os_command(res, ["--extract", "-o", tmp, str(fpath)], path_arg_indices=[2, 3])
                proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
                if proc.returncode != 0:
                    return BioBridgeReceipt(
                        tool="fastqc",
                        status="ERROR",
                        backend=res.backend,
                        os_family=self.profile.os_family,
                        latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                        metadata={"returncode": proc.returncode, "stderr": proc.stderr[:300]},
                    )
                data_files = list(Path(tmp).rglob("fastqc_data.txt"))
                flags: Dict[str, str] = {}
                if data_files:
                    for line in data_files[0].read_text(encoding="utf-8", errors="ignore").splitlines():
                        if line.startswith(">>") and not line.startswith(">>END_MODULE"):
                            parts = line[2:].split("\t")
                            if len(parts) == 2:
                                flags[parts[0].strip()] = parts[1].strip().upper()
                pbq = flags.get("Per base sequence quality", "FAIL")
                status = "OK" if pbq in ("PASS", "WARN") else "VETOED_GATE1"
                return BioBridgeReceipt(
                    tool="fastqc",
                    status=status,
                    backend=res.backend,
                    os_family=self.profile.os_family,
                    latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    metadata={"sha256": _sha256_file(fpath), "fastqc_modules": flags},
                )

        if not allow_builtin_fallback:
            return BioBridgeReceipt(
                tool="fastqc",
                status="TOOL_MISSING",
                backend="missing",
                os_family=self.profile.os_family,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                metadata={"install_hint": res.install_hint},
            )

        # Explicitly labeled pure-Python Phred+33 fallback (never disguised as FastQC CLI)
        opener = gzip.open if fpath.suffix == ".gz" else open
        phred_scores: List[float] = []
        read_count = 0
        with opener(fpath, "rt", encoding="utf-8") as fh:
            while True:
                h = fh.readline()
                if not h:
                    break
                seq = fh.readline().strip()
                _plus = fh.readline()
                qual = fh.readline().strip()
                if not qual or len(qual) != len(seq):
                    return BioBridgeReceipt(
                        tool="fastqc",
                        status="VETOED_GATE1",
                        backend="builtin_phred_fallback",
                        os_family=self.profile.os_family,
                        latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                        metadata={"reason": "MALFORMED_FASTQ_RECORD", "read_index": read_count},
                    )
                phred_scores.extend(ord(c) - 33 for c in qual)
                read_count += 1

        mean_q = float(np.mean(phred_scores)) if phred_scores else 0.0
        min_q = float(np.min(phred_scores)) if phred_scores else 0.0
        status = "OK" if (read_count > 0 and mean_q >= min_mean_phred) else "VETOED_GATE1"
        return BioBridgeReceipt(
            tool="fastqc",
            status=status,
            backend="builtin_phred_fallback",
            os_family=self.profile.os_family,
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            metadata={
                "sha256": _sha256_file(fpath),
                "reads": read_count,
                "mean_phred": round(mean_q, 3),
                "min_phred": min_q,
                "threshold": min_mean_phred,
                "fastqc_cli_install_hint": res.install_hint,
            },
        )

    # ------------------------------------------------------------------
    # 2. BIOPYTHON (FASTA -> k-mer matrix -> Stiefel -> Ghost SHM Slab)
    # ------------------------------------------------------------------
    def biopython_to_stiefel_slab(self, fasta_path: str | Path, k: int = 3) -> BioBridgeReceipt:
        t0 = time.perf_counter()
        fpath = Path(fasta_path).resolve()
        bio_res = self.profile.tools["biopython"]

        records: List[Tuple[str, str]] = []
        if bio_res.available:
            from Bio import SeqIO  # type: ignore
            for rec in SeqIO.parse(str(fpath), "fasta"):
                records.append((str(rec.id), str(rec.seq).upper()))
            backend_used = "biopython_SeqIO"
        else:
            # Explicit built-in FASTA parser fallback
            cur_id: Optional[str] = None
            chunks: List[str] = []
            for line in fpath.read_text(encoding="utf-8").splitlines():
                s = line.strip()
                if not s:
                    continue
                if s.startswith(">"):
                    if cur_id is not None:
                        records.append((cur_id, "".join(chunks).upper()))
                    cur_id = s[1:].split()[0]
                    chunks = []
                else:
                    chunks.append(s)
            if cur_id is not None:
                records.append((cur_id, "".join(chunks).upper()))
            backend_used = "builtin_fasta_fallback"

        if not records:
            return BioBridgeReceipt(
                tool="biopython",
                status="ERROR",
                backend=backend_used,
                os_family=self.profile.os_family,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                metadata={"reason": "EMPTY_FASTA"},
            )

        kmers = ["".join(p) for p in itertools.product("ACGT", repeat=k)]
        kmer_idx = {km: i for i, km in enumerate(kmers)}
        mat = np.zeros((len(kmers), len(records)), dtype=np.float64)
        for col, (_sid, seq) in enumerate(records):
            for i in range(max(0, len(seq) - k + 1)):
                sub = seq[i : i + k]
                idx = kmer_idx.get(sub)
                if idx is not None:
                    mat[idx, col] += 1.0
            norm = np.linalg.norm(mat[:, col])
            if norm > 0:
                mat[:, col] /= norm

        slab_id, defect, _ = self._publish_stiefel_slab(mat)
        return BioBridgeReceipt(
            tool="biopython",
            status="OK",
            backend=backend_used,
            os_family=self.profile.os_family,
            slab_id=slab_id,
            stiefel_defect=defect,
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            metadata={
                "sha256": _sha256_file(fpath),
                "seq_ids": [r[0] for r in records],
                "kmer_dim": len(kmers),
                "num_sequences": len(records),
                "biopython_install_hint": "" if bio_res.available else bio_res.install_hint,
            },
        )

    # ------------------------------------------------------------------
    # 3. BLAST+ (OS-dispatched blastn/blastp -outfmt 6 -> Similarity Slab)
    # ------------------------------------------------------------------
    @staticmethod
    def parse_blast_outfmt6(tsv_text: str) -> List[Dict[str, Any]]:
        hits: List[Dict[str, Any]] = []
        for line in tsv_text.splitlines():
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            cols = s.split("\t")
            if len(cols) >= 12:
                hits.append(
                    {
                        "qseqid": cols[0],
                        "sseqid": cols[1],
                        "pident": float(cols[2]),
                        "length": int(cols[3]),
                        "evalue": float(cols[10]),
                        "bitscore": float(cols[11]),
                    }
                )
        return hits

    def blast_to_similarity_slab(
        self,
        query_fasta: str | Path,
        subject_fasta: str | Path,
        program: str = "blastn",
        evalue_max: float = 1e-3,
    ) -> BioBridgeReceipt:
        t0 = time.perf_counter()
        res = self.profile.tools.get(program)
        if res is None or not res.available:
            hint = res.install_hint if res else f"Install {program}"
            return BioBridgeReceipt(
                tool=program,
                status="TOOL_MISSING",
                backend="missing",
                os_family=self.profile.os_family,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                metadata={"install_hint": hint},
            )

        qpath = str(Path(query_fasta).resolve())
        spath = str(Path(subject_fasta).resolve())
        cmd = build_os_command(
            res,
            ["-query", qpath, "-subject", spath, "-evalue", str(evalue_max), "-outfmt", "6"],
            path_arg_indices=[1, 3],
        )
        proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=180)
        if proc.returncode != 0:
            return BioBridgeReceipt(
                tool=program,
                status="ERROR",
                backend=res.backend,
                os_family=self.profile.os_family,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                metadata={"returncode": proc.returncode, "stderr": proc.stderr[:300]},
            )

        hits = self.parse_blast_outfmt6(proc.stdout)
        if not hits:
            return BioBridgeReceipt(
                tool=program,
                status="OK",
                backend=res.backend,
                os_family=self.profile.os_family,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                metadata={"hits": 0},
            )

        qids = sorted({h["qseqid"] for h in hits})
        sids = sorted({h["sseqid"] for h in hits})
        M = np.zeros((len(qids), len(sids)), dtype=np.float64)
        for h in hits:
            M[qids.index(h["qseqid"]), sids.index(h["sseqid"])] = max(
                M[qids.index(h["qseqid"]), sids.index(h["sseqid"])], h["bitscore"]
            )
        slab_id, defect, _ = self._publish_stiefel_slab(M)
        return BioBridgeReceipt(
            tool=program,
            status="OK",
            backend=res.backend,
            os_family=self.profile.os_family,
            slab_id=slab_id,
            stiefel_defect=defect,
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            metadata={"hits": len(hits), "qids": qids, "sids": sids},
        )

    # ------------------------------------------------------------------
    # 4. DESEQ2 (Strict Raw-Integer Guard -> OS-dispatched Rscript -> Post-DESeq2 Stiefel + Mathesis)
    # ------------------------------------------------------------------
    @staticmethod
    def validate_raw_integer_counts(counts_csv: Path) -> Tuple[bool, str, Tuple[int, int]]:
        """Enforces Negative Binomial precondition: raw non-negative integer counts only."""
        with counts_csv.open("r", encoding="utf-8", newline="") as fh:
            reader = list(csv.reader(fh))
        if len(reader) < 2 or len(reader[0]) < 3:
            return False, "INSUFFICIENT_GENES_OR_SAMPLES", (0, 0)
        n_genes = len(reader) - 1
        n_samples = len(reader[0]) - 1
        for r_idx, row in enumerate(reader[1:], start=1):
            for c_idx, val in enumerate(row[1:], start=1):
                s = val.strip()
                if not s:
                    return False, f"EMPTY_CELL(r={r_idx},c={c_idx})", (n_genes, n_samples)
                try:
                    f = float(s)
                except ValueError:
                    return False, f"NON_NUMERIC(r={r_idx},c={c_idx},val={s})", (n_genes, n_samples)
                if not np.isfinite(f) or f < 0.0 or not f.is_integer():
                    return False, f"NON_INTEGER_OR_NEGATIVE_COUNT(r={r_idx},c={c_idx},val={s})", (n_genes, n_samples)
        return True, "RAW_INTEGER_COUNTS_VALID", (n_genes, n_samples)

    def deseq2_to_stiefel_slab(
        self,
        counts_csv: str | Path,
        coldata_csv: str | Path,
        design: str = "~ condition",
        run_mathesis_post: bool = True,
    ) -> BioBridgeReceipt:
        t0 = time.perf_counter()
        cpath = Path(counts_csv).resolve()
        dpath = Path(coldata_csv).resolve()

        # Mandatory Gate 1: Reject floats / NaNs / pre-projected matrices BEFORE DESeq2
        valid_counts, reason, shape = self.validate_raw_integer_counts(cpath)
        if not valid_counts:
            return BioBridgeReceipt(
                tool="deseq2",
                status="VETOED_GATE1",
                backend="raw_count_guard",
                os_family=self.profile.os_family,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                metadata={"reason": reason, "shape": shape},
            )

        r_res = self.profile.tools["Rscript"]
        if not r_res.available:
            return BioBridgeReceipt(
                tool="deseq2",
                status="TOOL_MISSING",
                backend="missing",
                os_family=self.profile.os_family,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                metadata={"counts_guard": reason, "shape": shape, "install_hint": r_res.install_hint},
            )

        with tempfile.TemporaryDirectory(prefix="deseq2_") as tmp:
            tmp_dir = Path(tmp)
            script_path = tmp_dir / "run_deseq2.R"
            out_res = tmp_dir / "deseq2_results.csv"
            out_vst = tmp_dir / "deseq2_vst.csv"
            script_path.write_text(DESEQ2_R_SCRIPT, encoding="utf-8")

            cmd = build_os_command(
                r_res,
                [str(script_path), str(cpath), str(dpath), design, str(out_res), str(out_vst)],
                path_arg_indices=[0, 1, 2, 4, 5],
            )
            proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300)
            if proc.returncode != 0 or not out_vst.exists():
                return BioBridgeReceipt(
                    tool="deseq2",
                    status="ERROR",
                    backend=r_res.backend,
                    os_family=self.profile.os_family,
                    latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    metadata={"returncode": proc.returncode, "stderr": proc.stderr[:400]},
                )

            # Post-DESeq2 ONLY: load VST matrix -> Stiefel -> Ghost SHM -> native Mathesis
            with out_vst.open("r", encoding="utf-8", newline="") as fh:
                rows = list(csv.reader(fh))
            gene_ids = [r[0] for r in rows[1:]]
            vst_mat = np.array([[float(x) for x in r[1:]] for r in rows[1:]], dtype=np.float64)
            slab_id, defect, _ = self._publish_stiefel_slab(vst_mat)

            mth_rc = None
            if run_mathesis_post:
                mth_rc = self.compile_and_run_mathesis_for_os(dim=1024, work_dir=tmp_dir)

            return BioBridgeReceipt(
                tool="deseq2",
                status="OK",
                backend=r_res.backend,
                os_family=self.profile.os_family,
                slab_id=slab_id,
                stiefel_defect=defect,
                mathesis_exit_code=mth_rc,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                metadata={"genes": len(gene_ids), "design": design, "mathesis_target": self.profile.mathesis_target},
            )

    def compile_and_run_mathesis_for_os(self, dim: int = 1024, work_dir: Optional[Path] = None) -> int:
        """Selects win64 PE32+ (.exe) on Windows or linux64 ELF64 on Linux automatically."""
        out_dir = work_dir or Path(tempfile.mkdtemp(prefix="mth_bio_"))
        bin_path = out_dir / f"bio_stiefel_{dim}{self.profile.binary_ext}"
        ir = (
            f"ROT_LIE_SO|DEST=0x1000|D={dim}|SAGES=EULER\n"
            f"RETRACT_STIEFEL|DEST=0x1000|D={dim}\n"
            f"COLLAPSE_MMIO|DEST=0x0000|A=0x1000|D={dim}\n"
            f"HALT_EQUILIBRIUM|DEST=0x1000|D={dim}"
        )
        compile_mathesis(
            source=ir,
            output_path=str(bin_path),
            target=self.profile.mathesis_target,
            compile_only=False,
        )
        proc = subprocess.run([str(bin_path)], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15)
        return int(proc.returncode)

    def close(self) -> None:
        try:
            self.bus.stop_watchdog()
        except Exception:
            pass
        for sid in list(self.bus.slabs.keys()):
            try:
                shm = self.bus.slabs[sid]["shm"]
                shm.close()
                shm.unlink()
            except Exception:
                pass
        self.bus.slabs.clear()


if __name__ == "__main__":
    bridge = MathesisBioBridge()
    try:
        print(json.dumps(asdict(bridge.profile), indent=2, ensure_ascii=False))
    finally:
        bridge.close()
