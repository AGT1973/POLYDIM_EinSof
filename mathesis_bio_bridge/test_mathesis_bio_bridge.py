#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Unit & Adversarial Tests for OS-Aware Mathesis Bio Bridge
=========================================================
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

BRIDGE_DIR = Path(__file__).resolve().parent
if str(BRIDGE_DIR) not in sys.path:
    sys.path.insert(0, str(BRIDGE_DIR))

from os_dispatch import (
    ToolResolution,
    build_os_command,
    detect_os_family,
    detect_platform_profile,
    from_wsl_path,
    to_wsl_path,
)
from bio_bridge import MathesisBioBridge
from bio_vector_math import (
    vectorize_blast_karlin_altschul,
    vectorize_deseq2_core,
    vectorize_fastqc_phred,
    vectorize_sequences_algebra,
)
import numpy as np


def test_os_family_and_wsl_path_dispatch():
    assert detect_os_family("Windows") == "windows"
    assert detect_os_family("Linux") == "linux"
    assert detect_os_family("Darwin") == "macos"

    assert to_wsl_path(r"E:\Polydim_2027_core\reads.fastq.gz") == "/mnt/e/Polydim_2027_core/reads.fastq.gz"
    assert from_wsl_path("/mnt/e/Polydim_2027_core/reads.fastq.gz") == r"E:\Polydim_2027_core\reads.fastq.gz"

    wsl_tool = ToolResolution(
        tool="blastn",
        available=True,
        backend="wsl2",
        command_prefix=("wsl", "/usr/bin/blastn"),
        resolved_path="/usr/bin/blastn",
        install_hint="",
    )
    cmd = build_os_command(wsl_tool, ["-query", r"E:\a.fa", "-outfmt", "6"], path_arg_indices=[1])
    assert cmd == ["wsl", "/usr/bin/blastn", "-query", "/mnt/e/a.fa", "-outfmt", "6"]

    linux_tool = ToolResolution(
        tool="blastn",
        available=True,
        backend="native",
        command_prefix=("/usr/bin/blastn",),
        resolved_path="/usr/bin/blastn",
        install_hint="",
    )
    cmd_lin = build_os_command(linux_tool, ["-query", "/data/a.fa", "-outfmt", "6"], path_arg_indices=[1])
    assert cmd_lin == ["/usr/bin/blastn", "-query", "/data/a.fa", "-outfmt", "6"]


def test_fastqc_gate_pass_and_adversarial_veto(tmp_path: Path):
    good_fq = tmp_path / "good.fastq"
    # 'I' = ASCII 73 -> Phred 40 (high quality)
    good_fq.write_text("@r1\nACGTACGTACGT\n+\nIIIIIIIIIIII\n@r2\nTGCATGCATGCA\n+\nIIIIIIIIIIII\n", encoding="utf-8")

    bad_fq = tmp_path / "lowq.fastq"
    # '#' = ASCII 35 -> Phred 2 (low quality -> must veto)
    bad_fq.write_text("@r1\nACGTACGTACGT\n+\n############\n", encoding="utf-8")

    bridge = MathesisBioBridge(shm_prefix="test_bio_fqc")
    try:
        r_good = bridge.fastqc_gate(good_fq, min_mean_phred=20.0)
        assert r_good.status == "OK"
        assert r_good.metadata["mean_phred"] == 40.0

        r_bad = bridge.fastqc_gate(bad_fq, min_mean_phred=20.0)
        assert r_bad.status == "VETOED_GATE1"
    finally:
        bridge.close()


def test_biopython_fasta_to_stiefel_shm_slab(tmp_path: Path):
    fa = tmp_path / "genes.fasta"
    fa.write_text(
        ">gene_alpha\nACGTACGTACGTAAATTTGGGCCCACGTACGT\n"
        ">gene_beta\nTTTTCCCCAAAAGGGGTTTTCCCCAAAAGGGG\n"
        ">gene_gamma\nCGCGCGCGTATATATACGCGCGCGTATATATA\n",
        encoding="utf-8",
    )
    bridge = MathesisBioBridge(shm_prefix="test_bio_fa")
    try:
        rcpt = bridge.biopython_to_stiefel_slab(fa, k=3)
        assert rcpt.status == "OK"
        assert rcpt.slab_id == 1
        assert rcpt.stiefel_defect is not None and rcpt.stiefel_defect < 1e-13
        assert rcpt.metadata["seq_ids"] == ["gene_alpha", "gene_beta", "gene_gamma"]
    finally:
        bridge.close()


def test_blast_parser_and_deseq2_raw_integer_guard(tmp_path: Path):
    hits = MathesisBioBridge.parse_blast_outfmt6(
        "q1\ts1\t98.5\t120\t2\t0\t1\t120\t1\t120\t1e-55\t210.5\n"
    )
    assert len(hits) == 1 and hits[0]["bitscore"] == 210.5

    # Adversarial float/NaN counts MUST be vetoed BEFORE DESeq2
    bad_counts = tmp_path / "float_counts.csv"
    bad_counts.write_text("gene,s1,s2\ng1,10.5,20\ng2,5,NaN\n", encoding="utf-8")
    coldata = tmp_path / "coldata.csv"
    coldata.write_text("sample,condition\ns1,ctrl\ns2,treat\n", encoding="utf-8")

    good_counts = tmp_path / "int_counts.csv"
    good_counts.write_text("gene,s1,s2\ng1,10,25\ng2,100,42\n", encoding="utf-8")

    bridge = MathesisBioBridge(shm_prefix="test_bio_ds2")
    try:
        r_veto = bridge.deseq2_to_stiefel_slab(bad_counts, coldata)
        assert r_veto.status == "VETOED_GATE1"
        assert "NON_INTEGER" in r_veto.metadata["reason"]

        ok_int, reason, shape = bridge.validate_raw_integer_counts(good_counts)
        assert ok_int is True and reason == "RAW_INTEGER_COUNTS_VALID" and shape == (2, 2)
    finally:
        bridge.close()


