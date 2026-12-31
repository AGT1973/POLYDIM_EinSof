# ============================================================================
# PMTP TYPE DEFINITIONS & BINARY ABI (PYTHON 3.12+ CONTRACT)
# Proyecto: PMTP (Polydim Memory Tensor Protocol)
# Autor: Ariel García Traba — Independent Research / EinsofOS
# Base Teórica: Teoremas T-MP12, T-MP15, T-MP17, T-MP20, Enmienda E24-1, C11-1
# ============================================================================

import hashlib
import struct
from enum import IntEnum
from typing import NamedTuple, Dict, Any, Optional

PMTP_MAGIC_NUMBER = 0x504D5450  # ASCII "PMTP"
PMTP_VERSION_V1 = 0x0001
PMTP_ABI_MIN_VERSION = 1
PMTP_ABI_MAX_VERSION = 1
PMTP_MAX_ELEMENTS = 1 << 28
HEADER_COMPACT_SIZE = 64
WIRE_DESCRIPTOR_120B_SIZE = 120

PMTP_FLAG_MEMFD_BACKED = 1 << 2
PMTP_FLAG_SEALED = 1 << 3
PMTP_FLAG_QDWH_SOLVER = 1 << 4

_DTYPE_ITEMSIZE = {
    0: 4,  # FP32
    1: 8,  # FP64
    2: 2,  # BF16
    3: 2,  # FP16
    4: 4,  # INT32
    5: 8,  # INT64
}

class PmtpDType(IntEnum):
    FP32 = 0
    FP64 = 1
    BF16 = 2
    FP16 = 3
    INT32 = 4
    INT64 = 5

class PmtpState(IntEnum):
    IDLE = 0
    WRITING = 1
    COMMITTED = 2
    READING = 3

PMTP_PREEMPT_ABORT_BIT = 1 << 61
PMTP_STEER_DELTA_BIT = 1 << 62
PMTP_DESTROYING_BIT = 1 << 63
PMTP_CONTROL_BITS_MASK = PMTP_DESTROYING_BIT | PMTP_PREEMPT_ABORT_BIT | PMTP_STEER_DELTA_BIT
PMTP_SLOT1_READERS_MASK = 0x1FFFFFFF
PMTP_READERS_MASK = ~PMTP_CONTROL_BITS_MASK

# Formato cabecera compacta 64B del Bus SHM Python (PmtpShmBus double-buffered):
# NOTE ABI BOUNDARY (Deep Council 2026-12-21, 1-HYBRID):
# PmtpShmBus Python usa PmtpCompactHeader (64B) para doble-buffer + leases;
# los kernels nativos C++20/Rust (`tools/atelier_kernel/atelier_abi.hpp` / `.rs`) usan
# ATELIER_HEADER_64B_FORMAT (`AtelierSlabHeader`, 64B). Aunque ambos miden 64 bytes y usan
# SipHash-2-4 sobre [0..48)+payload con palabra mutable [48..56), sus campos [4..48) difieren.
# Contrato v1: `heartbeat_ns` [40..48) es INMUTABLE post-publish (epoch). NO mutarlo in-place.
# Cutover v2 planificado (atomico, fail-closed por magic/version): cabecera 128B donde
# [0..64) es inmutable + MAC64 (incl. `sequence` + `heartbeat_ns` + nonce CSPRNG/boot-ID)
# y [64..128) es una linea de cache separada para atomicos seqlock/readers sin false sharing.
# magic(4B I), version(2B H), dtype_id(2B H), active_slot(4B I), slab_id(4B I),
# num_elements(8B Q), timestamp_ns(8B Q), scale(8B d), generation(4B I),
# retired_slot0(1B ?), retired_slot1(1B ?), reserved_flags(2B H),
# state_and_readers(8B Q: Bit 63=DESTROYING_BIT, Bits 0-62=readers), reserved(8B 8s)
# Total = 4 + 2 + 2 + 4 + 4 + 8 + 8 + 8 + 4 + 1 + 1 + 2 + 8 + 8 = 64 bytes.
HEADER_COMPACT_FORMAT = "<IHHIIQQdI??HQ8s"
HEADER_COMPACT_STRUCT = struct.Struct(HEADER_COMPACT_FORMAT)
assert HEADER_COMPACT_STRUCT.size == HEADER_COMPACT_SIZE, f"Taille invalide: {HEADER_COMPACT_STRUCT.size}"

# ABI Nativa C++20 / Rust (AtelierSlabHeader 64B en tools/atelier_kernel/atelier_abi.hpp):
# magic(4B I), version(4B I), D(4B I), k(4B I), isometry_error(8B d), latency_us(8B d),
# timestamp_ns(8B Q), heartbeat_ns(8B Q), sequence(8B Q), mac64(8B Q) -> Total = 64B exactos.
ATELIER_HEADER_64B_FORMAT = "<IIIIddQQQQ"
ATELIER_HEADER_64B_STRUCT = struct.Struct(ATELIER_HEADER_64B_FORMAT)
assert ATELIER_HEADER_64B_STRUCT.size == HEADER_COMPACT_SIZE


