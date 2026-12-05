# ============================================================================
# PMTP ASYMMETRIC VIRTUAL MEMORY PAGING FOR HYBRID SSM / TRANSFORMER KV
# Proyecto: PMTP (Polydim Memory Tensor Protocol) — Deep Council Fase 2 (Area 3)
# Autor: Ariel García Traba — Independent Research / EinsofOS
# Base Teórica: Asymmetric Paging for Hybrid Mamba-SSM/Transformer
#               (arXiv:2605.22416 preprint, MOST), PmtpShmBus Dual-Slot ABI
# ============================================================================
"""
Paginador de Memoria Virtual Asimétrica sobre `PmtpShmBus` para arquitecturas
híbridas Mamba-SSM / Transformer:

1. Páginas `SSM_RECURRENT` (cuota fija `max_ssm_pages`, pineadas por defecto):
   - Huella O(1) por capa/secuencia.
   - Actualización in-place mediante conmutación atómica doble-buffer
     (`publish_snapshot_atomic`) sin reasignar slabs ni sufrir evicción por
     presión del caché KV.
2. Páginas `KV_APPEND` (cuota `max_kv_pages`, bloques de tamaño `kv_block_elements`):
   - Crecimiento por append de bloques KV autenticados por SipHash-2-4 MAC.
   - Evicción LRU asimétrica exclusiva sobre páginas KV no pineadas con
     zeroización determinista (`release_slab`) al saturar `max_kv_pages`.
   - Protección fail-closed si todas las páginas KV están pineadas.
"""

from dataclasses import dataclass
from enum import Enum
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
import numpy as np


class PageKind(str, Enum):
    SSM_RECURRENT = "SSM_RECURRENT"
    KV_APPEND = "KV_APPEND"


@dataclass
class AsymmetricPageEntry:
    page_id: str
    kind: PageKind
    seq_id: int
    layer_id: int
    block_idx: int
    slab_id: int
    slab_descriptor: str
    num_elements: int
    pinned: bool
    generation: int
    last_access_ns: int
    writes: int = 1