def test_os_dispatched_mathesis_native_execution(tmp_path: Path):
    profile = detect_platform_profile()
    assert profile.os_family in ("windows", "linux", "macos")
    bridge = MathesisBioBridge(shm_prefix="test_bio_mth")
    try:
        rc = bridge.compile_and_run_mathesis_for_os(dim=1024, work_dir=tmp_path)
        assert rc == 0
    finally:
        bridge.close()


def test_vectorized_fastqc_phred_and_biopython_geodesic():
    bridge = MathesisBioBridge(shm_prefix="test_bio_vec1")
    try:
        # 1. FastQC vectorized Phred error tensor ('I'=Q40 -> P_err=1e-4, '?'=Q30 -> P_err=1e-3)
        r_fq = vectorize_fastqc_phred(bridge, ["IIIIIIIIII", "??????????", "II??II??I?"], min_mean_phred=20.0)
        assert r_fq.slab_id == 1
        assert r_fq.stiefel_defect < 1e-13
        assert r_fq.metrics["mean_phred"] == pytest.approx(35.0, abs=1e-4)

        # Low-Phred veto
        with pytest.raises(ValueError, match="Gate-1 FastQC Veto"):
            vectorize_fastqc_phred(bridge, ["##########", "##########"], min_mean_phred=20.0)

        # 2. Biopython k-mer geodesic algebra
        r_seq = vectorize_sequences_algebra(
            bridge,
            {
                "s_gc": "GCGCGCGCGCGCGCGCGCGC",
                "s_at": "ATATATATATATATATATAT",
                "s_mix": "ACGTACGTACGTACGTACGT",
            },
            k=3,
        )
        assert r_seq.slab_id == 2
        assert r_seq.stiefel_defect < 1e-13
        assert r_seq.metrics["gc_content"]["s_gc"] == 1.0
        assert r_seq.metrics["gc_content"]["s_at"] == 0.0
        # Orthogonal k-mer sets (pure GC vs pure AT) -> geodesic distance == pi/2 (~1.5708 rad)
        d_gc_at = r_seq.metrics["geodesic_distance_rad"][0][1]
        assert d_gc_at == pytest.approx(np.pi / 2.0, abs=1e-4)
    finally:
        bridge.close()


def test_vectorized_blast_karlin_altschul_and_deseq2_core(tmp_path: Path):
    bridge = MathesisBioBridge(shm_prefix="test_bio_vec2")
    try:
        # 3. BLAST Karlin-Altschul exact formulas
        raw_scores = np.array([[80.0, 12.0, 5.0], [10.0, 95.0, 14.0], [6.0, 15.0, 70.0]], dtype=np.float64)
        r_bl = vectorize_blast_karlin_altschul(bridge, raw_scores, query_len=500, db_len=1_000_000)
        assert r_bl.slab_id == 1
        assert r_bl.stiefel_defect < 1e-13
        assert r_bl.metrics["significant_hits_1e3"] == 3
        assert r_bl.metrics["min_e_value"] < 1e-15

        # 4. DESeq2 core vectorized formulas (exact 4x upregulation -> LFC == +2.0 on gene_up)
        # Samples: ctrl_1, ctrl_2, treat_1 (2x library depth!), treat_2
        counts = np.array(
            [
                [100, 100, 200, 100],   # housekeeping 1 (unchanged after size factor)
                [200, 200, 400, 200],   # housekeeping 2 (unchanged)
                [50,  50,  400, 200],   # gene_up: true 4x increase -> log2(4) = +2.0
                [400, 400, 200, 100],   # gene_down: true 0.25x -> log2(0.25) = -2.0
                [150, 160, 310, 155],   # housekeeping 3
            ],
            dtype=np.float64,
        )
        r_ds = vectorize_deseq2_core(
            bridge,
            raw_counts=counts,
            conditions=["ctrl", "ctrl", "treat", "treat"],
            gene_ids=["hk1", "hk2", "gene_up", "gene_down", "hk3"],
            run_mathesis_binary=True,
            work_dir=tmp_path,
        )
        assert r_ds.slab_id == 2
        assert r_ds.stiefel_defect < 1e-13
        assert r_ds.mathesis_exit_code == 0
        # Exact recovery of 2x library depth ratio between treat_1 and ctrl_1
        sf = r_ds.metrics["size_factors"]
        assert (sf[2] / sf[0]) == pytest.approx(2.0, abs=1e-5)
        assert r_ds.metrics["log2_fold_change"]["gene_up"] == pytest.approx(2.0, abs=1e-3)
        assert r_ds.metrics["log2_fold_change"]["gene_down"] == pytest.approx(-2.0, abs=1e-3)
        assert abs(r_ds.metrics["log2_fold_change"]["hk1"]) < 1e-3

        # Adversarial veto: float/NaN counts must raise ValueError
        bad = counts.copy()
        bad[0, 0] = 10.5
        with pytest.raises(ValueError, match="DESeq2 Guard Veto"):
            vectorize_deseq2_core(bridge, bad, ["ctrl", "ctrl", "treat", "treat"], run_mathesis_binary=False)
    finally:
        bridge.close()