class AtelierSlabHeader(NamedTuple):
    """Cabecera canónica 64B compartida bit-a-bit con C++20 (`atelier_abi.hpp`) y Rust (`atelier_stiefel.rs`)."""
    magic: int
    version: int
    D: int
    k: int
    isometry_error: float
    latency_us: float
    timestamp_ns: int
    heartbeat_ns: int
    sequence: int
    mac64: int

    @classmethod
    def unpack(cls, buffer: bytes, offset: int = 0) -> "AtelierSlabHeader":
        if len(buffer) - offset < HEADER_COMPACT_SIZE:
            raise ValueError(f"Atelier ABI header truncated: {len(buffer) - offset} < {HEADER_COMPACT_SIZE}")
        return cls(*ATELIER_HEADER_64B_STRUCT.unpack_from(buffer, offset))

    def pack(self) -> bytes:
        return ATELIER_HEADER_64B_STRUCT.pack(
            self.magic,
            self.version,
            self.D,
            self.k,
            self.isometry_error,
            self.latency_us,
            self.timestamp_ns,
            self.heartbeat_ns,
            self.sequence,
            self.mac64,
        )


PMTP_ABI_KIND_COMPACT = "pmtp_compact_64b"
PMTP_ABI_KIND_ATELIER = "atelier_slab_64b"
PMTP_ABI_KIND_ATELIER_V2 = "atelier_slab_128b_v2"

# ============================================================================
# ABI v2 CANÓNICA: 128 bytes exactos (Deep Council 2026-12-21, 1-HYBRID Phase 1)
# Separación física de líneas de caché (0 false sharing, fail-closed vs v1):
#   Cache line 0 [0..64)  — INMUTABLE + SipHash-2-4 MAC64 sobre [0..56) + payload
#   Cache line 1 [64..128) — MUTABLE (seqlock, active_readers, flags, reserved)
# ============================================================================
PMTP_MAGIC_ATELIER_V2 = 0x504D5452  # ASCII "PMTR" (distinto de v1 "PMTP" -> fail-closed)
PMTP_ABI_V2_VERSION = 2
ATELIER_HEADER_128B_SIZE = 128
ATELIER_HEADER_128B_FORMAT = "<IIIIddQQQQQQQ40s"
ATELIER_HEADER_128B_STRUCT = struct.Struct(ATELIER_HEADER_128B_FORMAT)
assert ATELIER_HEADER_128B_STRUCT.size == ATELIER_HEADER_128B_SIZE, (
    f"Invalid Atelier v2 header size: {ATELIER_HEADER_128B_STRUCT.size}"
)


class AtelierSlabHeaderV2(NamedTuple):
    """Cabecera canónica 128B ABI v2 con línea mutable separada y secuencia/nonce en MAC64."""
    magic: int
    version: int
    D: int
    k: int
    isometry_error: float
    latency_us: float
    heartbeat_ns: int
    boot_id_nonce: int
    sequence_auth: int
    mac64: int
    seqlock: int = 2
    active_readers: int = 0
    flags: int = 0
    reserved: bytes = b"\x00" * 40

    @classmethod
    def unpack(cls, buffer: bytes, offset: int = 0) -> "AtelierSlabHeaderV2":
        if len(buffer) - offset < ATELIER_HEADER_128B_SIZE:
            raise ValueError(
                f"Atelier ABI v2 header truncated: {len(buffer) - offset} < {ATELIER_HEADER_128B_SIZE}"
            )
        return cls(*ATELIER_HEADER_128B_STRUCT.unpack_from(buffer, offset))

    def pack(self) -> bytes:
        res = self.reserved if len(self.reserved) == 40 else (self.reserved + b"\x00" * 40)[:40]
        return ATELIER_HEADER_128B_STRUCT.pack(
            self.magic,
            self.version,
            self.D,
            self.k,
            self.isometry_error,
            self.latency_us,
            self.heartbeat_ns,
            self.boot_id_nonce,
            self.sequence_auth,
            self.mac64,
            self.seqlock,
            self.active_readers,
            self.flags,
            res,
        )


def validate_atelier_header_v2(hdr: AtelierSlabHeaderV2, buffer_nbytes: Optional[int] = None) -> None:
    """Validación fail-closed de ABI v2 (128B). Rechaza magic/version v1."""
    import math
    if hdr.magic != PMTP_MAGIC_ATELIER_V2:
        raise ValueError(f"Invalid Atelier v2 magic: {hex(hdr.magic)} != {hex(PMTP_MAGIC_ATELIER_V2)}")
    if hdr.version != PMTP_ABI_V2_VERSION:
        raise ValueError(f"Unsupported Atelier v2 version {hdr.version} (expected {PMTP_ABI_V2_VERSION})")
    if hdr.D <= 0 or hdr.k <= 0 or (hdr.D * hdr.k) > PMTP_MAX_ELEMENTS:
        raise ValueError(f"Out-of-bounds Atelier v2 dimensions D={hdr.D}, k={hdr.k}")
    if not (math.isfinite(hdr.isometry_error) and math.isfinite(hdr.latency_us)):
        raise FloatingPointError("Non-finite float metric in AtelierSlabHeaderV2")
    if hdr.boot_id_nonce == 0:
        raise ValueError("Atelier v2 boot_id_nonce must be non-zero CSPRNG nonce")
    if buffer_nbytes is not None:
        required = ATELIER_HEADER_128B_SIZE + hdr.D * hdr.k * 8
        if required > buffer_nbytes:
            raise ValueError(f"Atelier v2 payload overflow: required {required}B > mapped {buffer_nbytes}B")