class PmtpAsymmetricPager:
    """
    Gestor de paginación asimétrica sobre `PmtpShmBus`:
    aísla estados recurrentes SSM (in-place O(1), pineados) de bloques KV
    crecientes (append + evicción LRU con zeroización determinista).
    """

    def __init__(
        self,
        bus: Any,
        max_ssm_pages: int = 8,
        max_kv_pages: int = 24,
        ssm_elements: int = 1024,
        kv_block_elements: int = 1024,
    ) -> None:
        if max_ssm_pages < 0 or max_kv_pages < 1:
            raise ValueError("max_ssm_pages >= 0 y max_kv_pages >= 1 son obligatorios")
        if ssm_elements <= 0 or kv_block_elements <= 0:
            raise ValueError("ssm_elements y kv_block_elements deben ser > 0")
        if bus.max_slabs > 0 and (max_ssm_pages + max_kv_pages) > bus.max_slabs:
            raise ValueError(
                f"Fail-closed: cuota total ({max_ssm_pages + max_kv_pages}) excede bus.max_slabs ({bus.max_slabs})"
            )
        if bus.max_dim > 0 and max(ssm_elements, kv_block_elements) > bus.max_dim:
            raise ValueError(
                f"Fail-closed: tamaño de página ({max(ssm_elements, kv_block_elements)}) excede bus.max_dim ({bus.max_dim})"
            )

        self.bus = bus
        self.max_ssm_pages = int(max_ssm_pages)
        self.max_kv_pages = int(max_kv_pages)
        self.ssm_elements = int(ssm_elements)
        self.kv_block_elements = int(kv_block_elements)

        self._lock = threading.Lock()
        self._ssm_pages: Dict[Tuple[int, int], AsymmetricPageEntry] = {}
        self._kv_pages: Dict[str, AsymmetricPageEntry] = {}
        self._kv_seq_blocks: Dict[Tuple[int, int], List[str]] = {}
        self._next_kv_seq_page_num: int = 1
        self._evictions_count: int = 0
        self._ssm_inplace_updates: int = 0
        self._kv_appends: int = 0

    @staticmethod
    def _validate_vector(vec: np.ndarray, expected_len: int, label: str) -> np.ndarray:
        arr = np.ascontiguousarray(np.asarray(vec, dtype=np.float64).ravel(), dtype=np.float64)
        if arr.size != expected_len:
            raise ValueError(f"Fail-closed {label}: tamaño {arr.size} != esperado {expected_len}")
        if not bool(np.all(np.isfinite(arr))):
            raise ValueError(f"Fail-closed {label}: contiene NaN o Inf")
        return arr

    # ------------------------------------------------------------------
    # Pool SSM Recurrente (O(1) in-place, pineado por defecto)
    # ------------------------------------------------------------------

    def upsert_ssm_state(
        self,
        layer_id: int,
        state_vec: np.ndarray,
        seq_id: int = 0,
        pinned: bool = True,
    ) -> AsymmetricPageEntry:
        """
        Crea o actualiza in-place (O(1) SHM) el estado recurrente SSM de (seq_id, layer_id).
        Nunca sufre evicción por presión del pool KV.
        """
        arr = self._validate_vector(state_vec, self.ssm_elements, "SSM_RECURRENT")
        key = (int(seq_id), int(layer_id))
        now_ns = time.time_ns()

        with self._lock:
            existing = self._ssm_pages.get(key)
            if existing is not None:
                sid = existing.slab_id
                ok = self.bus.publish_snapshot_atomic(sid, arr)
                if not ok:
                    raise RuntimeError(f"Fallo al conmutar snapshot atómico en slab SSM {sid}")
                with self.bus._local_lock:
                    if sid in self.bus.slabs:
                        self.bus.slabs[sid]["released"] = False
                        self.bus.slabs[sid]["published_at_ns"] = now_ns
                        self.bus.slabs[sid]["acquired_at"] = time.monotonic()
                hdr = self.bus.read_header(sid)
                existing.generation = int(hdr.generation)
                existing.slab_descriptor = f"SLAB_ID_{sid}_{hdr.generation}"
                existing.last_access_ns = now_ns
                existing.writes += 1
                self._ssm_inplace_updates += 1
                return AsymmetricPageEntry(**existing.__dict__)

            if len(self._ssm_pages) >= self.max_ssm_pages:
                raise MemoryError(
                    f"Fail-closed: pool SSM lleno ({len(self._ssm_pages)}/{self.max_ssm_pages}); "
                    "estados recurrentes pineados no admiten evicción silenciosa"
                )

            desc = self.bus.publish_tensor(arr)
            parts = desc.split("_")
            sid = int(parts[2])
            gen = int(parts[3])
            page_id = f"ssm_s{key[0]}_l{key[1]}"
            entry = AsymmetricPageEntry(
                page_id=page_id,
                kind=PageKind.SSM_RECURRENT,
                seq_id=key[0],
                layer_id=key[1],
                block_idx=0,
                slab_id=sid,
                slab_descriptor=desc,
                num_elements=self.ssm_elements,
                pinned=bool(pinned),
                generation=gen,
                last_access_ns=now_ns,
                writes=1,
            )
            self._ssm_pages[key] = entry
            return AsymmetricPageEntry(**entry.__dict__)

    def read_ssm_state(
        self,
        layer_id: int,
        seq_id: int = 0,
        verify_mac: bool = True,
        verify_stiefel: bool = False,
    ) -> np.ndarray:
        """Lee y autentica vía MAC/anti-ABA el estado recurrente SSM."""
        key = (int(seq_id), int(layer_id))
        with self._lock:
            entry = self._ssm_pages.get(key)
            if entry is None:
                raise KeyError(f"Página SSM no encontrada para seq={seq_id}, layer={layer_id}")
            desc = entry.slab_descriptor
            sid = entry.slab_id
            entry.last_access_ns = time.time_ns()
            with self.bus._local_lock:
                if sid in self.bus.slabs:
                    self.bus.slabs[sid]["acquired_at"] = time.monotonic()

        return self.bus.read_tensor(desc, verify_stiefel=verify_stiefel, verify_mac=verify_mac)

    # ------------------------------------------------------------------
    # Pool KV Append (Paginado por bloques con evicción LRU asimétrica)
    # ------------------------------------------------------------------

    def _evict_one_kv_lru_locked(self) -> str:
        """Evicta y zeroiza la página KV no pineada más antigua (LRU). Jamás toca SSM."""
        candidates = [p for p in self._kv_pages.values() if not p.pinned]
        if not candidates:
            raise MemoryError("KV_PAGE_POOL_EXHAUSTED_ALL_PINNED")
        victim = min(candidates, key=lambda p: (p.last_access_ns, p.page_id))
        self.bus.release_slab(victim.slab_descriptor)
        self._kv_pages.pop(victim.page_id, None)
        seq_key = (victim.seq_id, victim.layer_id)
        if seq_key in self._kv_seq_blocks:
            self._kv_seq_blocks[seq_key] = [
                pid for pid in self._kv_seq_blocks[seq_key] if pid != victim.page_id
            ]
            if not self._kv_seq_blocks[seq_key]:
                self._kv_seq_blocks.pop(seq_key, None)
        self._evictions_count += 1
        return victim.page_id

    def append_kv_block(
        self,
        seq_id: int,
        layer_id: int,
        kv_block: np.ndarray,
        pin: bool = False,
    ) -> AsymmetricPageEntry:
        """
        Añade una página al pool KV-cache; si la cuota `max_kv_pages` está llena,
        evicta LRU solo páginas KV no pineadas y zeroiza su slab SHM.
        """
        arr = self._validate_vector(kv_block, self.kv_block_elements, "KV_APPEND")
        now_ns = time.time_ns()
        seq_key = (int(seq_id), int(layer_id))

        with self._lock:
            if len(self._kv_pages) >= self.max_kv_pages:
                self._evict_one_kv_lru_locked()

            desc = self.bus.publish_tensor(arr)
            parts = desc.split("_")
            sid = int(parts[2])
            gen = int(parts[3])
            block_idx = len(self._kv_seq_blocks.get(seq_key, []))
            page_id = f"kv_s{seq_key[0]}_l{seq_key[1]}_p{self._next_kv_seq_page_num}"
            self._next_kv_seq_page_num += 1

            entry = AsymmetricPageEntry(
                page_id=page_id,
                kind=PageKind.KV_APPEND,
                seq_id=seq_key[0],
                layer_id=seq_key[1],
                block_idx=block_idx,
                slab_id=sid,
                slab_descriptor=desc,
                num_elements=self.kv_block_elements,
                pinned=bool(pin),
                generation=gen,
                last_access_ns=now_ns,
                writes=1,
            )
            self._kv_pages[page_id] = entry
            self._kv_seq_blocks.setdefault(seq_key, []).append(page_id)
            self._kv_appends += 1
            return AsymmetricPageEntry(**entry.__dict__)

    def read_kv_block(
        self,
        page_id: str,
        verify_mac: bool = True,
        verify_stiefel: bool = False,
    ) -> np.ndarray:
        """Lee un bloque KV validando MAC SipHash-2-4 y refrescando LRU."""
        with self._lock:
            entry = self._kv_pages.get(page_id)
            if entry is None:
                raise KeyError(f"Página KV no encontrada o evictada: {page_id}")
            entry.last_access_ns = time.time_ns()
            desc = entry.slab_descriptor
        return self.bus.read_tensor(desc, verify_stiefel=verify_stiefel, verify_mac=verify_mac)

    def pin_kv_page(self, page_id: str, pinned: bool = True) -> None:
        with self._lock:
            entry = self._kv_pages.get(page_id)
            if entry is None:
                raise KeyError(f"Página KV no encontrada: {page_id}")
            entry.pinned = bool(pinned)

    def free_sequence(self, seq_id: int, free_ssm: bool = False) -> Dict[str, int]:
        """Libera y zeroiza las páginas KV de `seq_id` (y SSM solo si `free_ssm=True`)."""
        freed_kv = 0
        freed_ssm = 0
        target_seq = int(seq_id)
        with self._lock:
            kv_ids = [pid for pid, p in self._kv_pages.items() if p.seq_id == target_seq]
            for pid in kv_ids:
                entry = self._kv_pages.pop(pid)
                self.bus.release_slab(entry.slab_descriptor)
                freed_kv += 1
            for sk in [k for k in self._kv_seq_blocks if k[0] == target_seq]:
                self._kv_seq_blocks.pop(sk, None)

            if free_ssm:
                ssm_keys = [k for k in self._ssm_pages if k[0] == target_seq]
                for sk in ssm_keys:
                    entry = self._ssm_pages.pop(sk)
                    self.bus.release_slab(entry.slab_descriptor)
                    freed_ssm += 1
        return {"freed_kv": freed_kv, "freed_ssm": freed_ssm}

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "ssm_active_pages": len(self._ssm_pages),
                "max_ssm_pages": self.max_ssm_pages,
                "kv_active_pages": len(self._kv_pages),
                "max_kv_pages": self.max_kv_pages,
                "kv_pinned_pages": sum(1 for p in self._kv_pages.values() if p.pinned),
                "ssm_inplace_updates": self._ssm_inplace_updates,
                "kv_appends": self._kv_appends,
                "kv_evictions": self._evictions_count,
                "ssm_slabs": {k: v.slab_id for k, v in self._ssm_pages.items()},
            }
