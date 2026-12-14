"""
PMTP: Physical Manifold Transport Protocol & Inter-Process Latent Alignment
"""

from .pmtp_types import (
    PmtpCompactHeader,
    AtelierSlabHeader,
    HEADER_COMPACT_SIZE,
    PMTP_ABI_KIND_COMPACT,
    PMTP_ABI_KIND_ATELIER,
    inspect_header_64b,
    transcode_atelier_slab_to_pmtp_bus,
)
from .pmtp_shm_bus import PmtpShmBus
from .pmtp_stiefel import PmtpStiefelAdapter
from .pmtp_procrustes import PmtpOrthogonalProcrustes
from .pmtp_admissibility import PmtpAdmissibilityGate, AdmissibilityVerdict
from .pmtp_conformal_control import WeightedConformalControlX, ConformalControlVerdict
from .pmtp_ternary_stiefel import (
    TernaryStiefelBridge,
    TernaryProjectionVerdict,
    pack_ternary_2bit,
    unpack_ternary_2bit,
    quantize_to_ternary,
    ternary_edge_matmul,
)
from .pmtp_asymmetric_paging import (
    PmtpAsymmetricPager,
    AsymmetricPageEntry,
    PageKind,
)
from .pmtp_sheaf_hodge import (
    CellularSheafRouter,
    HodgeDecompositionResult,
    SheafDiffusionResult,
    SubmersionSplitResult,
)
from .pmtp_weight_space import (
    SafetensorsWeightSpaceOps,
    TensorWeightMetrics,
    WeightSpaceReport,
)
from .pmtp_decoder import PmtpHypothesisEncoder, PmtpHypothesisDecoder, PmtpCausalDAGReasoner
from .pmtp_channel import PmtpChannel
from .pmtp_security import (
    SAFE_WEIGHT_EXTENSIONS,
    assert_safe_checkpoint_path,
    build_safe_hf_load_kwargs,
    load_numpy_safe,
)
from .pmtp_aladin import AladinTelepathyClient
from .pmtp_residual_splice import (
    ResidualStreamSpliceHook,
    StiefelImpedanceProjector,
    AttentionSummaryPooling,
    stiefel_polar_retraction_order4,
    orthogonal_procrustes_alignment,
    neumaier_sum,
)
from .pmtp_kv_cache_bridge import (
    PmtpSharedKVCacheBridge,
)
from .pmtp_kv_watermark_shield import (
    FragileKVWatermarkVerdict,
    PmtpFragileKVWatermarkShield,
)
from .pmtp_metrics import (
    PmtpMetricsCollector,
    measure_unembedding_orthogonal_energy,
)
from .pmtp_sota_operators import (
    sketched_mttkrp_neumaier,
)
from .pmtp_latent_dynamics import (
    LatentGeometryReport,
    EquilibriumStopVerdict,
    LinearEquilibriumProbe,
    LayerInfluenceVerdict,
    MvmSoulReport,
    MvmSoulPruner,
    measure_radial_excess_and_collapse,
)
from .symplectic_minkowski import (
    neumaier_norm,
    neumaier_minkowski_inner_product,
    dual_shear_symplectic_rotation_2d,
    high_dim_torus_symplectic_flow,
    exact_log_symplectic_contraction,
    minkowski_hyperbolic_retraction,
    build_canonical_symplectic_matrix,
    compute_orthogonality_defect,
    compute_symplectic_defect,
    unitary_symplectic_stiefel_evaluation,
)

# Alias ergonómicos para desarrolladores
StiefelAdapter = PmtpStiefelAdapter
ProcrustesAligner = PmtpOrthogonalProcrustes
PmtpProcrustesAligner = PmtpOrthogonalProcrustes

__version__ = "1.0.0"
__all__ = [
    "PmtpCompactHeader",
    "AtelierSlabHeader",
    "HEADER_COMPACT_SIZE",
    "PMTP_ABI_KIND_COMPACT",
    "PMTP_ABI_KIND_ATELIER",
    "inspect_header_64b",
    "transcode_atelier_slab_to_pmtp_bus",
    "PmtpShmBus",
    "PmtpChannel",
    "PmtpStiefelAdapter",
    "StiefelAdapter",
    "PmtpOrthogonalProcrustes",
    "PmtpAdmissibilityGate",
    "AdmissibilityVerdict",
    "WeightedConformalControlX",
    "ConformalControlVerdict",
    "TernaryStiefelBridge",
    "TernaryProjectionVerdict",
    "pack_ternary_2bit",
    "unpack_ternary_2bit",
    "quantize_to_ternary",
    "ternary_edge_matmul",
    "PmtpAsymmetricPager",
    "AsymmetricPageEntry",
    "PageKind",
    "CellularSheafRouter",
    "HodgeDecompositionResult",
    "SheafDiffusionResult",
    "SubmersionSplitResult",
    "SafetensorsWeightSpaceOps",
    "TensorWeightMetrics",
    "WeightSpaceReport",
    "ProcrustesAligner",
    "PmtpProcrustesAligner",
    "PmtpHypothesisEncoder",
    "PmtpHypothesisDecoder",
    "PmtpCausalDAGReasoner",
    "SAFE_WEIGHT_EXTENSIONS",
    "assert_safe_checkpoint_path",
    "build_safe_hf_load_kwargs",
    "load_numpy_safe",
    "AladinTelepathyClient",
    "ResidualStreamSpliceHook",
    "StiefelImpedanceProjector",
    "AttentionSummaryPooling",
    "PmtpSharedKVCacheBridge",
    "LatentGeometryReport",
    "EquilibriumStopVerdict",
    "LinearEquilibriumProbe",
    "LayerInfluenceVerdict",
    "MvmSoulReport",
    "MvmSoulPruner",
    "measure_radial_excess_and_collapse",
    "stiefel_polar_retraction_order4",
    "orthogonal_procrustes_alignment",
    "neumaier_sum",
]