def pack_atelier_slab_v2(
    payload_bytes: bytes,
    D: int,
    k: int,
    auth_key16: bytes,
    isometry_error: float = 0.0,
    latency_us: float = 0.0,
    heartbeat_ns: Optional[int] = None,
    boot_id_nonce: Optional[int] = None,
    sequence_auth: int = 1,
    seqlock: int = 2,
    active_readers: int = 0,
    flags: int = 0,
) -> bytes:
    """Empaqueta slab ABI v2 (128B) con MAC64 sobre [0..56) + payload (incl. epoch, boot_id_nonce y sequence_auth)."""
    import math
    import os
    import time
    from pmtp.pmtp_shm_bus import siphash24_u64

    if len(auth_key16) != 16:
        raise ValueError(f"auth_key16 must be 16 bytes, got {len(auth_key16)}")
    if D <= 0 or k <= 0 or (D * k) > PMTP_MAX_ELEMENTS:
        raise ValueError(f"Invalid Atelier v2 dimensions D={D}, k={k}")
    if len(payload_bytes) != D * k * 8:
        raise ValueError(f"Payload mismatch: {len(payload_bytes)} != {D * k * 8}")
    if not (math.isfinite(isometry_error) and math.isfinite(latency_us)):
        raise FloatingPointError("Non-finite metric passed to pack_atelier_slab_v2")
    if sequence_auth < 0:
        raise ValueError("sequence_auth must be >= 0")

    hb = int(time.time_ns() if heartbeat_ns is None else heartbeat_ns)
    if boot_id_nonce is None:
        nonce = int.from_bytes(os.urandom(8), "little")
        while nonce == 0:
            nonce = int.from_bytes(os.urandom(8), "little")
    else:
        nonce = int(boot_id_nonce)
        if nonce == 0:
            raise ValueError("boot_id_nonce must be non-zero")

    hdr_zero = AtelierSlabHeaderV2(
        magic=PMTP_MAGIC_ATELIER_V2,
        version=PMTP_ABI_V2_VERSION,
        D=int(D),
        k=int(k),
        isometry_error=float(isometry_error),
        latency_us=float(latency_us),
        heartbeat_ns=hb,
        boot_id_nonce=nonce,
        sequence_auth=int(sequence_auth),
        mac64=0,
        seqlock=int(seqlock),
        active_readers=int(active_readers),
        flags=int(flags),
    )
    prefix56 = hdr_zero.pack()[:56]
    mac64 = siphash24_u64(auth_key16, prefix56 + payload_bytes)
    return hdr_zero._replace(mac64=mac64).pack() + payload_bytes


def verify_atelier_slab_v2_mac64(raw_slab: bytes, auth_key16: bytes) -> tuple[bool, AtelierSlabHeaderV2]:
    """Verifica ABI v2 (128B) fail-closed y SipHash-2-4 MAC64 sobre [0..56) + payload."""
    import hmac
    from pmtp.pmtp_shm_bus import siphash24_u64

    if len(auth_key16) != 16:
        raise ValueError(f"auth_key16 must be 16 bytes, got {len(auth_key16)}")
    hdr = AtelierSlabHeaderV2.unpack(raw_slab, 0)
    try:
        validate_atelier_header_v2(hdr, buffer_nbytes=len(raw_slab))
    except (ValueError, FloatingPointError):
        return False, hdr
    expected_payload_bytes = hdr.D * hdr.k * 8
    payload = raw_slab[ATELIER_HEADER_128B_SIZE:]
    if len(payload) != expected_payload_bytes:
        return False, hdr
    expected_u64 = siphash24_u64(auth_key16, raw_slab[:56] + payload)
    ok = hmac.compare_digest(struct.pack("<Q", expected_u64), struct.pack("<Q", hdr.mac64))
    return ok, hdr


class PersistentPmtpReplayWindow:
    """
    Ventana anti-replay persistente (atomic temp+fsync+replace) sobre `(heartbeat_ns, boot_id_nonce, sequence_auth)`.

    Mitiga el riesgo residual señalado en Deep Council 2026-12-21 Round 2 (OpenAI GPT-6.2 Astra / Claude Opus 5.5):
    la pérdida de estado anti-replay tras reinicio del verificador o rollback del reloj de pared.
    """

    def __init__(self, state_path: str) -> None:
        import json
        from pathlib import Path
        self._path = Path(state_path)
        self._state: Dict[str, Dict[str, Any]] = {}
        if self._path.is_file():
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError(f"Corrupt replay state file: {self._path}")
            self._state = raw

    def _persist(self) -> None:
        import json
        import os
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(self._path.suffix + ".tmp")
        data = json.dumps(self._state, sort_keys=True).encode("utf-8")
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self._path)

    def check_and_advance_v2(
        self, channel_id: str, heartbeat_ns: int, boot_id_nonce: int, sequence_auth: int
    ) -> bool:
        if sequence_auth < 0 or boot_id_nonce == 0:
            return False
        epoch_key = f"{int(heartbeat_ns)}:{int(boot_id_nonce):016x}"
        entry = self._state.get(channel_id)
        if entry is None:
            self._state[channel_id] = {
                "current_epoch": epoch_key,
                "last_seq": int(sequence_auth),
                "retired_epochs": [],
            }
            self._persist()
            return True
        if epoch_key in entry.get("retired_epochs", []):
            return False
        if epoch_key == entry.get("current_epoch"):
            if int(sequence_auth) <= int(entry.get("last_seq", -1)):
                return False
            entry["last_seq"] = int(sequence_auth)
            self._persist()
            return True
        retired = list(entry.get("retired_epochs", []))
        if entry.get("current_epoch"):
            retired.append(entry["current_epoch"])
        self._state[channel_id] = {
            "current_epoch": epoch_key,
            "last_seq": int(sequence_auth),
            "retired_epochs": retired,
        }
        self._persist()
        return True


