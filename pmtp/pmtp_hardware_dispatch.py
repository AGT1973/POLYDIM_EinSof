# -*- coding: utf-8 -*-
"""
PMTP Lazy Hardware Binding & Locality-Aware Tier Dispatcher (SOTA 126344)
=========================================================================
Defers physical tier binding (Class 0 SRAM .. Class 4 SHM/mmap) until execution
locality and runtime memory budgets are known, preventing eager device copies
while enforcing finite FP64 & capacity invariants.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
import math
from typing import Any, Dict, List, Optional, Tuple
import numpy as np


class HardwareTier(IntEnum):
    CLASS0_SRAM = 0
    CLASS1_HBM = 1
    CLASS2_VRAM = 2
    CLASS3_HOST_RAM = 3
    CLASS4_SHM_MMAP = 4


@dataclass(frozen=True)
class PlacementDecision:
    tensor_id: str
    tier: HardwareTier
    nbytes: int
    locality_node: str
    zero_copy_eligible: bool
    reason: str


@dataclass
class LazyTensorBinding:
    """Deferred tensor placement descriptor; binds only on resolve()."""

    tensor_id: str
    shape: Tuple[int, ...]
    dtype: np.dtype
    preferred_locality: str = "local"
    cross_process: bool = False
    requires_fast_l1: bool = False
    _payload: Optional[np.ndarray] = field(default=None, repr=False)
    _decision: Optional[PlacementDecision] = field(default=None, repr=False)

    @property
    def is_bound(self) -> bool:
        return self._decision is not None

    @property
    def nbytes(self) -> int:
        elems = 1
        for dim in self.shape:
            elems *= int(dim)
        return elems * int(np.dtype(self.dtype).itemsize)

    def resolve(self, dispatcher: "PmtpHardwareDispatcher", **runtime_hints: Any) -> PlacementDecision:
        if self._decision is None:
            self._decision = dispatcher.resolve_binding(self, **runtime_hints)
        return self._decision


class PmtpHardwareDispatcher:
    """
    Resolves deferred tensor placements across hardware memory classes (0..4)
    based on runtime locality, cross-process sharing, and budget headroom.
    """

    def __init__(
        self,
        sram_budget_bytes: int = 256 * 1024,
        hbm_budget_bytes: int = 0,
        vram_budget_bytes: int = 4 * 1024 * 1024 * 1024,
        host_ram_budget_bytes: int = 16 * 1024 * 1024 * 1024,
    ) -> None:
        self.sram_budget_bytes = int(sram_budget_bytes)
        self.hbm_budget_bytes = int(hbm_budget_bytes)
        self.vram_budget_bytes = int(vram_budget_bytes)
        self.host_ram_budget_bytes = int(host_ram_budget_bytes)
        self._eager_copies_avoided = 0
        self._resolved_count = 0

    def bind_lazy(
        self,
        tensor_or_shape: np.ndarray | Tuple[int, ...],
        tensor_id: str,
        dtype: Any = np.float64,
        preferred_locality: str = "local",
        cross_process: bool = False,
        requires_fast_l1: bool = False,
    ) -> LazyTensorBinding:
        if isinstance(tensor_or_shape, np.ndarray):
            arr = np.asarray(tensor_or_shape)
            if not bool(np.all(np.isfinite(arr))):
                raise ValueError(f"Non-finite tensor rejected in bind_lazy({tensor_id})")
            shape = tuple(int(s) for s in arr.shape)
            dt = arr.dtype
            payload: Optional[np.ndarray] = arr
        else:
            shape = tuple(int(s) for s in tensor_or_shape)
            if not shape or any(s <= 0 for s in shape):
                raise ValueError(f"Invalid tensor shape {shape}")
            dt = np.dtype(dtype)
            payload = None

        self._eager_copies_avoided += 1
        return LazyTensorBinding(
            tensor_id=tensor_id,
            shape=shape,
            dtype=dt,
            preferred_locality=preferred_locality,
            cross_process=cross_process,
            requires_fast_l1=requires_fast_l1,
            _payload=payload,
        )

    def resolve_binding(
        self,
        binding: LazyTensorBinding,
        *,
        runtime_locality: str = "local",
        available_vram_bytes: Optional[int] = None,
        available_hbm_bytes: Optional[int] = None,
        available_ram_bytes: Optional[int] = None,
        prefer_shm_ipc: Optional[bool] = None,
    ) -> PlacementDecision:
        nbytes = binding.nbytes
        if nbytes <= 0 or not math.isfinite(float(nbytes)):
            raise ValueError(f"Invalid footprint nbytes={nbytes}")

        vram_avail = self.vram_budget_bytes if available_vram_bytes is None else int(available_vram_bytes)
        hbm_avail = self.hbm_budget_bytes if available_hbm_bytes is None else int(available_hbm_bytes)
        ram_avail = self.host_ram_budget_bytes if available_ram_bytes is None else int(available_ram_bytes)
        ipc = binding.cross_process if prefer_shm_ipc is None else bool(prefer_shm_ipc)

        if ipc or binding.preferred_locality != runtime_locality:
            tier = HardwareTier.CLASS4_SHM_MMAP
            zero_copy = True
            reason = "cross_process_or_locality_mismatch_shm_zero_copy"
        elif binding.requires_fast_l1 and nbytes <= self.sram_budget_bytes:
            tier = HardwareTier.CLASS0_SRAM
            zero_copy = True
            reason = "fits_sram_l1_l2_hot_path"
        elif hbm_avail >= nbytes and runtime_locality in ("tpu", "hbm", "accel"):
            tier = HardwareTier.CLASS1_HBM
            zero_copy = False
            reason = "runtime_locality_hbm_budget_fit"
        elif vram_avail >= nbytes and runtime_locality in ("cuda", "gpu", "aladin_gpu"):
            tier = HardwareTier.CLASS2_VRAM
            zero_copy = False
            reason = "runtime_locality_vram_budget_fit"
        elif ram_avail >= nbytes:
            tier = HardwareTier.CLASS3_HOST_RAM
            zero_copy = True
            reason = "host_ram_in_place"
        else:
            tier = HardwareTier.CLASS4_SHM_MMAP
            zero_copy = True
            reason = "memory_pressure_mmap_fallback"

        self._resolved_count += 1
        return PlacementDecision(
            tensor_id=binding.tensor_id,
            tier=tier,
            nbytes=nbytes,
            locality_node=runtime_locality,
            zero_copy_eligible=zero_copy,
            reason=reason,
        )

    def materialize_batch(
        self,
        bindings: List[LazyTensorBinding],
        **runtime_hints: Any,
    ) -> List[PlacementDecision]:
        return [b.resolve(self, **runtime_hints) for b in bindings]

    @property
    def stats(self) -> Dict[str, int]:
        return {
            "eager_copies_avoided": self._eager_copies_avoided,
            "resolved_count": self._resolved_count,
        }
