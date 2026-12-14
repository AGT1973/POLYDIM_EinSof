# polydim/bus.py
import hashlib
import secrets
import threading
from typing import Any, Dict, List, Optional, Protocol, Tuple, runtime_checkable

import numpy as np

from .tensor import Tensor
from .oracle import StiefelOracle


@runtime_checkable
class TensorTransport(Protocol):
    """Interfaz común de transporte tensorial entre InProcessTransport y PmtpShmBus."""

    def publish(self, name: str, tensor: Tensor) -> "PmtpMessage": ...

    def get(self, name: str) -> Tensor: ...

    def list_slabs(self) -> List[str]: ...

    def close(self) -> None: ...


class PmtpMessage:
    def __init__(self, name: str, tensor: Tensor, digest: str, sequence: int):
        self.name = name
        self.tensor = tensor
        self.digest = digest
        self.sequence = sequence

    def __repr__(self):
        return f"<PmtpMessage '{self.name}' seq={self.sequence} shape={self.tensor.shape} digest={self.digest[:16]}...>"


class InProcessTransport:
    """Transporte local en memoria del proceso Python (NO inter-proceso)."""

    def __init__(self) -> None:
        self._published_slabs: Dict[str, Dict[str, Any]] = {}
        self._seq_counter = 1000
        self._lock = threading.Lock()

    def publish(self, name: str, tensor: Tensor) -> PmtpMessage:
        if not isinstance(name, str) or not name.strip():
            raise ValueError("El nombre del slab no puede estar vacío")
        arr = tensor.numpy()
        if not bool(np.all(np.isfinite(arr))):
            raise ValueError("Fail-closed: tensor con NaN/Inf rechazado en Bus.publish")

        raw_bytes = arr.tobytes()
        digest = hashlib.sha256(raw_bytes).hexdigest()
        oracle_res = StiefelOracle.audit(arr)

        with self._lock:
            self._seq_counter += 1
            seq = self._seq_counter
            msg = PmtpMessage(
                name=name,
                tensor=tensor,
                digest=digest,
                sequence=seq,
            )
            self._published_slabs[name] = {
                "msg": msg,
                "raw_bytes": raw_bytes,
                "oracle": oracle_res,
            }
        return msg

    def get(self, name: str) -> Tensor:
        with self._lock:
            item = self._published_slabs.get(name)
        if item is None:
            raise KeyError(f"No existe el slab '{name}' en el bus PMTP")

        raw_bytes = item["raw_bytes"]
        mem_view = memoryview(raw_bytes)
        arr_readonly = np.frombuffer(mem_view, dtype=np.float64).reshape(item["msg"].tensor.shape)
        return Tensor(arr_readonly)

    def list_slabs(self) -> List[str]:
        with self._lock:
            return list(self._published_slabs.keys())

    def close(self) -> None:
        with self._lock:
            self._published_slabs.clear()


