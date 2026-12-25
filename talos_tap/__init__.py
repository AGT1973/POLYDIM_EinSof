"""TALOS-TAP: Canonical TALOS-IR contract and 3-family edge adapters."""
from .talos_ir import (
    TALOS_IR_SCHEMA,
    MAX_STIEFEL_DEFECT,
    TalosIR,
    SidebandEnvelope,
    stiefel_defect_frobenius,
    polar_retract_order4,
    build_talos_ir,
    validate_talos_ir,
    encode_ir_to_helena_png,
)
from .adapters import (
    ModelSpec,
    AdapterEnvelope,
    TalosAdapter,
    NativeKVAdapter,
    PrefixCacheAPIAdapter,
    McpCompactAdapter,
    KNOWN_MODEL_SPECS,
)

__all__ = [
    "TALOS_IR_SCHEMA",
    "MAX_STIEFEL_DEFECT",
    "TalosIR",
    "SidebandEnvelope",
    "stiefel_defect_frobenius",
    "polar_retract_order4",
    "build_talos_ir",
    "validate_talos_ir",
    "encode_ir_to_helena_png",
    "ModelSpec",
    "AdapterEnvelope",
    "TalosAdapter",
    "NativeKVAdapter",
    "PrefixCacheAPIAdapter",
    "McpCompactAdapter",
    "KNOWN_MODEL_SPECS",
]
