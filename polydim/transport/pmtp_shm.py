"""
POLYDIM TRANSPORT: PMTP Shared Memory Slab Allocator (Hardened Local IPC)
Implements local IPC on Windows (Named Shared Memory) and Linux (/dev/shm) with:
  - strict tag_name validation (no path traversal)
  - POSIX O_NOFOLLOW, owner check, and 0600 permissions
  - keyed BLAKE2s-128 MAC over header metadata + payload (no unkeyed checksums)
  - copy-before-verify snapshot (closes post-mmap TOCTOU) and monotonic generation check
  - uint32 generation overflow guard
"""

import hashlib
import hmac
import mmap
import os
import re
import struct
from typing import Optional

import numpy as np


class PmtpShmBus:
    MAGIC = 0x504D5450  # 'PMTP' uint32 LE
    HEADER_SIZE = 64    # 64 bytes header
    _HEADER_FMT = "<IIIII16s28x"  # magic, slab_id, dim, payload_len, generation, mac16, pad28

    def __init__(
        self,
        tag_name: str = "polydim_pmtp_bus",
        size_bytes: int = 16 * 1024 * 1024,
        auth_key: Optional[bytes] = None,
    ):
        if not re.fullmatch(r"[A-Za-z0-9_.\-]{1,64}", str(tag_name)) or ".." in str(tag_name):
            raise ValueError(f"Invalid SHM tag_name (traversal blocked): {tag_name!r}")
        if size_bytes <= self.HEADER_SIZE or size_bytes > 512 * 1024 * 1024:
            raise ValueError(f"Invalid SHM size_bytes: {size_bytes}")
        self.tag_name = str(tag_name)
        self.size_bytes = int(size_bytes)
        self.is_windows = os.name == "nt"
        self.fd = None
        if auth_key is not None:
            raw_key = bytes(auth_key)
        else:
            env_key = os.environ.get("PMTP_SHM_KEY")
            raw_key = env_key.encode("utf-8") if env_key else os.urandom(32)
        if len(raw_key) == 0:
            raise ValueError("PMTP auth_key must be non-empty")
        self._auth_key: bytes = hashlib.blake2s(b"PMTP-LEGACY-SHM-KEY:" + raw_key, digest_size=32).digest()
        self._seen_generations: dict[int, int] = {}

        if self.is_windows:
            self.shm = mmap.mmap(-1, self.size_bytes, tagname=self.tag_name, access=mmap.ACCESS_WRITE)
        else:
            self.file_path = os.path.join("/dev/shm", self.tag_name)
            flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
            self.fd = os.open(self.file_path, flags, 0o600)
            st = os.fstat(self.fd)
            if hasattr(os, "getuid") and st.st_uid != os.getuid():
                os.close(self.fd)
                self.fd = None
                raise PermissionError(f"SHM owner mismatch on {self.file_path}")
            os.fchmod(self.fd, 0o600)
            if st.st_size < self.size_bytes:
                os.ftruncate(self.fd, self.size_bytes)
            self.shm = mmap.mmap(self.fd, self.size_bytes, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE)

    def _compute_mac(self, slab_id: int, dim: int, payload_len: int, generation: int, payload: bytes) -> bytes:
        hdr_prefix = struct.pack("<IIIII", self.MAGIC, slab_id, dim, payload_len, generation)
        h = hashlib.blake2s(key=self._auth_key, digest_size=16)
        h.update(hdr_prefix)
        h.update(payload)
        return h.digest()

    def write_tensor(self, tensor: np.ndarray, slab_id: int = 1) -> dict:
        """Writes contiguous FP64 tensor with keyed BLAKE2s-128 MAC and monotonic generation."""
        tensor = np.ascontiguousarray(tensor, dtype=np.float64)
        dim = int(tensor.size)
        payload_len = int(tensor.nbytes)
        if dim == 0 or not bool(np.all(np.isfinite(tensor))):
            raise ValueError("Tensor must be non-empty and finite")
        if payload_len + self.HEADER_SIZE > self.size_bytes:
            raise ValueError(f"Tensor size ({payload_len} B) exceeds shared memory capacity ({self.size_bytes} B)")
        prev_gen = self._seen_generations.get(int(slab_id), 0)
        if prev_gen >= 0xFFFFFFFF:
            raise OverflowError(f"PMTP uint32 generation exhausted on slab {slab_id}")
        generation = prev_gen + 1

        raw_payload = tensor.tobytes()
        mac16 = self._compute_mac(int(slab_id), dim, payload_len, generation, raw_payload)
        header = struct.pack(self._HEADER_FMT, self.MAGIC, int(slab_id), dim, payload_len, generation, mac16)

        # Write payload then header
        self.shm.seek(self.HEADER_SIZE)
        self.shm.write(raw_payload)
        self.shm.seek(0)
        self.shm.write(header)
        self.shm.flush()
        self._seen_generations[int(slab_id)] = generation

        return {
            "slab_id": int(slab_id),
            "dim": dim,
            "generation": generation,
            "bytes_written": payload_len,
            "checksum": mac16.hex(),
            "mac": mac16.hex(),
        }

    def read_tensor(self, expected_slab_id: int = 1) -> tuple[np.ndarray, dict]:
        """Copy-then-verify read returning an isolated FP64 array after keyed BLAKE2s-128 MAC check."""
        self.shm.seek(0)
        header_pre = self.shm.read(self.HEADER_SIZE)
        magic, slab_id, dim, payload_len, generation, mac16 = struct.unpack(self._HEADER_FMT, header_pre)

        if magic != self.MAGIC:
            raise ValueError(f"Invalid PMTP magic number: {hex(magic)}")
        if slab_id != int(expected_slab_id):
            raise ValueError(f"Slab ID mismatch: found {slab_id}, expected {expected_slab_id}")
        if dim == 0 or payload_len != dim * 8 or (self.HEADER_SIZE + payload_len) > self.size_bytes:
            raise ValueError(
                f"Invalid SHM geometry: dim={dim}, payload_len={payload_len}, capacity={self.size_bytes - self.HEADER_SIZE}"
            )

        self.shm.seek(self.HEADER_SIZE)
        raw_payload = self.shm.read(payload_len)
        self.shm.seek(0)
        header_post = self.shm.read(self.HEADER_SIZE)
        if header_post != header_pre:
            raise RuntimeError("Concurrent/TOCTOU header mutation detected during SHM read")

        computed_mac = self._compute_mac(slab_id, dim, payload_len, generation, raw_payload)
        if not hmac.compare_digest(computed_mac, mac16):
            raise PermissionError("PMTP keyed BLAKE2s-128 MAC verification failed")

        prev_gen = self._seen_generations.get(slab_id, 0)
        if generation < prev_gen:
            raise PermissionError(f"PMTP generation rollback detected on slab {slab_id}: {generation} < {prev_gen}")
        if generation > prev_gen:
            self._seen_generations[slab_id] = generation

        arr = np.frombuffer(raw_payload, dtype=np.float64, count=dim).copy()
        metadata = {
            "slab_id": slab_id,
            "dim": dim,
            "generation": generation,
            "checksum": mac16.hex(),
            "mac": mac16.hex(),
        }
        return arr, metadata

    def close(self):
        if getattr(self, "shm", None) is not None:
            try:
                self.shm.close()
            except BufferError:
                pass
            self.shm = None
        if getattr(self, "fd", None) is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None


LegacyPmtpShmBus = PmtpShmBus