def verify_atelier_slab_v2_anti_replay(
    raw_slab: bytes,
    auth_key16: bytes,
    replay_window: PersistentPmtpReplayWindow,
    channel_id: str = "default",
    expected_boot_id_nonce: Optional[int] = None,
) -> tuple[bool, AtelierSlabHeaderV2, str]:
    """Autentica ABI v2 (128B) MAC64 + anti-replay persistente `(heartbeat_ns, boot_id_nonce, sequence_auth)`."""
    ok, hdr = verify_atelier_slab_v2_mac64(raw_slab, auth_key16)
    if not ok:
        return False, hdr, "REJECTED_V2_INVALID_MAC64"
    if expected_boot_id_nonce is not None and int(hdr.boot_id_nonce) != int(expected_boot_id_nonce):
        return False, hdr, f"REJECTED_V2_BOOT_ID_MISMATCH({hdr.boot_id_nonce}!={expected_boot_id_nonce})"
    if not replay_window.check_and_advance_v2(
        channel_id, int(hdr.heartbeat_ns), int(hdr.boot_id_nonce), int(hdr.sequence_auth)
    ):
        return False, hdr, f"REJECTED_V2_REPLAY(seq={hdr.sequence_auth},boot={hdr.boot_id_nonce:016x})"
    return True, hdr, "ATELIER_SLAB_V2_AUTHENTICATED_FRESH"


def validate_atelier_header(hdr: AtelierSlabHeader, buffer_nbytes: Optional[int] = None) -> None:
    """
    Validación estricta de `AtelierSlabHeader` (ABI C++20/Rust 64B, versión 1).

    Why:
        Garantiza que las dimensiones `(D, k)` y métricas escalares no provoquen desbordamiento
        de buffer ni propaguen `NaN`/`Inf` al cruzar el límite binario Python <-> C++20/Rust.
    Bound:
        `magic == 0x504D5450`, `version in [1, 1]`, `0 < D*k <= 2^28`, métricas finitas,
        y `64 + D*k*8 <= buffer_nbytes`.
    Silicon Witness:
        `tests/test_abi_offsets.py` y `tests/test_kvmark_and_numeric_remediation.py`.
    """
    import math
    if hdr.magic != PMTP_MAGIC_NUMBER:
        raise ValueError(f"Invalid Atelier PMTP magic: {hex(hdr.magic)} != {hex(PMTP_MAGIC_NUMBER)}")
    if not (PMTP_ABI_MIN_VERSION <= hdr.version <= PMTP_ABI_MAX_VERSION):
        raise ValueError(
            f"Unsupported Atelier ABI version {hdr.version} (expected {PMTP_ABI_MIN_VERSION}..{PMTP_ABI_MAX_VERSION})"
        )
    if hdr.D <= 0 or hdr.k <= 0 or (hdr.D * hdr.k) > PMTP_MAX_ELEMENTS:
        raise ValueError(f"Out-of-bounds Atelier dimensions D={hdr.D}, k={hdr.k}")
    if not (math.isfinite(hdr.isometry_error) and math.isfinite(hdr.latency_us)):
        raise FloatingPointError("Non-finite float metric in AtelierSlabHeader")
    if buffer_nbytes is not None:
        required = HEADER_COMPACT_SIZE + hdr.D * hdr.k * 8
        if required > buffer_nbytes:
            raise ValueError(f"Atelier ABI payload overflow: required {required}B > mapped {buffer_nbytes}B")


def verify_atelier_slab_mac64(raw_slab: bytes, auth_key16: bytes) -> tuple[bool, AtelierSlabHeader]:
    """
    Verifica cabecera `AtelierSlabHeader` (64B) y SipHash-2-4 MAC64 sobre `[0..48) + payload`.

    Why:
        Autentica los 48 bytes inmutables de cabecera y el payload completo en tiempo constante
        (`hmac.compare_digest`), excluyendo únicamente el campo `[56..64)` (`mac64`) y el slot
        mutable `[48..56)` no cubierto en lectura directa; complementarse con `verify_atelier_slab_anti_replay`
        para defensa contra reenvío de slabs válidos.
    Bound:
        Clave estricta de 16 bytes; valida `magic`, `version`, tamaño exacto `D*k*8` y MAC64.
    Silicon Witness:
        `tests/test_kvmark_and_numeric_remediation.py::test_topic6_atelier_abi_cross_language_cpp_to_python`.
    """
    import hmac
    from pmtp.pmtp_shm_bus import siphash24_u64

    if len(auth_key16) != 16:
        raise ValueError(f"auth_key16 must be 16 bytes, got {len(auth_key16)}")
    hdr = AtelierSlabHeader.unpack(raw_slab, 0)
    if hdr.magic != PMTP_MAGIC_NUMBER or hdr.version != PMTP_ABI_MIN_VERSION:
        return False, hdr
    expected_payload_bytes = hdr.D * hdr.k * 8
    payload = raw_slab[HEADER_COMPACT_SIZE:]
    if len(payload) != expected_payload_bytes:
        return False, hdr
    expected_u64 = siphash24_u64(auth_key16, raw_slab[:48] + payload)
    ok = hmac.compare_digest(struct.pack("<Q", expected_u64), struct.pack("<Q", hdr.mac64))
    return ok, hdr


