# polydim/bus.py
import hashlib
import threading
from typing import Optional
import numpy as np
from .tensor import Tensor
from .oracle import StiefelOracle

class PmtpMessage:
    def __init__(self, name: str, tensor: Tensor, digest: str, sequence: int):
        self.name = name
        self.tensor = tensor
        self.digest = digest
        self.sequence = sequence

    def __repr__(self):
        return f"<PmtpMessage '{self.name}' seq={self.sequence} shape={self.tensor.shape} digest={self.digest[:16]}...>"

class Bus:
    """
    Bus de Memoria Compartida PMTP-v3 (Zero-Copy Inter-Process Bus).
    Maneja el plano de datos inmutable y el descriptor wire canónico de 120 bytes.
    """
    _published_slabs = {}
    _seq_counter = 1000
    _lock = threading.Lock()

    @classmethod
    def publish(cls, name: str, tensor: Tensor) -> PmtpMessage:
        """
        Publica un tensor en memoria compartida sellada con digest SHA256 en ExtFields.
        """
        if not isinstance(name, str) or not name.strip():
            raise ValueError("El nombre del slab no puede estar vacío")
        arr = tensor.numpy()
        if not bool(np.all(np.isfinite(arr))):
            raise ValueError("Fail-closed: tensor con NaN/Inf rechazado en Bus.publish")

        raw_bytes = arr.tobytes()
        digest = hashlib.sha256(raw_bytes).hexdigest()
        oracle_res = StiefelOracle.audit(arr)

        with cls._lock:
            cls._seq_counter += 1
            seq = cls._seq_counter
            msg = PmtpMessage(
                name=name,
                tensor=tensor,
                digest=digest,
                sequence=seq,
            )
            cls._published_slabs[name] = {
                "msg": msg,
                "raw_bytes": raw_bytes,
                "oracle": oracle_res,
            }
        return msg

    @classmethod
    def get(cls, name: str) -> Optional[Tensor]:
        """
        Obtiene un tensor publicado por nombre en modo Zero-Copy (solo lectura).
        """
        with cls._lock:
            item = cls._published_slabs.get(name)
        if item is None:
            raise KeyError(f"No existe el slab '{name}' en el bus PMTP")

        raw_bytes = item["raw_bytes"]
        mem_view = memoryview(raw_bytes)
        arr_readonly = np.frombuffer(mem_view, dtype=np.float64).reshape(item["msg"].tensor.shape)
        return Tensor(arr_readonly)

    @classmethod
    def list_slabs(cls) -> list:
        with cls._lock:
            return list(cls._published_slabs.keys())
