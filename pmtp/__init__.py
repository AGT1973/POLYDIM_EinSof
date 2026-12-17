"""
PMTP: Physical Manifold Transport Protocol & Inter-Process Latent Alignment
"""

from importlib import import_module
from typing import TYPE_CHECKING, Dict, Tuple

if TYPE_CHECKING:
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
        OrthogonalConnectionResult,
        LoopHolonomyResult,
    )
    from .pmtp_hardware_dispatch import (
        HardwareTier,
        PlacementDecision,
        LazyTensorBinding,
        PmtpHardwareDispatcher,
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
    from .pmtp_tangent_stream import (
        TangentStreamError,
        DecodedTangentFrame,
        StiefelTangentStreamEncoder,
        StiefelTangentStreamDecoder,
    )
    from .pmtp_realtime_loop import (
        ActionRiskClass,
        SafetyCommitBlockedError,
        SafetyEvaluationResult,
        SpeculativeTicket,
        SpeculativeSafetyGate,
        LocalPhysicalBrakeMonitor,
        LocalDeltaScreenTileStream,
    )
    from .pmtp_residual_splice import (
        ResidualStreamSpliceHook,
        StiefelImpedanceProjector,
        AttentionSummaryPooling,
        stiefel_polar_retraction_order4,
        orthogonal_procrustes_alignment,
        neumaier_sum,
    )
    from .pmtp_kv_cache_bridge import PmtpSharedKVCacheBridge
    from .pmtp_kv_watermark_shield import (
        FragileKVWatermarkVerdict,
        PmtpFragileKVWatermarkShield,
    )
    from .pmtp_metrics import (
        PmtpMetricsCollector,
        measure_unembedding_orthogonal_energy,
    )
    from .pmtp_sota_operators import sketched_mttkrp_neumaier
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

    StiefelAdapter = PmtpStiefelAdapter
    ProcrustesAligner = PmtpOrthogonalProcrustes
    PmtpProcrustesAligner = PmtpOrthogonalProcrustes

_LAZY_EXPORTS: Dict[str, Tuple[str, str]] = {
    "PmtpCompactHeader": (".pmtp_types", "PmtpCompactHeader"),
    "AtelierSlabHeader": (".pmtp_types", "AtelierSlabHeader"),
    "HEADER_COMPACT_SIZE": (".pmtp_types", "HEADER_COMPACT_SIZE"),
    "PMTP_ABI_KIND_COMPACT": (".pmtp_types", "PMTP_ABI_KIND_COMPACT"),
    "PMTP_ABI_KIND_ATELIER": (".pmtp_types", "PMTP_ABI_KIND_ATELIER"),
    "inspect_header_64b": (".pmtp_types", "inspect_header_64b"),
    "transcode_atelier_slab_to_pmtp_bus": (".pmtp_types", "transcode_atelier_slab_to_pmtp_bus"),
    "PmtpShmBus": (".pmtp_shm_bus", "PmtpShmBus"),
    "PmtpStiefelAdapter": (".pmtp_stiefel", "PmtpStiefelAdapter"),
    "StiefelAdapter": (".pmtp_stiefel", "PmtpStiefelAdapter"),
    "PmtpOrthogonalProcrustes": (".pmtp_procrustes", "PmtpOrthogonalProcrustes"),
    "ProcrustesAligner": (".pmtp_procrustes", "PmtpOrthogonalProcrustes"),
    "PmtpProcrustesAligner": (".pmtp_procrustes", "PmtpOrthogonalProcrustes"),
    "PmtpAdmissibilityGate": (".pmtp_admissibility", "PmtpAdmissibilityGate"),
    "AdmissibilityVerdict": (".pmtp_admissibility", "AdmissibilityVerdict"),
    "WeightedConformalControlX": (".pmtp_conformal_control", "WeightedConformalControlX"),
    "ConformalControlVerdict": (".pmtp_conformal_control", "ConformalControlVerdict"),
    "TernaryStiefelBridge": (".pmtp_ternary_stiefel", "TernaryStiefelBridge"),
    "TernaryProjectionVerdict": (".pmtp_ternary_stiefel", "TernaryProjectionVerdict"),
    "pack_ternary_2bit": (".pmtp_ternary_stiefel", "pack_ternary_2bit"),
    "unpack_ternary_2bit": (".pmtp_ternary_stiefel", "unpack_ternary_2bit"),
    "quantize_to_ternary": (".pmtp_ternary_stiefel", "quantize_to_ternary"),
    "ternary_edge_matmul": (".pmtp_ternary_stiefel", "ternary_edge_matmul"),
    "PmtpAsymmetricPager": (".pmtp_asymmetric_paging", "PmtpAsymmetricPager"),
    "AsymmetricPageEntry": (".pmtp_asymmetric_paging", "AsymmetricPageEntry"),
    "PageKind": (".pmtp_asymmetric_paging", "PageKind"),
    "CellularSheafRouter": (".pmtp_sheaf_hodge", "CellularSheafRouter"),
    "HodgeDecompositionResult": (".pmtp_sheaf_hodge", "HodgeDecompositionResult"),
    "SheafDiffusionResult": (".pmtp_sheaf_hodge", "SheafDiffusionResult"),
    "SubmersionSplitResult": (".pmtp_sheaf_hodge", "SubmersionSplitResult"),
    "OrthogonalConnectionResult": (".pmtp_sheaf_hodge", "OrthogonalConnectionResult"),
    "LoopHolonomyResult": (".pmtp_sheaf_hodge", "LoopHolonomyResult"),
    "HardwareTier": (".pmtp_hardware_dispatch", "HardwareTier"),
    "PlacementDecision": (".pmtp_hardware_dispatch", "PlacementDecision"),
    "LazyTensorBinding": (".pmtp_hardware_dispatch", "LazyTensorBinding"),
    "PmtpHardwareDispatcher": (".pmtp_hardware_dispatch", "PmtpHardwareDispatcher"),
    "SafetensorsWeightSpaceOps": (".pmtp_weight_space", "SafetensorsWeightSpaceOps"),
    "TensorWeightMetrics": (".pmtp_weight_space", "TensorWeightMetrics"),
    "WeightSpaceReport": (".pmtp_weight_space", "WeightSpaceReport"),
    "PmtpHypothesisEncoder": (".pmtp_decoder", "PmtpHypothesisEncoder"),
    "PmtpHypothesisDecoder": (".pmtp_decoder", "PmtpHypothesisDecoder"),
    "PmtpCausalDAGReasoner": (".pmtp_decoder", "PmtpCausalDAGReasoner"),
    "PmtpChannel": (".pmtp_channel", "PmtpChannel"),
    "SAFE_WEIGHT_EXTENSIONS": (".pmtp_security", "SAFE_WEIGHT_EXTENSIONS"),
    "assert_safe_checkpoint_path": (".pmtp_security", "assert_safe_checkpoint_path"),
    "build_safe_hf_load_kwargs": (".pmtp_security", "build_safe_hf_load_kwargs"),
    "load_numpy_safe": (".pmtp_security", "load_numpy_safe"),
    "AladinTelepathyClient": (".pmtp_aladin", "AladinTelepathyClient"),
    "ResidualStreamSpliceHook": (".pmtp_residual_splice", "ResidualStreamSpliceHook"),
    "StiefelImpedanceProjector": (".pmtp_residual_splice", "StiefelImpedanceProjector"),
    "AttentionSummaryPooling": (".pmtp_residual_splice", "AttentionSummaryPooling"),
    "stiefel_polar_retraction_order4": (".pmtp_residual_splice", "stiefel_polar_retraction_order4"),
    "orthogonal_procrustes_alignment": (".pmtp_residual_splice", "orthogonal_procrustes_alignment"),
    "neumaier_sum": (".pmtp_residual_splice", "neumaier_sum"),
    "PmtpSharedKVCacheBridge": (".pmtp_kv_cache_bridge", "PmtpSharedKVCacheBridge"),
    "FragileKVWatermarkVerdict": (".pmtp_kv_watermark_shield", "FragileKVWatermarkVerdict"),
    "PmtpFragileKVWatermarkShield": (".pmtp_kv_watermark_shield", "PmtpFragileKVWatermarkShield"),
    "PmtpMetricsCollector": (".pmtp_metrics", "PmtpMetricsCollector"),
    "measure_unembedding_orthogonal_energy": (".pmtp_metrics", "measure_unembedding_orthogonal_energy"),
    "sketched_mttkrp_neumaier": (".pmtp_sota_operators", "sketched_mttkrp_neumaier"),
    "LatentGeometryReport": (".pmtp_latent_dynamics", "LatentGeometryReport"),
    "EquilibriumStopVerdict": (".pmtp_latent_dynamics", "EquilibriumStopVerdict"),
    "LinearEquilibriumProbe": (".pmtp_latent_dynamics", "LinearEquilibriumProbe"),
    "LayerInfluenceVerdict": (".pmtp_latent_dynamics", "LayerInfluenceVerdict"),
    "MvmSoulReport": (".pmtp_latent_dynamics", "MvmSoulReport"),
    "MvmSoulPruner": (".pmtp_latent_dynamics", "MvmSoulPruner"),
    "measure_radial_excess_and_collapse": (".pmtp_latent_dynamics", "measure_radial_excess_and_collapse"),
    "neumaier_norm": (".symplectic_minkowski", "neumaier_norm"),
    "neumaier_minkowski_inner_product": (".symplectic_minkowski", "neumaier_minkowski_inner_product"),
    "dual_shear_symplectic_rotation_2d": (".symplectic_minkowski", "dual_shear_symplectic_rotation_2d"),
    "high_dim_torus_symplectic_flow": (".symplectic_minkowski", "high_dim_torus_symplectic_flow"),
    "exact_log_symplectic_contraction": (".symplectic_minkowski", "exact_log_symplectic_contraction"),
    "minkowski_hyperbolic_retraction": (".symplectic_minkowski", "minkowski_hyperbolic_retraction"),
    "build_canonical_symplectic_matrix": (".symplectic_minkowski", "build_canonical_symplectic_matrix"),
    "compute_orthogonality_defect": (".symplectic_minkowski", "compute_orthogonality_defect"),
    "compute_symplectic_defect": (".symplectic_minkowski", "compute_symplectic_defect"),
    "unitary_symplectic_stiefel_evaluation": (".symplectic_minkowski", "unitary_symplectic_stiefel_evaluation"),
    "TangentStreamError": (".pmtp_tangent_stream", "TangentStreamError"),
    "DecodedTangentFrame": (".pmtp_tangent_stream", "DecodedTangentFrame"),
    "StiefelTangentStreamEncoder": (".pmtp_tangent_stream", "StiefelTangentStreamEncoder"),
    "StiefelTangentStreamDecoder": (".pmtp_tangent_stream", "StiefelTangentStreamDecoder"),
    "ActionRiskClass": (".pmtp_realtime_loop", "ActionRiskClass"),
    "SafetyCommitBlockedError": (".pmtp_realtime_loop", "SafetyCommitBlockedError"),
    "SafetyEvaluationResult": (".pmtp_realtime_loop", "SafetyEvaluationResult"),
    "SpeculativeTicket": (".pmtp_realtime_loop", "SpeculativeTicket"),
    "SpeculativeSafetyGate": (".pmtp_realtime_loop", "SpeculativeSafetyGate"),
    "LocalPhysicalBrakeMonitor": (".pmtp_realtime_loop", "LocalPhysicalBrakeMonitor"),
    "LocalDeltaScreenTileStream": (".pmtp_realtime_loop", "LocalDeltaScreenTileStream"),
}


def __getattr__(name: str):
    spec = _LAZY_EXPORTS.get(name)
    if spec is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod_name, attr_name = spec
    mod = import_module(mod_name, __name__)
    val = getattr(mod, attr_name)
    globals()[name] = val
    return val


def __dir__():
    return sorted(set(globals()) | set(__all__))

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
    "OrthogonalConnectionResult",
    "LoopHolonomyResult",
    "HardwareTier",
    "PlacementDecision",
    "LazyTensorBinding",
    "PmtpHardwareDispatcher",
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
    "TangentStreamError",
    "DecodedTangentFrame",
    "StiefelTangentStreamEncoder",
    "StiefelTangentStreamDecoder",
    "ActionRiskClass",
    "SafetyCommitBlockedError",
    "SafetyEvaluationResult",
    "SpeculativeTicket",
    "SpeculativeSafetyGate",
    "LocalPhysicalBrakeMonitor",
    "LocalDeltaScreenTileStream",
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