class PmtpReplayWindow:
    """
    Rastreador monotónico anti-replay por `(key_epoch_id)` sobre slabs `AtelierSlabHeader`.

    Why:
        Un slab autenticado con SipHash-2-4 MAC64 sigue siendo vulnerable a replay si el receptor
        no registra la secuencia monotónica ni vincula la época (`heartbeat_ns` / `epoch_nonce`).
        Nota de reinicio: al reiniciar el proceso emisor, debe rotarse `epoch_nonce` (o clave)
        para no rechazar la nueva secuencia >= 1 ni aceptar paquetes de la época anterior.
    Bound:
        Exige `sequence > last_seq` dentro del mismo `epoch_nonce`; rechaza duplicados/regresiones
        y épocas retiradas fail-closed.
    Silicon Witness:
        `tests/test_redteam_council_20261216.py::test_atelier_anti_replay_window`.
    """

    def __init__(self) -> None:
        self._state: Dict[str, tuple[int, int]] = {}
        self._retired_epochs: set[tuple[str, int]] = set()

    def check_and_advance(self, channel_id: str, sequence: int, epoch_nonce: int) -> bool:
        if sequence < 0:
            return False
        if (channel_id, epoch_nonce) in self._retired_epochs:
            return False
        prev = self._state.get(channel_id)
        if prev is None:
            self._state[channel_id] = (epoch_nonce, sequence)
            return True
        prev_epoch, prev_seq = prev
        if epoch_nonce == prev_epoch:
            if sequence <= prev_seq:
                return False
            self._state[channel_id] = (epoch_nonce, sequence)
            return True
        # Cambio explícito de época: retirar la época anterior para bloquear re-apertura
        self._retired_epochs.add((channel_id, prev_epoch))
        self._state[channel_id] = (epoch_nonce, sequence)
        return True


def verify_atelier_slab_anti_replay(
    raw_slab: bytes,
    auth_key16: bytes,
    replay_window: PmtpReplayWindow,
    channel_id: str = "default",
    expected_epoch_nonce: Optional[int] = None,
) -> tuple[bool, AtelierSlabHeader, str]:
    """
    Autentica `AtelierSlabHeader` (MAC64) + valida monotonía anti-replay `(sequence, epoch_nonce)`.

    Why:
        Combina integridad criptográfica SipHash-2-4 con ventana monotónica por canal/época
        para bloquear ataques de repetición de slabs previamente firmados.
    Bound:
        Falla cerrado ante MAC inválido, tamaño inválido, `expected_epoch_nonce` divergente,
        o `sequence <= last_seen`.
    Silicon Witness:
        `tests/test_redteam_council_20261216.py::test_atelier_anti_replay_window`.
    """
    ok, hdr = verify_atelier_slab_mac64(raw_slab, auth_key16)
    if not ok:
        return False, hdr, "REJECTED_INVALID_MAC64"
    epoch = int(hdr.heartbeat_ns)
    if expected_epoch_nonce is not None and epoch != int(expected_epoch_nonce):
        return False, hdr, f"REJECTED_EPOCH_MISMATCH({epoch}!={expected_epoch_nonce})"
    if not replay_window.check_and_advance(channel_id, int(hdr.sequence), epoch):
        return False, hdr, f"REJECTED_REPLAY_OR_STALE_SEQ(seq={hdr.sequence},epoch={epoch})"
    return True, hdr, "ATELIER_SLAB_AUTHENTICATED_FRESH"


def pack_atelier_slab(
    payload_bytes: bytes,
    D: int,
    k: int,
    auth_key16: bytes,
    isometry_error: float = 0.0,
    latency_us: float = 0.0,
    timestamp_ns: Optional[int] = None,
    heartbeat_ns: Optional[int] = None,
    sequence: int = 2,
) -> bytes:
    """Empaqueta un slab canonico 64B `AtelierSlabHeader` + payload FP64 con SipHash-2-4 MAC64."""
    import time
    from pmtp.pmtp_shm_bus import siphash24_u64

    if len(auth_key16) != 16:
        raise ValueError(f"auth_key16 must be 16 bytes, got {len(auth_key16)}")
    if D <= 0 or k <= 0:
        raise ValueError(f"Dimensiones invalidas D={D}, k={k}")
    if len(payload_bytes) != D * k * 8:
        raise ValueError(f"Payload mismatch: {len(payload_bytes)} != {D * k * 8}")

    now_ns = time.time_ns()
    ts = int(now_ns if timestamp_ns is None else timestamp_ns)
    hb = int(now_ns if heartbeat_ns is None else heartbeat_ns)
    hdr_zero = AtelierSlabHeader(
        magic=PMTP_MAGIC_NUMBER,
        version=PMTP_ABI_MIN_VERSION,
        D=int(D),
        k=int(k),
        isometry_error=float(isometry_error),
        latency_us=float(latency_us),
        timestamp_ns=ts,
        heartbeat_ns=hb,
        sequence=int(sequence),
        mac64=0,
    )
    prefix48 = hdr_zero.pack()[:48]
    mac64 = siphash24_u64(auth_key16, prefix48 + payload_bytes)
    hdr_signed = hdr_zero._replace(mac64=mac64)
    return hdr_signed.pack() + payload_bytes

