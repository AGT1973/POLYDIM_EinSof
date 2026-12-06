#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
Mathesis Vectorized Bio-Mathematics Engine
==========================================
Models FastQC, Biopython (sequences), BLAST (Karlin-Altschul), and DESeq2
(Love-Huber-Anders 2014 median-of-ratios + NB dispersion + VST) directly as
vectorized FP64 operators linked to PmtpShmBus (Stiefel S^{D-1}) and native
Mathesis (.mth) compilation/execution.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from bio_bridge import MathesisBioBridge, _polar_stiefel_project


@dataclass
class BioVectorResult:
    operator: str
    slab_id: int
    shape: Tuple[int, int]
    stiefel_defect: float
    mathesis_exit_code: Optional[int]
    metrics: Dict[str, Any] = field(default_factory=dict)


# ============================================================================
# 1. FASTQC VECTORIZED PHRED ERROR PROBABILITY TENSOR
# ============================================================================
def vectorize_fastqc_phred(
    bridge: MathesisBioBridge,
    qual_strings: List[str],
    min_mean_phred: float = 20.0,
) -> BioVectorResult:
    """
    Exact Phred+33 vectorized formulas:
      Q[r, p] = ord(c) - 33
      P_err[r, p] = 10 ** (-Q[r, p] / 10)
      expected_errors[r] = sum_p P_err[r, p]
    Publishes positional [mean_Q, q10, mean_P_err] tensor onto Stiefel SHM.
    """
    if not qual_strings:
        raise ValueError("Empty quality list")
    lengths = {len(q) for q in qual_strings}
    if len(lengths) != 1 or 0 in lengths:
        raise ValueError("All reads must have equal non-zero length for positional tensor")

    Q = np.array([[ord(c) - 33 for c in s] for s in qual_strings], dtype=np.float64)
    if np.any(Q < 0):
        raise ValueError("Negative Phred score detected (invalid ASCII encoding)")

    P_err = np.power(10.0, -Q / 10.0)
    expected_errors = np.sum(P_err, axis=1)
    mean_q_global = float(np.mean(Q))
    if mean_q_global < min_mean_phred:
        raise ValueError(f"Gate-1 FastQC Veto: mean_phred={mean_q_global:.2f} < {min_mean_phred}")

    # Positional feature matrix (L x 3): [mean_Q, p10_Q, log10(mean_P_err + 1e-12)]
    pos_mean_q = np.mean(Q, axis=0)
    pos_p10_q = np.percentile(Q, 10, axis=0)
    pos_log_err = np.log10(np.mean(P_err, axis=0) + 1e-12)
    feat = np.column_stack([pos_mean_q, pos_p10_q, pos_log_err])
    # Ensure full column rank for Stiefel projection by adding deterministic tiny orthogonal jitter if collinear
    _, s, _ = np.linalg.svd(feat, full_matrices=False)
    if np.any(s <= 1e-12):
        feat = feat + np.linspace(1e-6, 3e-6, feat.size).reshape(feat.shape)

    slab_id, defect, Q_iso = bridge._publish_stiefel_slab(feat)
    return BioVectorResult(
        operator="fastqc_phred_tensor",
        slab_id=slab_id,
        shape=Q_iso.shape,
        stiefel_defect=defect,
        mathesis_exit_code=None,
        metrics={
            "num_reads": len(qual_strings),
            "read_length": Q.shape[1],
            "mean_phred": round(mean_q_global, 4),
            "mean_expected_errors": round(float(np.mean(expected_errors)), 6),
        },
    )