class PmtpShmTransport:
    """Adaptador `TensorTransport` real sobre `pmtp.pmtp_shm_bus.PmtpShmBus` (SHM OS + SipHash-2-4 MAC)."""

    def __init__(
        self,
        shm_bus: Optional[Any] = None,
        prefix: Optional[str] = None,
        max_slabs: int = 32,
        max_dim: int = 1048576,
    ) -> None:
        from pmtp.pmtp_shm_bus import PmtpShmBus

        if shm_bus is not None:
            self._bus = shm_bus
            self._owns_bus = False
        else:
            pfx = prefix or f"pdim_{secrets.token_hex(4)}"
            self._bus = PmtpShmBus(prefix=pfx, max_slabs=max_slabs, max_dim=max_dim)
            self._owns_bus = True
        self._lock = threading.Lock()
        self._name_to_meta: Dict[str, Tuple[int, Tuple[int, ...]]] = {}
        self._next_sid = 1

    @property
    def shm_bus(self) -> Any:
        return self._bus

    def publish(self, name: str, tensor: Tensor) -> PmtpMessage:
        if not isinstance(name, str) or not name.strip():
            raise ValueError("El nombre del slab no puede estar vacío")
        arr = np.ascontiguousarray(tensor.numpy(), dtype=np.float64)
        if not bool(np.all(np.isfinite(arr))):
            raise ValueError("Fail-closed: tensor con NaN/Inf rechazado en PmtpShmTransport.publish")

        digest = hashlib.sha256(arr.tobytes()).hexdigest()
        StiefelOracle.audit(arr)

        with self._lock:
            existing = self._name_to_meta.get(name)
            if existing is None:
                sid = self._next_sid
                self._next_sid += 1
                self._bus.allocate_tensor_slab(sid, int(arr.size), np.float64)
            else:
                sid, prev_shape = existing
                if prev_shape != arr.shape:
                    raise ValueError(f"Shape mismatch para slab '{name}': {arr.shape} != {prev_shape}")
            if not self._bus.publish_snapshot_atomic(sid, arr.reshape(-1)):
                raise RuntimeError(f"Error al publicar atómicamente '{name}' en PmtpShmBus")
            hdr = self._bus.read_header(sid)
            self._name_to_meta[name] = (sid, tuple(arr.shape))
            return PmtpMessage(name=name, tensor=tensor, digest=digest, sequence=int(hdr.generation))

    def get(self, name: str) -> Tensor:
        with self._lock:
            meta = self._name_to_meta.get(name)
        if meta is None:
            raise KeyError(f"No existe el slab '{name}' en el bus PMTP SHM")
        sid, shape = meta
        snap, _gen = self._bus.read_snapshot_private_verified(sid)
        return Tensor(snap.reshape(shape))

    def list_slabs(self) -> List[str]:
        with self._lock:
            return list(self._name_to_meta.keys())

    def close(self) -> None:
        with self._lock:
            self._name_to_meta.clear()
        if self._owns_bus:
            self._bus.release_all()


class Bus:
    """
    Fachada unificada `TensorTransport`.
    Por defecto usa `InProcessTransport` (memoria local del proceso, no inter-proceso);
    puede conmutarse a `PmtpShmTransport` (`Bus.use_shm_backend(...)`) para IPC OS real
    sobre `PmtpShmBus` (`memfd_create` / `SharedMemory` + SipHash-2-4 MAC).
    """

    _transport: TensorTransport = InProcessTransport()
    _transport_kind: str = "in_process"
    _lock = threading.Lock()

    @classmethod
    def use_shm_backend(
        cls,
        shm_bus: Optional[Any] = None,
        prefix: Optional[str] = None,
        max_slabs: int = 32,
        max_dim: int = 1048576,
    ) -> PmtpShmTransport:
        with cls._lock:
            if cls._transport_kind == "pmtp_shm":
                cls._transport.close()
            backend = PmtpShmTransport(
                shm_bus=shm_bus,
                prefix=prefix,
                max_slabs=max_slabs,
                max_dim=max_dim,
            )
            cls._transport = backend
            cls._transport_kind = "pmtp_shm"
            return backend

    @classmethod
    def use_inprocess_backend(cls) -> InProcessTransport:
        with cls._lock:
            if cls._transport_kind == "pmtp_shm":
                cls._transport.close()
            backend = InProcessTransport()
            cls._transport = backend
            cls._transport_kind = "in_process"
            return backend

    @classmethod
    def get_transport(cls) -> TensorTransport:
        return cls._transport

    @classmethod
    def transport_kind(cls) -> str:
        return cls._transport_kind

    @classmethod
    def publish(cls, name: str, tensor: Tensor) -> PmtpMessage:
        return cls._transport.publish(name, tensor)

    @classmethod
    def get(cls, name: str) -> Optional[Tensor]:
        return cls._transport.get(name)

    @classmethod
    def list_slabs(cls) -> list:
        return cls._transport.list_slabs()