# Formato PolydimWireHeader 128B (Paridad C-Dart FFI @Packed(1)):
# magic(4B I), version(2B H), flags(2B H), slab_id(16B 16s),
# timestamp_ns(8B Q), dimension_d(8B Q), rank_k(8B Q), dtype(4B I),
# stiefel_defect(8B d), signature_blake2s(32B 32s), reserved(36B 36s)
# Total = 4 + 2 + 2 + 16 + 8 + 8 + 8 + 4 + 8 + 32 + 36 = 128 bytes.
WIRE_HEADER_128B_SIZE = 128
WIRE_HEADER_128B_FORMAT = "<IHH16sQQQId32s36s"
WIRE_HEADER_128B_STRUCT = struct.Struct(WIRE_HEADER_128B_FORMAT)
assert WIRE_HEADER_128B_STRUCT.size == WIRE_HEADER_128B_SIZE, f"Taille invalide: {WIRE_HEADER_128B_STRUCT.size}"

# Formato descriptor wire extendido 120B (Enmienda E24-1):
# Base 64B fields (hasta retired flags), state(2B H),
# batch_size(4B I), seq_len(4B I), dim_source(4B I), dim_latent(4B I), flags(4B I),
# reserved_ext(8B Q), blake3_hash(32B 32s), padding_ext(8B 8s)
# Total = 50 + 2 + 4 + 4 + 4 + 4 + 4 + 8 + 32 + 8 = 120 bytes.
WIRE_DESCRIPTOR_FORMAT = "<IHHIIQQdIHH??HIIIIIQ32s8s"
WIRE_DESCRIPTOR_STRUCT = struct.Struct(WIRE_DESCRIPTOR_FORMAT)
assert WIRE_DESCRIPTOR_STRUCT.size == WIRE_DESCRIPTOR_120B_SIZE, f"Taille invalide: {WIRE_DESCRIPTOR_STRUCT.size}"


class PmtpCompactHeader(NamedTuple):
    magic: int
    version: int
    dtype_id: int
    active_slot: int
    slab_id: int
    num_elements: int
    timestamp_ns: int
    scale: float
    generation: int
    retired_slot0: bool
    retired_slot1: bool
    reserved_flags: int
    state_and_readers: int
    reserved: bytes

    @classmethod
    def unpack(cls, buffer: bytes, validate: bool = True) -> "PmtpCompactHeader":
        if len(buffer) < HEADER_COMPACT_SIZE:
            raise ValueError(f"ABI header truncated: {len(buffer)} < {HEADER_COMPACT_SIZE}")
        raw = HEADER_COMPACT_STRUCT.unpack(buffer[:HEADER_COMPACT_SIZE])
        hdr = cls(*raw)
        if validate:
            validate_compact_header(hdr, len(buffer) if len(buffer) > HEADER_COMPACT_SIZE else None)
        return hdr

    def pack(self) -> bytes:
        return HEADER_COMPACT_STRUCT.pack(
            self.magic,
            self.version,
            self.dtype_id,
            self.active_slot,
            self.slab_id,
            self.num_elements,
            self.timestamp_ns,
            self.scale,
            self.generation,
            self.retired_slot0,
            self.retired_slot1,
            self.reserved_flags,
            self.state_and_readers,
            self.reserved
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "magic": hex(self.magic),
            "version": self.version,
            "dtype": PmtpDType(self.dtype_id).name,
            "active_slot": self.active_slot,
            "slab_id": hex(self.slab_id),
            "num_elements": self.num_elements,
            "timestamp_ns": self.timestamp_ns,
            "scale": self.scale,
            "generation": self.generation,
            "retired_slot0": self.retired_slot0,
            "retired_slot1": self.retired_slot1,
            "active_readers": self.state_and_readers & PMTP_READERS_MASK,
            "destroying": bool(self.state_and_readers & PMTP_DESTROYING_BIT),
            "preempt_abort": bool(self.state_and_readers & PMTP_PREEMPT_ABORT_BIT),
            "steer_delta": bool(self.state_and_readers & PMTP_STEER_DELTA_BIT),
        }


def validate_compact_header(hdr: PmtpCompactHeader, buffer_nbytes: Optional[int] = None) -> None:
    """Validación estricta de versión ABI, magia, rango de dimensiones y límites de buffer."""
    import math
    if hdr.magic != PMTP_MAGIC_NUMBER:
        raise ValueError(f"Invalid PMTP magic: {hex(hdr.magic)} != {hex(PMTP_MAGIC_NUMBER)}")
    if not (PMTP_ABI_MIN_VERSION <= hdr.version <= PMTP_ABI_MAX_VERSION):
        raise ValueError(
            f"Unsupported PMTP ABI version {hdr.version} (expected {PMTP_ABI_MIN_VERSION}..{PMTP_ABI_MAX_VERSION})"
        )
    if hdr.dtype_id not in _DTYPE_ITEMSIZE:
        raise ValueError(f"Invalid PMTP dtype_id: {hdr.dtype_id}")
    if hdr.active_slot not in (0, 1):
        raise ValueError(f"Invalid double-buffer active_slot: {hdr.active_slot}")
    if hdr.num_elements <= 0 or hdr.num_elements > PMTP_MAX_ELEMENTS:
        raise ValueError(f"Out-of-bounds num_elements: {hdr.num_elements}")
    if not math.isfinite(hdr.scale):
        raise FloatingPointError(f"Non-finite scale in ABI header: {hdr.scale}")
    if buffer_nbytes is not None:
        required = HEADER_COMPACT_SIZE + 2 * hdr.num_elements * _DTYPE_ITEMSIZE[hdr.dtype_id]
        if required > buffer_nbytes:
            raise ValueError(f"ABI payload overflow: required {required}B > mapped {buffer_nbytes}B")