# ============================================================================
# 2. BIOPYTHON / SEQUENCE VECTOR ALGEBRA (k-mer + Shannon Entropy + Geodesic Distance)
# ============================================================================
def vectorize_sequences_algebra(
    bridge: MathesisBioBridge,
    sequences: Dict[str, str],
    k: int = 3,
) -> BioVectorResult:
    """
    Maps DNA sequences to normalized 4^k k-mer vectors on S^{4^k - 1},
    computes Shannon entropy H(s), GC fraction, pairwise geodesic distances
    d_geo(u, v) = arccos(clip(u . v, -1, 1)), and Stiefel basis in PmtpShmBus.
    """
    if len(sequences) < 2:
        raise ValueError("Provide at least 2 sequences for relational vector algebra")
    kmers = ["".join(p) for p in itertools.product("ACGT", repeat=k)]
    idx_map = {km: i for i, km in enumerate(kmers)}

    seq_ids = list(sequences.keys())
    mat = np.zeros((len(kmers), len(seq_ids)), dtype=np.float64)
    entropies: Dict[str, float] = {}
    gc_content: Dict[str, float] = {}

    for col, sid in enumerate(seq_ids):
        seq = sequences[sid].upper().strip()
        if not seq:
            raise ValueError(f"Empty sequence: {sid}")
        gc_content[sid] = round((seq.count("G") + seq.count("C")) / len(seq), 4)
        for i in range(max(0, len(seq) - k + 1)):
            sub = seq[i : i + k]
            idx = idx_map.get(sub)
            if idx is not None:
                mat[idx, col] += 1.0
        total = float(np.sum(mat[:, col]))
        if total <= 0:
            raise ValueError(f"Sequence {sid} has zero valid ACGT {k}-mers")
        probs = mat[:, col] / total
        nz = probs[probs > 0]
        entropies[sid] = round(float(-np.sum(nz * np.log2(nz))), 4)
        # Unit-sphere normalization for geodesic distance
        mat[:, col] /= float(np.linalg.norm(mat[:, col]))

    # Pairwise geodesic distance matrix on S^{4^k - 1}
    cos_sim = np.clip(mat.T @ mat, -1.0, 1.0)
    geodesic_rad = np.arccos(cos_sim)

    slab_id, defect, Q_iso = bridge._publish_stiefel_slab(mat)
    return BioVectorResult(
        operator="biopython_kmer_geodesic",
        slab_id=slab_id,
        shape=Q_iso.shape,
        stiefel_defect=defect,
        mathesis_exit_code=None,
        metrics={
            "seq_ids": seq_ids,
            "k": k,
            "gc_content": gc_content,
            "shannon_entropy_bits": entropies,
            "geodesic_distance_rad": np.round(geodesic_rad, 6).tolist(),
        },
    )


# ============================================================================
# 3. BLAST KARLIN-ALTSCHUL VECTORIZED SCORING & SPECTRAL EMBEDDING
# ============================================================================
def vectorize_blast_karlin_altschul(
    bridge: MathesisBioBridge,
    raw_scores: np.ndarray,
    query_len: int,
    db_len: int,
    lam: float = 0.625,
    k_param: float = 0.41,
) -> BioVectorResult:
    """
    Exact Karlin-Altschul BLAST formulas applied vectorially to a raw score matrix S:
      bit_score = (lambda * S - ln(K)) / ln(2)
      e_value   = K * m * n * exp(-lambda * S)
    Projects the bit-score similarity tensor onto Stiefel SHM.
    """
    S = np.asarray(raw_scores, dtype=np.float64)
    if S.ndim != 2 or S.size == 0 or not np.all(np.isfinite(S)):
        raise ValueError("raw_scores must be a finite 2D matrix")
    if query_len <= 0 or db_len <= 0 or lam <= 0 or k_param <= 0:
        raise ValueError("Invalid Karlin-Altschul parameters (must be > 0)")

    bit_scores = (lam * S - math.log(k_param)) / math.log(2.0)
    e_values = k_param * float(query_len) * float(db_len) * np.exp(-lam * S)

    slab_id, defect, Q_iso = bridge._publish_stiefel_slab(bit_scores)
    return BioVectorResult(
        operator="blast_karlin_altschul",
        slab_id=slab_id,
        shape=Q_iso.shape,
        stiefel_defect=defect,
        mathesis_exit_code=None,
        metrics={
            "max_bit_score": round(float(np.max(bit_scores)), 4),
            "min_e_value": float(np.min(e_values)),
            "significant_hits_1e3": int(np.sum(e_values <= 1e-3)),
            "bit_scores": np.round(bit_scores, 4).tolist(),
        },
    )