def inspect_header_64b(buffer: bytes, total_nbytes: Optional[int] = None) -> tuple[str, Any]:
    """
    Discrimina explícitamente entre `PmtpCompactHeader` (SHM doble-buffer Python)
    y `AtelierSlabHeader` (ABI nativa C++20/Rust single-buffer) para evitar ABI confusion.
    """
    if len(buffer) < HEADER_COMPACT_SIZE:
        raise ValueError(f"ABI header truncated: {len(buffer)} < {HEADER_COMPACT_SIZE}")

    buf_len = len(buffer) if (total_nbytes is None and len(buffer) > HEADER_COMPACT_SIZE) else total_nbytes
    compact_err: Optional[Exception] = None
    atelier_err: Optional[Exception] = None
    compact_hdr: Optional[PmtpCompactHeader] = None
    atelier_hdr: Optional[AtelierSlabHeader] = None

    try:
        compact_hdr = PmtpCompactHeader.unpack(buffer[:HEADER_COMPACT_SIZE], validate=False)
        validate_compact_header(compact_hdr, buf_len)
    except Exception as exc:
        compact_hdr = None
        compact_err = exc

    try:
        atelier_hdr = AtelierSlabHeader.unpack(buffer, 0)
        validate_atelier_header(atelier_hdr, buf_len)
    except Exception as exc:
        atelier_hdr = None
        atelier_err = exc

    if buf_len is not None:
        compact_exact = (
            compact_hdr is not None
            and buf_len == HEADER_COMPACT_SIZE + 2 * compact_hdr.num_elements * _DTYPE_ITEMSIZE[compact_hdr.dtype_id]
        )
        atelier_exact = (
            atelier_hdr is not None
            and buf_len == HEADER_COMPACT_SIZE + atelier_hdr.D * atelier_hdr.k * 8
        )
        if compact_exact and not atelier_exact:
            return PMTP_ABI_KIND_COMPACT, compact_hdr
        if atelier_exact and not compact_exact:
            return PMTP_ABI_KIND_ATELIER, atelier_hdr

    if compact_hdr is not None and atelier_hdr is None:
        return PMTP_ABI_KIND_COMPACT, compact_hdr
    if atelier_hdr is not None and compact_hdr is None:
        return PMTP_ABI_KIND_ATELIER, atelier_hdr
    if compact_hdr is not None and atelier_hdr is not None:
        raise ValueError(
            "Ambiguous 64B PMTP header: matches both PmtpCompactHeader and AtelierSlabHeader; "
            "pass full slab buffer or unpack explicitly."
        )
    raise ValueError(f"Invalid 64B PMTP header (compact={compact_err}; atelier={atelier_err})")


def transcode_atelier_slab_to_pmtp_bus(
    raw_slab: bytes,
    bus: Any,
    slab_id: int,
    auth_key16: bytes,
) -> tuple[AtelierSlabHeader, str]:
    """
    Puente explícito Atelier C++20/Rust 64B -> PmtpShmBus (`PmtpCompactHeader` doble-buffer).
    Verifica SipHash-2-4 MAC64 antes de decodificar y publicar en SHM (fail-closed).
    """
    import numpy as np

    ok, hdr = verify_atelier_slab_mac64(raw_slab, auth_key16)
    if not ok:
        raise PermissionError("Atelier slab MAC64 authentication or header validation failed")
    validate_atelier_header(hdr, len(raw_slab))
    arr = np.frombuffer(raw_slab[HEADER_COMPACT_SIZE:], dtype=np.float64).reshape((hdr.D, hdr.k)).copy()
    bus.allocate_tensor_slab(slab_id, hdr.D * hdr.k, np.float64)
    if not bus.publish_snapshot_atomic(slab_id, arr.reshape(-1)):
        raise RuntimeError(f"Failed atomic publish into PmtpShmBus slab {slab_id}")
    return hdr, f"pmtp_shm://{bus.prefix}/{slab_id}"


def derive_pmtp_key16(key_raw: bytes) -> bytes:
    """Derivación canónica de clave SipHash-2-4 (16B = SHA-256[:16]), idéntica en C++20 y Python."""
    return hashlib.sha256(key_raw).digest()[:16]


def _resolve_siphash_manifest_path(base_dir: str) -> str:
    import os
    override = os.environ.get("PMTP_SIPHASH_MANIFEST_PATH", "").strip()
    return override if override else os.path.join(base_dir, "atelier_siphash_manifest.json")