# ============================================================================
# 4. DESEQ2 VECTORIZED FORMULAS (Median-of-Ratios + NB Dispersion + VST + Mathesis .mth)
# ============================================================================
def vectorize_deseq2_core(
    bridge: MathesisBioBridge,
    raw_counts: np.ndarray,
    conditions: List[str],
    gene_ids: Optional[List[str]] = None,
    run_mathesis_binary: bool = True,
    work_dir: Optional[Path] = None,
) -> BioVectorResult:
    """
    Exact vectorized core formulas of DESeq2 (Love, Huber & Anders, Genome Biology 2014):
      1. Fail-closed guard: strict non-negative integer raw counts ONLY.
      2. Geometric mean per gene: g_i = exp(mean_j(ln(K_ij))) for rows with all K_ij > 0.
      3. Median-of-ratios size factors: s_j = median_i(K_ij / g_i).
      4. Normalized counts: K_norm = K / s_j.
      5. Log2 Fold Change between conditions + Method-of-Moments NB dispersion:
         alpha_i = max(0, (var_i - mean_i) / mean_i^2).
      6. Post-normalization log2(K_norm + 1) VST matrix -> Stiefel St(G, m) -> Ghost SHM
         -> native Mathesis (.mth) compilation & execution for the active OS.
    """
    K = np.asarray(raw_counts, dtype=np.float64)
    if K.ndim != 2 or K.shape[0] < 2 or K.shape[1] < 4:
        raise ValueError("raw_counts must be 2D with >=2 genes and >=4 samples")
    if not np.all(np.isfinite(K)) or np.any(K < 0) or not np.all(np.equal(np.mod(K, 1.0), 0.0)):
        raise ValueError("DESeq2 Guard Veto: raw_counts must contain strictly non-negative integers")
    if len(conditions) != K.shape[1]:
        raise ValueError("len(conditions) must match number of sample columns")

    uniq_conds = sorted(set(conditions))
    if len(uniq_conds) != 2:
        raise ValueError(f"Expected 2 binary conditions for LFC contrast, got {uniq_conds}")
    ctrl_label, treat_label = uniq_conds[0], uniq_conds[1]
    ctrl_mask = np.array([c == ctrl_label for c in conditions], dtype=bool)
    treat_mask = ~ctrl_mask

    # Median-of-ratios size factors (Love et al. 2014)
    pos_rows = np.all(K > 0, axis=1)
    if not np.any(pos_rows):
        raise ValueError("No gene has strictly positive counts across all samples for geometric mean")
    log_geo_means = np.mean(np.log(K[pos_rows]), axis=1, keepdims=True)
    # Exact Bioconductor DESeq2::estimateSizeFactorsForMatrix formula: exp(median(log(K) - loggeomeans))
    size_factors = np.exp(np.median(np.log(K[pos_rows]) - log_geo_means, axis=0))
    if np.any(size_factors <= 0):
        raise ValueError("Degenerate size factor <= 0")

    K_norm = K / size_factors[None, :]
    mu_ctrl = np.mean(K_norm[:, ctrl_mask], axis=1)
    mu_treat = np.mean(K_norm[:, treat_mask], axis=1)
    lfc = np.log2((mu_treat + 1e-6) / (mu_ctrl + 1e-6))

    # Method-of-moments Negative Binomial dispersion
    mu_all = np.mean(K_norm, axis=1)
    var_all = np.var(K_norm, axis=1, ddof=1)
    alpha_nb = np.maximum(0.0, (var_all - mu_all) / np.maximum(mu_all ** 2, 1e-12))

    # Variance-stabilized expression matrix (post-normalization ONLY) -> Principal Stiefel basis St(G, r)
    # Biological replicates can be collinear after size-factor normalization, so we project onto the
    # non-degenerate principal subspace (s_i > 1e-12 * s_0) to guarantee exact St(G, r) orthonormality.
    vst_mat = np.log2(K_norm + 1.0)
    U_vst, s_vst, _ = np.linalg.svd(vst_mat, full_matrices=False)
    keep = s_vst > (1e-12 * float(s_vst[0]))
    effective_rank = int(np.sum(keep))
    if effective_rank == 0:
        raise ValueError("Degenerate zero VST matrix")
    vst_basis = U_vst[:, keep]
    slab_id, defect, Q_iso = bridge._publish_stiefel_slab(vst_basis)

    mth_rc = None
    if run_mathesis_binary:
        mth_rc = bridge.compile_and_run_mathesis_for_os(dim=1024, work_dir=work_dir)

    g_names = gene_ids or [f"gene_{i}" for i in range(K.shape[0])]
    top_idx = int(np.argmax(np.abs(lfc)))
    return BioVectorResult(
        operator="deseq2_vector_core_and_mathesis",
        slab_id=slab_id,
        shape=Q_iso.shape,
        stiefel_defect=defect,
        mathesis_exit_code=mth_rc,
        metrics={
            "contrast": f"{treat_label}_vs_{ctrl_label}",
            "size_factors": size_factors.tolist(),
            "log2_fold_change": {g_names[i]: round(float(lfc[i]), 4) for i in range(len(g_names))},
            "nb_dispersion_alpha": {g_names[i]: round(float(alpha_nb[i]), 6) for i in range(len(g_names))},
            "top_de_gene": g_names[top_idx],
            "top_de_lfc": round(float(lfc[top_idx]), 4),
            "effective_stiefel_rank": effective_rank,
            "mathesis_target": bridge.profile.mathesis_target,
        },
    )