def _verify_native_manifest_sha256(candidate: str, filename: str, base_dir: str) -> bool:
    """Verifica el SHA-256 de una biblioteca nativa contra atelier_siphash_manifest.json (H-05)."""
    import hashlib
    import json
    import os
    import warnings

    manifest_path = _resolve_siphash_manifest_path(base_dir)
    if not os.path.exists(manifest_path):
        warnings.warn(
            f"Manifesto SHA-256 ausente ({manifest_path}); se rechaza carga FFI de {filename}.",
            RuntimeWarning,
        )
        return False
    try:
        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)
    except Exception as exc:
        warnings.warn(f"Manifesto SHA-256 invalido ({manifest_path}): {exc}", RuntimeWarning)
        return False
    expected = manifest.get(filename) if isinstance(manifest, dict) else None
    if not isinstance(expected, str) or len(expected) != 64:
        warnings.warn(f"Entrada SHA-256 faltante o invalida para {filename} en manifesto.", RuntimeWarning)
        return False
    h = hashlib.sha256()
    with open(candidate, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    actual = h.hexdigest().lower()
    if actual != expected.lower():
        warnings.warn(
            f"SHA-256 mismatch para {filename}: esperado={expected.lower()}, actual={actual}; carga FFI rechazada.",
            RuntimeWarning,
        )
        return False
    return True


def _load_native_siphash():
    import ctypes
    import os
    import sys
    base_dir = os.path.dirname(os.path.abspath(__file__))
    if sys.platform == "win32":
        exts = ("atelier_siphash_v2.dll", "atelier_siphash.dll")
    elif sys.platform == "darwin":
        exts = ("libatelier_siphash.dylib",)
    else:
        exts = ("libatelier_siphash.so",)
    for ext in exts:
        candidate = os.path.join(base_dir, ext)
        if os.path.exists(candidate):
            if not _verify_native_manifest_sha256(candidate, ext, base_dir):
                continue
            try:
                from pmtp.native_loader import load_verified_cdll
                lib = load_verified_cdll(
                    candidate,
                    manifest_path=_resolve_siphash_manifest_path(base_dir),
                    strict=True,
                )
                fn_checked = getattr(lib, "pmtp_siphash24_u64_checked", None)
                if fn_checked is not None:
                    fn_checked.argtypes = [
                        ctypes.c_char_p,
                        ctypes.c_char_p,
                        ctypes.c_size_t,
                        ctypes.POINTER(ctypes.c_uint64),
                    ]
                    fn_checked.restype = ctypes.c_int32
                    return ("checked", fn_checked)
                fn = lib.pmtp_siphash24_u64
                fn.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_size_t]
                fn.restype = ctypes.c_uint64
                return ("raw", fn)
            except OSError:
                continue
    if os.environ.get("PMTP_REQUIRE_NATIVE_FFI", "0") == "1":
        raise RuntimeError(
            f"Native FFI SipHash library required (PMTP_REQUIRE_NATIVE_FFI=1) but not found or unverified in {base_dir}"
        )
    return None


_NATIVE_SIPHASH24 = _load_native_siphash()


def is_native_siphash_loaded() -> bool:
    """Retorna True si la biblioteca compartida Rust/C++ SipHash-2-4 está cargada vía ctypes."""
    return _NATIVE_SIPHASH24 is not None


def siphash24_u64(key16: bytes, data: bytes) -> int:
    """
    Implementación bit-exacta SipHash-2-4 (64-bit) compatible con `atelier_abi.hpp` y `atelier_siphash.rs`.

    Why:
        Usa `pmtp_siphash24_u64_checked` (Rust cdylib verificada por SHA-256) cuando está presente
        para distinguir errores de puntero nulo (`rc != 0`) de un tag válido igual a `0`.
    Bound:
        Requiere `isinstance(key16, (bytes, bytearray))` con longitud exacta `16` y `data` no nulo.
    Silicon Witness:
        `tests/test_redteam_council_20261216.py::test_siphash_checked_null_key_fails_closed`
        y `tests/test_mcp_abi64_conformity.py`.
    """
    if not isinstance(key16, (bytes, bytearray)) or len(key16) != 16:
        raise ValueError(f"SipHash-2-4 requiere clave bytes de 16 bytes, recibido {type(key16).__name__} len={len(key16) if hasattr(key16, '__len__') else 'N/A'}")
    if not isinstance(data, (bytes, bytearray)):
        raise TypeError(f"SipHash-2-4 requiere data bytes/bytearray, recibido {type(data).__name__}")
    key_b = bytes(key16)
    data_b = bytes(data)

    if _NATIVE_SIPHASH24 is not None:
        mode, fn = _NATIVE_SIPHASH24
        if mode == "checked":
            import ctypes
            out_tag = ctypes.c_uint64(0)
            rc = int(fn(key_b, data_b, len(data_b), ctypes.byref(out_tag)))
            if rc != 0:
                raise RuntimeError(f"Native pmtp_siphash24_u64_checked failed closed with rc={rc}")
            return int(out_tag.value)
        return int(fn(key_b, data_b, len(data_b)))

    mask = 0xFFFFFFFFFFFFFFFF

    def rotl(x: int, b: int) -> int:
        return ((x << b) | (x >> (64 - b))) & mask

    k0, k1 = struct.unpack("<QQ", key16)
    v0 = 0x736F6D6570736575 ^ k0
    v1 = 0x646F72616E646F6D ^ k1
    v2 = 0x6C7967656E657261 ^ k0
    v3 = 0x7465646279746573 ^ k1

    def sipround() -> None:
        nonlocal v0, v1, v2, v3
        v0 = (v0 + v1) & mask
        v1 = rotl(v1, 13) ^ v0
        v0 = rotl(v0, 32)
        v2 = (v2 + v3) & mask
        v3 = rotl(v3, 16) ^ v2
        v0 = (v0 + v3) & mask
        v3 = rotl(v3, 21) ^ v0
        v2 = (v2 + v1) & mask
        v1 = rotl(v1, 17) ^ v2
        v2 = rotl(v2, 32)

    n = len(data)
    full = n & ~7
    for off in range(0, full, 8):
        (m,) = struct.unpack_from("<Q", data, off)
        v3 ^= m
        sipround()
        sipround()
        v0 ^= m

    b = (n & 0xFF) << 56
    rem = n & 7
    for idx in range(rem):
        b |= data[full + idx] << (8 * idx)
    v3 ^= b
    sipround()
    sipround()
    v0 ^= b
    v2 ^= 0xFF
    for _ in range(4):
        sipround()
    return ((v0 ^ v1) ^ (v2 ^ v3)) & mask
