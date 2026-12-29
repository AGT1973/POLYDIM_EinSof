import gc
# ============================================================================
# PMTP SHM BUS V1.2 HARDENED (ZEROIZATION + 0600 PERMS + KEYED SIPHASH-2-4 MAC)
# Proyecto: PMTP (Phantom Memory Transfer Protocol)
# Autor: Ariel García Traba (Independent Research)
# Base Teórica: Teoremas T-MP12, T-MP15, T-MP17, T-MP20 (MP-55)
# ============================================================================

import os
import stat
import sys
import mmap
import secrets
import tempfile
import time
import math
import hmac
import struct
import hashlib
import threading
import weakref
import logging
from contextlib import contextmanager
from multiprocessing import shared_memory
from typing import Tuple, Dict, Any, Optional
import numpy as np

logger = logging.getLogger(__name__)

try:
    import fcntl
except ImportError:
    fcntl = None

try:
    import msvcrt
except ImportError:
    msvcrt = None

try:
    from .pmtp_types import (
        PMTP_MAGIC_NUMBER,
        PMTP_VERSION_V1,
        PMTP_FLAG_MEMFD_BACKED,
        PMTP_FLAG_SEALED,
        HEADER_COMPACT_SIZE,
        HEADER_COMPACT_FORMAT,
        HEADER_COMPACT_STRUCT,
        PmtpDType,
        PmtpState,
        PmtpCompactHeader,
        validate_compact_header,
        derive_pmtp_key16,
        siphash24_u64,
    )
except ImportError:
    from pmtp_types import (
        PMTP_MAGIC_NUMBER,
        PMTP_VERSION_V1,
        PMTP_FLAG_MEMFD_BACKED,
        PMTP_FLAG_SEALED,
        HEADER_COMPACT_SIZE,
        HEADER_COMPACT_FORMAT,
        HEADER_COMPACT_STRUCT,
        PmtpDType,
        PmtpState,
        PmtpCompactHeader,
        validate_compact_header,
        derive_pmtp_key16,
        siphash24_u64,
    )

try:
    from pmtp_pob_bus import PmtpPobProducer, PmtpPobConsumer, PmtpPobView, PmtpPolicy, PmtpStatus
except ImportError:
    pass

try:
    from .pmtp_metrics import PmtpMetricsCollector
except ImportError:
    from pmtp_metrics import PmtpMetricsCollector


class _MemfdShmAdapter:
    """Adaptador compatible con SharedMemory (.buf/.close/.unlink) respaldado por os.memfd_create."""
    def __init__(self, name: str, size: int, seal_resize: bool = True):
        if not hasattr(os, "memfd_create"):
            raise NotImplementedError("os.memfd_create no disponible en esta plataforma")
        mfd_flags = getattr(os, "MFD_CLOEXEC", 0) | getattr(os, "MFD_ALLOW_SEALING", 0)
        self.name = name
        self.fd = os.memfd_create(name, mfd_flags)
        try:
            os.fchmod(self.fd, 0o600)
            actual_mode = os.stat(self.fd).st_mode & 0o777
            if actual_mode != 0o600:
                raise PermissionError(f"Fail-closed: memfd mode esperado 0600, recibido {oct(actual_mode)}")
            os.ftruncate(self.fd, size)
            self._mmap = mmap.mmap(self.fd, size, access=mmap.ACCESS_WRITE)
            self.buf = memoryview(self._mmap)
            self.sealed = False
            if seal_resize and fcntl is not None and hasattr(fcntl, "F_ADD_SEALS"):
                seals = (
                    getattr(fcntl, "F_SEAL_SHRINK", 0x0002)
                    | getattr(fcntl, "F_SEAL_GROW", 0x0004)
                    | getattr(fcntl, "F_SEAL_SEAL", 0x0001)
                )
                try:
                    fcntl.fcntl(self.fd, fcntl.F_ADD_SEALS, seals)
                    f_get_seals = getattr(fcntl, "F_GET_SEALS", 1034)
                    applied = fcntl.fcntl(self.fd, f_get_seals)
                    if (applied & seals) != seals:
                        raise PermissionError(
                            f"Fail-closed: sellos F_SEAL_* incompletos (esperado {hex(seals)}, aplicado {hex(applied)})"
                        )
                    self.sealed = True
                except OSError as exc:
                    raise PermissionError("Fail-closed: no se pudieron aplicar/verificar sellos F_SEAL_* en memfd") from exc
        except Exception:
            os.close(self.fd)
            raise

    def close(self) -> None:
        try:
            if getattr(self, "buf", None) is not None:
                self.buf.release()
                self.buf = None
        except (OSError, BufferError, KeyError, ValueError, RuntimeError) as _cleanup_exc:
            logger.debug("PMTP release/teardown ignored: %s", _cleanup_exc)
        try:
            if getattr(self, "_mmap", None) is not None:
                self._mmap.close()
                self._mmap = None
        except (OSError, BufferError, KeyError, ValueError, RuntimeError) as _cleanup_exc:
            logger.debug("PMTP release/teardown ignored: %s", _cleanup_exc)
        if getattr(self, "fd", -1) >= 0:
            try:
                os.close(self.fd)
            except (OSError, FileNotFoundError, KeyError, ValueError) as _cleanup_exc:
                logger.debug("PMTP cleanup ignored: %s", _cleanup_exc)
            self.fd = -1

    def unlink(self) -> None:
        # memfd es anónimo y se destruye automáticamente al cerrar último descriptor (sin residuo en /dev/shm).
        # En sistemas POSIX multi-proceso, la transferencia entre procesos se realiza sin namespace global vía
        # descriptores anónimos transmitidos por socket de dominio UNIX usando SCM_RIGHTS (sendmsg/recvmsg).
        pass

    def export_fd(self) -> int:
        """Retorna el file descriptor anónimo listo para transmisión SCM_RIGHTS (sendmsg/recvmsg)."""
        if getattr(self, "fd", -1) < 0:
            raise ValueError("memfd ya cerrado o descriptor inválido")
        return self.fd


class _PinnedDlpackView(np.ndarray):
    """Universal (Python 3.10–3.15+) read-only ndarray view pinning the PMTP SHM lease for DLPack consumers without PEP 688."""
    pass


class PmtpLeasedArray(np.ndarray):
    """
    Subclase de ndarray con garantía de ciclo de vida de Lease Atómico y soporte nativo DLPack Zero-Copy.
    Exporta explícitamente `__dlpack__` y `__dlpack_device__` anclados a la memoria física compartida
    sin realizar copias intermedias, y verifica integridad MAC contra snapshot inmutable al cerrar.
    """
    @property
    def _bus_owner(self):
        ref = getattr(self, "_bus_ref", None)
        return ref() if ref is not None else None

    @_bus_owner.setter
    def _bus_owner(self, val) -> None:
        self._bus_ref = weakref.ref(val) if val is not None else None

    def __enter__(self) -> "PmtpLeasedArray":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.release_and_verify()

    def release_and_verify(self) -> None:
        """Verifica integridad MAC del slot arrendado contra el snapshot adquirido y libera si no hay pins DLPack."""
        bus = getattr(self, "_bus_owner", None)
        shm = getattr(self, "_shm_owner", None)
        slab_id = getattr(self, "_slab_id", None)
        slot = getattr(self, "_leased_slot", None)
        payload_bytes = getattr(self, "_payload_bytes", None)
        lease_state = getattr(self, "_lease_state", None)

        if lease_state is None:
            if getattr(self, "_lease_released", False) or bus is None or slab_id is None or slot is None:
                return
            self._lease_released = True
            fin = getattr(self, "_finalize_handle", None)
            if fin is not None:
                fin.detach()
                self._finalize_handle = None
            try:
                if shm is not None and payload_bytes is not None:
                    hdr = bus.read_header(slab_id)
                    bus._verify_mac(shm, hdr, slot, payload_bytes)
            finally:
                bus.release_reader_lease(slab_id, slot)
            return

        lock = lease_state["lock"]
        verify_err = None
        should_release_now = False
        with lock:
            if lease_state.get("release_requested", False):
                return
            lease_state["release_requested"] = True
            fin = getattr(self, "_finalize_handle", None)
            if fin is not None:
                fin.detach()
                self._finalize_handle = None
            self._lease_released = True

            if (
                not lease_state.get("mac_verified_on_exit", False)
                and bus is not None
                and shm is not None
                and payload_bytes is not None
                and slab_id is not None
                and slot is not None
            ):
                lease_state["mac_verified_on_exit"] = True
                try:
                    bus._verify_mac_snapshot(
                        shm,
                        lease_state["meta_48"],
                        lease_state["mac_tag"],
                        slot,
                        payload_bytes,
                        slab_id,
                    )
                except Exception as exc:
                    verify_err = exc

            if lease_state.get("active_pins", 0) == 0 and not lease_state.get("released", False):
                lease_state["released"] = True
                should_release_now = True

        if should_release_now and bus is not None and slab_id is not None and slot is not None:
            try:
                bus.release_reader_lease(slab_id, slot)
            except Exception:
                if verify_err is None:
                    raise
        if verify_err is not None:
            raise verify_err

    def __dlpack__(self, stream: Any = None, max_version: Any = None, dl_device: Any = None, copy: Optional[bool] = None):
        """
        Exporta cápsula PyCapsule DLPack sobre el buffer leased de SHM:
        - DLPack v1+ (`max_version >= (1, 0)` y `copy is not True`): zero-copy estrictamente read-only
          reteniendo el lease del slot hasta que el consumidor destruya la cápsula/tensor exportado.
        - DLPack legado (`max_version is None` o `< (1, 0)`): si `copy is False` falla fail-closed (`BufferError`);
          de otro modo retorna una copia COW aislada sin promover jamás SHM a `writeable=True`.
        """
        if copy is True:
            isolated = np.array(self, copy=True)
            return isolated.__dlpack__(stream=stream, max_version=max_version)
        if max_version is not None and tuple(max_version) >= (1, 0):
            lease_state = getattr(self, "_lease_state", None)
            shm = getattr(self, "_shm_owner", None)
            slot_offset = getattr(self, "_slot_offset", None)
            payload_bytes = getattr(self, "_payload_bytes", None)
            bus = getattr(self, "_bus_owner", None)
            slab_id = getattr(self, "_slab_id", None)
            slot = getattr(self, "_leased_slot", None)
            if (
                lease_state is not None
                and shm is not None
                and slot_offset is not None
                and payload_bytes is not None
                and bus is not None
                and slab_id is not None
                and slot is not None
            ):
                lock = lease_state["lock"]
                with lock:
                    if lease_state.get("released", False):
                        raise RuntimeError("PMTP fail-closed: cannot export DLPack after SHM lease was released")
                    lease_state["active_pins"] += 1

                bus_ref = weakref.ref(bus)
                pin_state = {"released": False}

                def _release_dlpack_pin() -> None:
                    if pin_state["released"]:
                        return
                    pin_state["released"] = True
                    do_release = False
                    with lock:
                        if lease_state["active_pins"] > 0:
                            lease_state["active_pins"] -= 1
                        if (
                            lease_state["active_pins"] == 0
                            and lease_state.get("release_requested", False)
                            and not lease_state.get("released", False)
                        ):
                            lease_state["released"] = True
                            do_release = True
                    if do_release:
                        b = bus_ref()
                        if b is not None:
                            try:
                                b.release_reader_lease(slab_id, slot)
                            except (OSError, BufferError, KeyError, ValueError, RuntimeError) as _cleanup_exc:
                                logger.debug("PMTP release/teardown ignored: %s", _cleanup_exc)

                buf = shm.buf
                if buf is None:
                    _release_dlpack_pin()
                    raise BufferError("PMTP fail-closed: underlying SharedMemory buffer is closed")
                ro_mv = buf[slot_offset : slot_offset + payload_bytes].toreadonly()
                pinned_view = np.frombuffer(ro_mv, dtype=self.dtype).reshape(self.shape).view(_PinnedDlpackView)
                pinned_view.flags.writeable = False
                pinned_view._shm_keepalive = shm
                fin = weakref.finalize(pinned_view, _release_dlpack_pin)
                try:
                    return np.ndarray.__dlpack__(
                        pinned_view,
                        stream=stream,
                        max_version=max_version,
                        dl_device=dl_device,
                        copy=copy,
                    )
                except Exception:
                    fin.detach()
                    _release_dlpack_pin()
                    raise

            ro_view = self.view(np.ndarray)
            ro_view.flags.writeable = False
            return ro_view.__dlpack__(stream=stream, max_version=max_version, dl_device=dl_device, copy=copy)
        if copy is False:
            raise BufferError("PMTP fail-closed: DLPack <1.0 cannot export zero-copy read-only buffer without max_version=(1, 0)")
        isolated = np.array(self, copy=True)
        return isolated.__dlpack__(stream=stream)

    def __dlpack_device__(self) -> Tuple[int, int]:
        """Dispositivo DLPack CPU: (kDLCPU=1, device_id=0)."""
        base_np = np.asarray(self)
        if hasattr(base_np, "__dlpack_device__"):
            return base_np.__dlpack_device__()
        return (1, 0)


class PmtpShmBus:
    """
    Bus de Memoria Compartida PMTP v1.2 con Doble Buffer, Lock Cross-Process OS + Seqlock,
    Permisos 0600 Explícitos, Zeroización Determinista al Cerrar y Autenticación MAC (SipHash-2-4 64-bit).

    Garantías y Límites Explícitos:
    - Zero-copy intra-host: vistas NumPy y DLPack read-only sobre RAM física sin serialización 1D.
    - Exclusión mutua multiproceso: lock POSIX (`fcntl.flock`) / Win32 (`msvcrt.locking`) + revalidación de generación.
    - Integridad autenticada: permisos POSIX 0600 y etiqueta MAC SipHash-2-4 (offset 56..64) sobre cabecera inmutable [0..48) + payload; `state_and_readers` [48..56) queda excluido para el conteo de lectores.
    - Zeroización Determinista: limpieza explícita de memoria física a 0x00 antes de unlink/close (solo por el proceso propietario).
    """
    HEADER_SIZE = HEADER_COMPACT_SIZE
    IMMUTABLE_META_BYTES = 48
    STATE_AND_READERS_OFFSET = 48
    MAC_OFFSET = 56

    def __init__(
        self,
        prefix: str = "pmtp",
        max_slabs: int = 64,
        max_dim: int = 8192,
        lease_timeout_ms: int = 30000,
        auth_key: Optional[bytes] = None,
        backend: str = "auto",
        lease_ttl_seconds: float = 30.0,
        mac_mode: str = "siphash24",
        require_auth_key: bool = False,
    ):
        self.prefix = prefix
        self.max_slabs = max_slabs
        self.max_dim = max_dim
        self.lease_timeout_ms = lease_timeout_ms
        self.lease_ttl_seconds = float(lease_ttl_seconds)
        self.backend = backend
        self._instance_nonce: str = secrets.token_hex(4)
        self.slabs: Dict[int, Dict[str, Any]] = {}
        self._next_slab_seq: int = 1
        self._local_lock = threading.RLock()
        self._slab_locks: Dict[int, threading.RLock] = {}
        self._seen_generations: Dict[Tuple[str, int], int] = {}
        self._slab_gen_hwm: Dict[int, int] = {}
        self._slab_section_epoch: Dict[int, int] = {}
        self._active_local_lease_slots: Dict[Tuple[int, int, int], list] = {}

        if auth_key is not None:
            key_raw = bytes(auth_key)
        else:
            env_secret = os.environ.get("PMTP_SHM_KEY")
            if env_secret:
                key_raw = env_secret.encode("utf-8")
            elif require_auth_key:
                raise ValueError("PMTP_SHM_KEY or explicit auth_key is required when require_auth_key=True")
            else:
                key_raw = os.urandom(32)
                logger.warning(
                    "PMTP_SHM_KEY no definida; usando clave efímera CSPRNG intra-proceso (incompatible con lectores multi-proceso)."
                )
        self._auth_key: bytes = derive_pmtp_key16(key_raw)
        self._auth_key_32: bytes = hashlib.blake2s(b"PMTP_BLAKE2S_32:" + key_raw, digest_size=32).digest()
        if mac_mode not in ("siphash24", "blake2s64"):
            raise ValueError(f"Unsupported mac_mode: {mac_mode!r}")
        self.mac_mode = mac_mode

        # Subsistema de métricas
        self._metrics = PmtpMetricsCollector(self)

        # Watchdog TTL daemon thread
        self._watchdog_stop = threading.Event()
        self._watchdog_thread = threading.Thread(
            target=self._watchdog_loop,
            name="pmtp-watchdog-ttl",
            daemon=True,
        )
        self._watchdog_thread.start()

    # Crash-safe fixed-slot binary reader lease table inside lock_fd [64..2112)
    LEASE_TABLE_OFFSET: int = 64
    LEASE_SLOT_BYTES: int = 32
    LEASE_MAX_SLOTS: int = 64
    LEASE_TABLE_TOTAL_BYTES: int = 64 * 32  # 2048 bytes -> file size 2112 bytes
    LEASE_SLOT_MAGIC_MASK: int = 0x504D5400

    @staticmethod
    def _darwin_pid_stat_and_token(pid: int) -> Optional[Tuple[str, int]]:
        """
        macOS/Darwin fallback (no `/proc`): queries `/bin/ps` (`LC_ALL=C`, `TZ=UTC`, `shell=False`)
        for process state and creation timestamp `lstart`, returning `(stat_code, token_64bit)` or
        `None` if the process is no longer present. Token is deterministic within UTC and always > 0.
        """
        import subprocess

        try:
            r = subprocess.run(
                ["/bin/ps", "-p", str(int(pid)), "-o", "stat=,lstart="],
                capture_output=True,
                text=True,
                timeout=2.0,
                env={"LC_ALL": "C", "TZ": "UTC", "PATH": "/bin:/usr/bin"},
                check=False,
            )
            if r.returncode != 0:
                return None
            line = (r.stdout or "").strip()
            if not line:
                return None
            parts = line.split(None, 1)
            if len(parts) != 2:
                return None
            stat_code, lstart_str = parts[0].strip(), parts[1].strip()
            if not lstart_str:
                return None
            tok = int.from_bytes(hashlib.blake2b(lstart_str.encode("ascii", errors="ignore"), digest_size=8).digest(), "big")
            tok = (tok & 0xFFFFFFFFFFFFFFFF) | 1
            return stat_code, tok
        except Exception:
            return None

    @staticmethod
    def _get_pid_creation_token(pid: Optional[int] = None) -> int:
        """
        Extracts OS-kernel process creation timestamp token (Win32 FILETIME 100ns ticks via
        GetProcessTimes, Linux /proc/<pid>/stat field 22 starttime, or macOS/Darwin `/bin/ps`
        `lstart` in UTC) to eliminate PID-reuse ABA. Returns 0 if unavailable or process gone.
        """
        target_pid = os.getpid() if pid is None else int(pid)
        if isinstance(pid, bool) or target_pid <= 0:
            return 0
        if os.name == "nt":
            try:
                import ctypes
                from ctypes import wintypes

                kernel32 = ctypes.windll.kernel32
                PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
                h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, target_pid)
                if not h:
                    return 0
                try:
                    c_ft = wintypes.FILETIME()
                    e_ft = wintypes.FILETIME()
                    k_ft = wintypes.FILETIME()
                    u_ft = wintypes.FILETIME()
                    if not kernel32.GetProcessTimes(
                        h, ctypes.byref(c_ft), ctypes.byref(e_ft), ctypes.byref(k_ft), ctypes.byref(u_ft)
                    ):
                        return 0
                    return ((int(c_ft.dwHighDateTime) & 0xFFFFFFFF) << 32) | (int(c_ft.dwLowDateTime) & 0xFFFFFFFF)
                finally:
                    kernel32.CloseHandle(h)
            except Exception:
                return 0
        proc_stat = f"/proc/{target_pid}/stat"
        if os.path.exists(proc_stat):
            try:
                with open(proc_stat, "rb") as fp:
                    raw = fp.read(1024)
                rparen = raw.rfind(b")")
                if rparen != -1:
                    fields = raw[rparen + 2 :].split()
                    # field 22 in /proc/pid/stat is index 19 after "(comm) "
                    if len(fields) > 19:
                        return int(fields[19]) & 0xFFFFFFFFFFFFFFFF
            except Exception:
                return 0
        if sys.platform == "darwin":
            info = PmtpShmBus._darwin_pid_stat_and_token(target_pid)
            return info[1] if info is not None else 0
        return 0

    @classmethod
    def _is_pid_identity_alive(cls, pid: int, expected_create_token: int = 0) -> bool:
        """
        Single-handle TOCTOU-free OS kernel liveness + CreationTime probe:
        - Windows: opens ONE handle (`SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION`), checks
          `WaitForSingleObject(h, 0) == WAIT_TIMEOUT` (defeating `STILL_ACTIVE == 259` exit-code
          spoofing!) AND verifies `GetProcessTimes` `CreationTime == expected_create_token` on the
          exact same `_EPROCESS` handle (defeating Win32 aggressive PID recycling!).
        - Linux/POSIX: checks `/proc/<pid>/stat` state != 'Z' (zombie) + `starttime` match + `os.kill(pid, 0)`.
        """
        if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
            return False
        if os.name == "nt":
            try:
                import ctypes
                from ctypes import wintypes

                kernel32 = ctypes.windll.kernel32
                SYNCHRONIZE = 0x00100000
                PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
                WAIT_OBJECT_0 = 0x00000000
                WAIT_TIMEOUT = 0x00000102
                STILL_ACTIVE = 259

                has_sync = True
                h = kernel32.OpenProcess(SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
                if not h:
                    err = ctypes.GetLastError()
                    if err == 5:
                        has_sync = False
                        h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
                        if not h:
                            # Foreign high-privilege live process exists; if token mismatch matters, only alive if token==0
                            return expected_create_token == 0
                    else:
                        return False
                try:
                    c_ft = wintypes.FILETIME()
                    e_ft = wintypes.FILETIME()
                    k_ft = wintypes.FILETIME()
                    u_ft = wintypes.FILETIME()
                    got_times = bool(
                        kernel32.GetProcessTimes(
                            h, ctypes.byref(c_ft), ctypes.byref(e_ft), ctypes.byref(k_ft), ctypes.byref(u_ft)
                        )
                    )
                    if expected_create_token > 0 and got_times:
                        actual_tok = ((int(c_ft.dwHighDateTime) & 0xFFFFFFFF) << 32) | (
                            int(c_ft.dwLowDateTime) & 0xFFFFFFFF
                        )
                        if actual_tok != int(expected_create_token):
                            # PID was recycled by Windows NT to a newer process!
                            return False
                    if has_sync:
                        wait_rc = kernel32.WaitForSingleObject(h, 0)
                        if wait_rc == WAIT_OBJECT_0:
                            return False
                        if wait_rc == WAIT_TIMEOUT:
                            return True
                    # Without SYNCHRONIZE (ERROR_ACCESS_DENIED), ExitTime > 0 defeats STILL_ACTIVE==259 spoofing.
                    if got_times:
                        exit_tok = ((int(e_ft.dwHighDateTime) & 0xFFFFFFFF) << 32) | (
                            int(e_ft.dwLowDateTime) & 0xFFFFFFFF
                        )
                        return exit_tok == 0
                    code = ctypes.c_ulong(0)
                    if not kernel32.GetExitCodeProcess(h, ctypes.byref(code)):
                        return True
                    return code.value == STILL_ACTIVE
                finally:
                    kernel32.CloseHandle(h)
            except Exception:
                return True

        proc_stat = f"/proc/{int(pid)}/stat"
        if os.path.exists(proc_stat):
            try:
                with open(proc_stat, "rb") as fp:
                    raw = fp.read(1024)
                rparen = raw.rfind(b")")
                if rparen != -1:
                    fields = raw[rparen + 2 :].split()
                    if fields and fields[0] in (b"Z", b"X", b"x"):
                        return False
                    if expected_create_token > 0 and len(fields) > 19:
                        actual_tok = int(fields[19]) & 0xFFFFFFFFFFFFFFFF
                        if actual_tok != int(expected_create_token):
                            return False
            except FileNotFoundError:
                return False
            except Exception:
                pass
        elif sys.platform == "darwin":
            info = cls._darwin_pid_stat_and_token(int(pid))
            if info is None:
                return False
            stat_code, actual_tok = info
            if stat_code[:1] in ("Z", "X"):
                return False
            if expected_create_token > 0 and actual_tok != int(expected_create_token):
                return False
        try:
            os.kill(int(pid), 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return expected_create_token == 0
        except OSError:
            return True

    @classmethod
    def _is_pid_alive(cls, pid: int) -> bool:
        """Cross-platform fail-closed PID liveness probe (immune to Win32 exit-code 259 spoofing)."""
        return cls._is_pid_identity_alive(pid, expected_create_token=0)

    @staticmethod
    def _read_lock_owner_identity(lock_path: str) -> Tuple[Optional[int], int]:
        """Reads `(owner_pid, create_token)` recorded at byte offset [1..63] of a PMTP lock file."""
        try:
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
            fd = os.open(lock_path, flags)
            try:
                raw = os.read(fd, 64)
            finally:
                os.close(fd)
            if len(raw) <= 1:
                return None, 0
            txt = raw[1:64].split(b"\x00", 1)[0].decode("ascii", errors="ignore").strip()
            if not txt:
                return None, 0
            first_line = txt.splitlines()[0].strip()
            if ":" in first_line:
                p_s, t_s = first_line.split(":", 1)
                if p_s.isdigit():
                    pid_val = int(p_s)
                    tok_val = int(t_s) if t_s.isdigit() else 0
                    return (pid_val if pid_val > 0 else None), tok_val
            if first_line.isdigit():
                val = int(first_line)
                return (val if val > 0 else None), 0
            return None, 0
        except OSError:
            return None, 0

    @classmethod
    def _read_lock_owner_pid(cls, lock_path: str) -> Optional[int]:
        """Reads optional ASCII PID recorded at byte offset >= 1 in a PMTP lock file (byte 0 is lock sentinel)."""
        pid_val, _ = cls._read_lock_owner_identity(lock_path)
        return pid_val

    @classmethod
    def _open_lock_fd(cls, shm_name: str, write_owner_pid: bool = False) -> Tuple[int, str]:
        """
        Abre/crea el archivo lock dedicado:
          - Byte [0..1): sentinel de lock cross-process (msvcrt.locking / fcntl.flock).
          - Bytes [1..64): identidad del proceso creador `<pid>:<create_token>\\n` padded con 0x00.
          - Bytes [64..2112): tabla binaria crash-safe de 64 slots x 32B con CRC32 para reader leases.
        """
        uid_tag = f"_{os.getuid()}" if hasattr(os, "getuid") else ""
        lock_dir = os.path.join(tempfile.gettempdir(), f"pmtp_shm_locks{uid_tag}")
        os.makedirs(lock_dir, mode=0o700, exist_ok=True)
        if os.name != "nt":
            st_dir = os.lstat(lock_dir)
            if stat.S_ISLNK(st_dir.st_mode) or not stat.S_ISDIR(st_dir.st_mode):
                raise PermissionError(f"PMTP lock_dir inseguro (symlink/no-dir): {lock_dir}")
            if hasattr(os, "getuid") and st_dir.st_uid != os.getuid():
                raise PermissionError(f"PMTP lock_dir owner mismatch: {lock_dir}")
            if (st_dir.st_mode & 0o077) != 0:
                os.chmod(lock_dir, 0o700)
        safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in shm_name)[:120]
        lock_path = os.path.join(lock_dir, f"{safe_name}.lock")
        open_flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        fd = os.open(lock_path, open_flags, 0o600)
        if os.name != "nt":
            st_f = os.fstat(fd)
            if not stat.S_ISREG(st_f.st_mode) or (hasattr(os, "getuid") and st_f.st_uid != os.getuid()):
                os.close(fd)
                raise PermissionError(f"PMTP lock file inseguro/owner mismatch: {lock_path}")
            if (st_f.st_mode & 0o077) != 0:
                os.fchmod(fd, 0o600)
        total_file_size = cls.LEASE_TABLE_OFFSET + cls.LEASE_TABLE_TOTAL_BYTES
        try:
            cur_sz = os.fstat(fd).st_size
            if cur_sz == 0:
                os.write(fd, b"\x00" * total_file_size)
            elif cur_sz < total_file_size:
                os.lseek(fd, cur_sz, os.SEEK_SET)
                os.write(fd, b"\x00" * (total_file_size - cur_sz))
            if write_owner_pid:
                my_pid = os.getpid()
                my_tok = cls._get_pid_creation_token(my_pid)
                raw_id = f"{my_pid}:{my_tok}\n".encode("ascii")[:62]
                header_63 = raw_id.ljust(63, b"\x00")
                os.lseek(fd, 1, os.SEEK_SET)
                # Zeroize owner block + all 64 lease slots on fresh owner allocation
                os.write(fd, header_63 + (b"\x00" * cls.LEASE_TABLE_TOTAL_BYTES))
        except OSError:
            pass
        return fd, lock_path

    @classmethod
    def _pack_lease_record(cls, pid: int, create_token: int, acquired_ns: int, shm_slot: int) -> bytes:
        import zlib
        slot_magic = cls.LEASE_SLOT_MAGIC_MASK | (int(shm_slot) & 0x1)
        body_28 = struct.pack(
            "<QQQI",
            int(pid) & 0xFFFFFFFFFFFFFFFF,
            int(create_token) & 0xFFFFFFFFFFFFFFFF,
            int(acquired_ns) & 0xFFFFFFFFFFFFFFFF,
            slot_magic & 0xFFFFFFFF,
        )
        crc = zlib.crc32(body_28) & 0xFFFFFFFF
        return body_28 + struct.pack("<I", crc)

    @classmethod
    def _unpack_lease_record(cls, raw_32: bytes) -> Tuple[str, int, int, int, int]:
        """Returns `(status, pid, create_token, acquired_ns, shm_slot)` where status in {'EMPTY','VALID','CORRUPT'}."""
        import zlib
        if len(raw_32) != 32 or raw_32 == (b"\x00" * 32):
            return "EMPTY", 0, 0, 0, 0
        pid, create_tok, acq_ns, slot_magic, crc = struct.unpack("<QQQII", raw_32)
        expected_crc = zlib.crc32(raw_32[:28]) & 0xFFFFFFFF
        if crc != expected_crc or (slot_magic & 0xFFFFFFFE) != cls.LEASE_SLOT_MAGIC_MASK or pid == 0:
            return "CORRUPT", int(pid), int(create_tok), int(acq_ns), int(slot_magic & 0x1)
        return "VALID", int(pid), int(create_tok), int(acq_ns), int(slot_magic & 0x1)

    def _register_reader_lease_locked(self, slab_id: int, shm_slot: int) -> int:
        """Writes a 32-byte CRC32-authenticated reader lease entry under `_slab_guard`. Returns table slot index or -1."""
        info = self.slabs.get(slab_id)
        fd = info.get("lock_fd") if info is not None else None
        if fd is None:
            return -1
        try:
            os.lseek(fd, self.LEASE_TABLE_OFFSET, os.SEEK_SET)
            table_bytes = os.read(fd, self.LEASE_TABLE_TOTAL_BYTES)
            if len(table_bytes) < self.LEASE_TABLE_TOTAL_BYTES:
                table_bytes = table_bytes.ljust(self.LEASE_TABLE_TOTAL_BYTES, b"\x00")
            chosen_idx = -1
            for idx in range(self.LEASE_MAX_SLOTS):
                rec = table_bytes[idx * 32 : (idx + 1) * 32]
                st, r_pid, r_tok, _, _ = self._unpack_lease_record(rec)
                if st in ("EMPTY", "CORRUPT") or not self._is_pid_identity_alive(r_pid, r_tok):
                    chosen_idx = idx
                    break
            if chosen_idx < 0:
                return -1
            my_pid = os.getpid()
            my_tok = self._get_pid_creation_token(my_pid)
            packed = self._pack_lease_record(my_pid, my_tok, time.time_ns(), shm_slot)
            os.lseek(fd, self.LEASE_TABLE_OFFSET + chosen_idx * 32, os.SEEK_SET)
            os.write(fd, packed)
            key = (int(slab_id), int(shm_slot), my_pid)
            with self._local_lock:
                self._active_local_lease_slots.setdefault(key, []).append(chosen_idx)
            return chosen_idx
        except OSError:
            return -1

    def _unregister_reader_lease_locked(self, slab_id: int, shm_slot: int) -> None:
        """Clears one matching 32-byte reader lease slot owned by `os.getpid()` under `_slab_guard`."""
        info = self.slabs.get(slab_id)
        fd = info.get("lock_fd") if info is not None else None
        if fd is None:
            return
        my_pid = os.getpid()
        key = (int(slab_id), int(shm_slot), my_pid)
        hinted_idx = None
        with self._local_lock:
            stack = self._active_local_lease_slots.get(key)
            if stack:
                hinted_idx = stack.pop()
                if not stack:
                    self._active_local_lease_slots.pop(key, None)
        try:
            if hinted_idx is not None and 0 <= hinted_idx < self.LEASE_MAX_SLOTS:
                os.lseek(fd, self.LEASE_TABLE_OFFSET + hinted_idx * 32, os.SEEK_SET)
                rec = os.read(fd, 32)
                st, r_pid, _, _, r_slot = self._unpack_lease_record(rec)
                if st == "VALID" and r_pid == my_pid and r_slot == int(shm_slot):
                    os.lseek(fd, self.LEASE_TABLE_OFFSET + hinted_idx * 32, os.SEEK_SET)
                    os.write(fd, b"\x00" * 32)
                    return
            os.lseek(fd, self.LEASE_TABLE_OFFSET, os.SEEK_SET)
            table_bytes = os.read(fd, self.LEASE_TABLE_TOTAL_BYTES)
            for idx in range(min(self.LEASE_MAX_SLOTS, len(table_bytes) // 32)):
                rec = table_bytes[idx * 32 : (idx + 1) * 32]
                st, r_pid, _, _, r_slot = self._unpack_lease_record(rec)
                if st == "VALID" and r_pid == my_pid and r_slot == int(shm_slot):
                    os.lseek(fd, self.LEASE_TABLE_OFFSET + idx * 32, os.SEEK_SET)
                    os.write(fd, b"\x00" * 32)
                    return
        except OSError:
            pass

    def _reconcile_dead_reader_leases_locked(self, slab_id: int) -> int:
        """
        Reaps dead or torn reader leases for `slab_id` while caller holds `_slab_guard(slab_id)`.
        Decrements `r0`/`r1` in `state_and_readers` ONLY for confirmed dead `(pid, create_token)`
        or torn CRC32 records, preserving synthetic raw-buffer unit tests untouched.
        """
        info = self.slabs.get(slab_id)
        if info is None or info.get("released", False) or info.get("quarantined", False):
            return 0
        fd = info.get("lock_fd")
        shm = info.get("shm")
        if fd is None or shm is None or getattr(shm, "buf", None) is None:
            return 0
        try:
            os.lseek(fd, self.LEASE_TABLE_OFFSET, os.SEEK_SET)
            table_bytes = os.read(fd, self.LEASE_TABLE_TOTAL_BYTES)
        except OSError:
            return 0
        if not table_bytes or table_bytes == (b"\x00" * len(table_bytes)):
            return 0

        dead_r0 = 0
        dead_r1 = 0
        corrupt_slots = 0
        live_r0 = 0
        live_r1 = 0
        slots_to_zero: list[int] = []

        n_recs = min(self.LEASE_MAX_SLOTS, len(table_bytes) // 32)
        for idx in range(n_recs):
            rec = table_bytes[idx * 32 : (idx + 1) * 32]
            st, r_pid, r_tok, _, r_slot = self._unpack_lease_record(rec)
            if st == "EMPTY":
                continue
            if st == "CORRUPT":
                corrupt_slots += 1
                slots_to_zero.append(idx)
                continue
            if not self._is_pid_identity_alive(r_pid, r_tok):
                if r_slot == 0:
                    dead_r0 += 1
                else:
                    dead_r1 += 1
                slots_to_zero.append(idx)
            else:
                if r_slot == 0:
                    live_r0 += 1
                else:
                    live_r1 += 1

        if not slots_to_zero:
            return 0

        for idx in slots_to_zero:
            try:
                os.lseek(fd, self.LEASE_TABLE_OFFSET + idx * 32, os.SEEK_SET)
                os.write(fd, b"\x00" * 32)
            except OSError:
                pass

        reaped_count = dead_r0 + dead_r1
        try:
            hdr = self.read_header(slab_id)
            control_bits = hdr.state_and_readers & ((1 << 63) | (1 << 62) | (1 << 61))
            r0 = hdr.state_and_readers & 0xFFFFFFFF
            r1 = (hdr.state_and_readers >> 32) & 0x1FFFFFFF
            new_r0 = max(0, r0 - dead_r0)
            new_r1 = max(0, r1 - dead_r1)
            # If a process died mid-write leaving a corrupt CRC32 slot after incrementing r0/r1
            if corrupt_slots > 0:
                while corrupt_slots > 0 and new_r0 > live_r0:
                    new_r0 -= 1
                    corrupt_slots -= 1
                    reaped_count += 1
                while corrupt_slots > 0 and new_r1 > live_r1:
                    new_r1 -= 1
                    corrupt_slots -= 1
                    reaped_count += 1
            if new_r0 != r0 or new_r1 != r1:
                new_sr = control_bits | (new_r1 << 32) | new_r0
                shm.buf[self.STATE_AND_READERS_OFFSET : self.STATE_AND_READERS_OFFSET + 8] = struct.pack("<Q", new_sr)
        except Exception as exc:
            logger.debug("PMTP dead-reader header reconciliation skipped: %s", exc)
        return reaped_count

    def reap_dead_reader_leases(self, slab_id: Optional[int] = None) -> int:
        """Public recovery sweep: reclaims reader leases stranded by `TerminateProcess` / `SIGKILL` (<2 ms)."""
        targets = [int(slab_id)] if slab_id is not None else list(self.slabs.keys())
        total = 0
        for sid in targets:
            if sid not in self.slabs:
                continue
            with self._slab_guard(sid):
                total += self._reconcile_dead_reader_leases_locked(sid)
        return total

    def _get_slab_lock(self, slab_id: int) -> threading.RLock:
        with self._local_lock:
            lk = self._slab_locks.get(slab_id)
            if lk is None:
                lk = threading.RLock()
                self._slab_locks[slab_id] = lk
            return lk

    @contextmanager
    def _slab_guard(self, slab_id: int, timeout_s: float = 5.0):
        """Exclusión mutua por slab (per-slab RLock) + cross-process (flock / msvcrt byte-0)."""
        slab_lock = self._get_slab_lock(slab_id)
        with slab_lock:
            with self._local_lock:
                info = self.slabs.get(slab_id)
                fd = info.get("lock_fd") if info is not None else None
            if fd is None:
                yield
                return
            locked = False
            deadline = time.monotonic() + timeout_s
            try:
                if fcntl is not None:
                    while True:
                        try:
                            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                            locked = True
                            break
                        except BlockingIOError:
                            if time.monotonic() >= deadline:
                                raise TimeoutError(f"Timeout adquiriendo flock cross-process en slab {slab_id}")
                            time.sleep(0.0005)
                elif msvcrt is not None:
                    while True:
                        try:
                            os.lseek(fd, 0, os.SEEK_SET)
                            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                            locked = True
                            break
                        except OSError:
                            if time.monotonic() >= deadline:
                                raise TimeoutError(f"Timeout adquiriendo locking Win32 en slab {slab_id}")
                            time.sleep(0.0005)
                else:
                    raise RuntimeError(
                        f"Fail-closed: sin backend de lock cross-process (fcntl/msvcrt) para slab {slab_id}"
                    )
                yield
            finally:
                if locked:
                    try:
                        if fcntl is not None:
                            fcntl.flock(fd, fcntl.LOCK_UN)
                        elif msvcrt is not None:
                            os.lseek(fd, 0, os.SEEK_SET)
                            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                    except OSError:
                        pass

    @staticmethod
    def _close_lock_fd(info: Optional[Dict[str, Any]], unlink_lock: bool = False) -> None:
        if not info:
            return
        fd = info.pop("lock_fd", None)
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        if unlink_lock:
            lp = info.get("lock_path")
            if lp and os.path.exists(lp):
                try:
                    os.unlink(lp)
                except OSError:
                    pass

    # ------------------------------------------------------------------
    # Watchdog TTL
    # ------------------------------------------------------------------

    def _watchdog_loop(self) -> None:
        """Thread daemon: ejecuta _watchdog_gc() solo si `PMTP_WATCHDOG_AUTO_REAP=1` (opt-in fail-safe)."""
        interval = max(0.5, self.lease_ttl_seconds / 4.0)
        auto_reap = os.environ.get("PMTP_WATCHDOG_AUTO_REAP", "0") == "1"
        while not self._watchdog_stop.wait(interval):
            if auto_reap:
                self._watchdog_gc()

    def _watchdog_gc(self) -> None:
        """
        Escanea todos los slabs propios activos. Solo expira un slab si:
          1) Su tiempo desde la última actividad (`last_activity_at`) supera TTL, y
          2) No tiene lectores activos en SHM (`r0 == 0 and r1 == 0`) ni es un segmento ajeno `is_attached`.
        """
        now_mono = time.monotonic()
        to_expire = []

        with self._local_lock:
            for sid, info in list(self.slabs.items()):
                if info.get("released", False) or info.get("is_attached", False) or info.get("quarantined", False):
                    continue
                last_act = info.get("last_activity_at")
                acq = info.get("acquired_at", now_mono)
                effective_ts = max(acq, last_act) if last_act is not None else acq
                age = now_mono - effective_ts
                if age > self.lease_ttl_seconds:
                    to_expire.append((sid, info, age))

        for sid, info, age in to_expire:
            size = info.get("payload_bytes", 0) * 2
            with self._slab_guard(sid):
                cur_info = self.slabs.get(sid)
                if cur_info is None or cur_info.get("released", False) or cur_info.get("is_attached", False) or cur_info.get("quarantined", False):
                    continue
                self._reconcile_dead_reader_leases_locked(sid)
                last_act = cur_info.get("last_activity_at")
                acq = cur_info.get("acquired_at", now_mono)
                effective_ts = max(acq, last_act) if last_act is not None else acq
                if (time.monotonic() - effective_ts) <= self.lease_ttl_seconds:
                    continue
                shm = cur_info.get("shm")
                try:
                    self._reconcile_dead_reader_leases_locked(sid)
                    hdr = self.read_header(sid)
                    r0 = hdr.state_and_readers & 0xFFFFFFFF
                    r1 = (hdr.state_and_readers >> 32) & 0x1FFFFFFF
                    if r0 > 0 or r1 > 0:
                        # H-02 fix: nunca destruir ni unlikear memoria con lectores activos en SHM
                        continue
                    logger.warning(
                        "PMTP Watchdog GC: slab_id=%s inactivo=%.2fs tamaño=%d bytes — expirado por TTL (%.1fs)",
                        hex(sid), age, size, self.lease_ttl_seconds,
                    )
                    cur_info["released"] = True
                    if shm is not None:
                        destroy_sr = hdr.state_and_readers | (1 << 63)
                        shm.buf[self.STATE_AND_READERS_OFFSET:self.STATE_AND_READERS_OFFSET + 8] = struct.pack("<Q", destroy_sr)
                except Exception as exc:
                    cur_info["quarantined"] = True
                    cur_info["quarantine_reason"] = str(exc)
                    logger.error(
                        "PMTP Watchdog GC: slab_id=%s puesto en QUARANTINED por error al leer cabecera (%s) — no se destruye.",
                        hex(sid), exc,
                    )
                    continue
                if shm is not None:
                    try:
                        self._zeroize_shm(shm)
                    except Exception as z_exc:
                        logger.warning("PMTP reap zeroize failed for slab_id=%s: %s", hex(sid), z_exc)
                    try:
                        self._safe_close_shm(shm)
                    except Exception as c_exc:
                        logger.warning("PMTP reap close failed for slab_id=%s: %s", hex(sid), c_exc)
                    try:
                        shm.unlink()
                    except (OSError, FileNotFoundError, KeyError, ValueError) as _cleanup_exc:
                        logger.debug("PMTP cleanup ignored: %s", _cleanup_exc)
                self._close_lock_fd(cur_info, unlink_lock=True)

    def stop_watchdog(self) -> None:
        """Detiene el thread watchdog. Llamar antes de destruir el bus si se desea shutdown limpio."""
        self._watchdog_stop.set()
        self._watchdog_thread.join(timeout=2.0)

    @property
    def metrics(self) -> "PmtpMetricsCollector":
        """Instancia del colector de métricas SHM en tiempo real."""
        return self._metrics

    # ------------------------------------------------------------------
    # MAC helpers
    # ------------------------------------------------------------------

    def _compute_mac64(self, header_48b: bytes, payload_bytes: bytes) -> bytes:
        """
        Calcula etiqueta MAC de 64 bits (8 bytes little-endian) autenticada sobre
        metadatos inmutables [0..48) + payload.
        - `siphash24` (default): bit-exacto con C++20 (`atelier_abi.hpp`) y Rust (`atelier_siphash.rs`).
        - `blake2s64`: keyed BLAKE2s (clave de 256 bits) truncado a 8 bytes.
        """
        msg = header_48b + payload_bytes
        if self.mac_mode == "blake2s64":
            return hashlib.blake2s(msg, key=self._auth_key_32, digest_size=8).digest()
        tag_u64 = siphash24_u64(self._auth_key, msg)
        return struct.pack("<Q", tag_u64)

    @staticmethod
    def _enforce_0600_permissions(shm_name: str) -> str:
        """Aplica permisos 0600 explícitos en POSIX /dev/shm (anula umask permisiva). Fail-closed."""
        if os.name == "posix" and os.path.isdir("/dev/shm"):
            clean_name = shm_name.lstrip("/")
            shm_path = os.path.join("/dev/shm", clean_name)
            if os.path.exists(shm_path):
                try:
                    os.chmod(shm_path, 0o600)
                    mode = os.stat(shm_path).st_mode & 0o777
                    if mode != 0o600:
                        raise PermissionError(f"Fail-closed: fallo al imponer permisos 0600 en {shm_path}: modo actual {oct(mode)}")
                except OSError as exc:
                    raise PermissionError(f"Fail-closed: error al aplicar chmod 0600 sobre {shm_path}") from exc
                return "0600"
            raise FileNotFoundError(f"Fail-closed: segmento SHM POSIX no encontrado en {shm_path}")
        return "0600_PRIVATE_SESSION"

    @staticmethod
    def _safe_close_shm(shm: shared_memory.SharedMemory) -> bool:
        try:
            shm.close()
            return True
        except BufferError:
            gc.collect()
            try:
                shm.close()
                return True
            except BufferError:
                logger.warning(
                    "PMTP _safe_close_shm deferred for %r due to active exported memoryview(s)",
                    getattr(shm, "name", "<unknown>"),
                )
                return False

    @staticmethod
    def _zeroize_shm(shm: shared_memory.SharedMemory) -> None:
        """Sobrescribe determinísticamente todo el segmento SHM con 0x00 antes de close/unlink. Fail-closed."""
        buf = getattr(shm, "buf", None)
        if buf is not None:
            try:
                n = len(buf)
                chunk = b"\x00" * min(65536, n)
                for off in range(0, n, len(chunk)):
                    end = min(off + len(chunk), n)
                    buf[off:end] = chunk[:end - off]
            except Exception as exc:
                raise RuntimeError("Fail-closed: fallo crítico durante zeroización determinista de SHM") from exc

    def _pack_header_with_mac(
        self,
        dtype_id: int,
        active_slot: int,
        slab_id: int,
        num_elements: int,
        timestamp_ns: int,
        scale: float,
        generation: int,
        retired_slot0: bool,
        retired_slot1: bool,
        reserved_flags: int,
        state_and_readers: int,
        payload_bytes: bytes,
    ) -> bytes:
        """Empaqueta cabecera de 64 bytes con tag MAC keyed SipHash-2-4 en bytes 56..64."""
        meta_48 = struct.pack(
            "<IHHIIQQdI??H",
            PMTP_MAGIC_NUMBER,
            PMTP_VERSION_V1,
            dtype_id,
            active_slot,
            slab_id,
            num_elements,
            timestamp_ns,
            scale,
            generation,
            retired_slot0,
            retired_slot1,
            reserved_flags,
        )
        mac_tag = self._compute_mac64(meta_48, payload_bytes)
        return meta_48 + struct.pack("<Q8s", state_and_readers, mac_tag)

    def _verify_mac_snapshot(
        self,
        shm: shared_memory.SharedMemory,
        meta_48: bytes,
        mac_tag: bytes,
        slot: int,
        payload_bytes_len: int,
        slab_id: int,
    ) -> None:
        """Verifica MAC contra el snapshot inmutable (meta_48, mac_tag) capturado al adquirir el lease."""
        slot_offset = HEADER_COMPACT_SIZE + (slot * payload_bytes_len)
        payload = bytes(shm.buf[slot_offset:slot_offset + payload_bytes_len])
        expected_mac = self._compute_mac64(meta_48, payload)
        ok = hmac.compare_digest(expected_mac, mac_tag)
        self._metrics._record_mac_event(ok)
        if not ok:
            raise PermissionError(
                f"PMTP MAC authentication failure on slab {hex(slab_id)} slot {slot}: "
                "posible inyección o corrupción de proceso co-inquilino."
            )

    def _verify_mac(self, shm: shared_memory.SharedMemory, hdr: PmtpCompactHeader, slot: int, payload_bytes_len: int) -> None:
        """Verifica en tiempo constante la integridad y autenticidad MAC del slab."""
        meta_48 = bytes(shm.buf[:self.IMMUTABLE_META_BYTES])
        self._verify_mac_snapshot(shm, meta_48, hdr.reserved, slot, payload_bytes_len, hdr.slab_id)

    def allocate_tensor_slab(
        self,
        slab_id: int,
        num_elements: int,
        dtype=np.float64,
        scale: float = 1.0
    ) -> shared_memory.SharedMemory:
        """
        Asigna un slab en memoria compartida para doble buffer inmutable con permisos 0600 y MAC.
        Tamaño total = 64 bytes (cabecera) + 2 * (num_elements * sizeof(dtype)).
        """
        if slab_id < 0 or (self.max_slabs > 0 and slab_id > self.max_slabs):
            raise ValueError(f"Fail-closed: slab_id ({slab_id}) fuera de rango válido [0, {self.max_slabs}]")
        if slab_id > 0xFFFF:
            raise ValueError(f"Fail-closed: slab_id ({slab_id}) excede el límite de 16 bits (0xFFFF)")
        with self._local_lock:
            if slab_id in self.slabs and not self.slabs[slab_id].get("released", False):
                raise ValueError(f"Fail-closed: slab_id ({slab_id}) ya se encuentra activo; libérelo antes de reasignar")
            if self.max_slabs > 0 and len(self.slabs) >= self.max_slabs and slab_id not in self.slabs:
                raise ValueError(f"Fail-closed: se ha alcanzado el límite máximo de {self.max_slabs} slabs concurrentes")
        if num_elements <= 0:
            raise ValueError(f"num_elements debe ser estrictamente positivo: {num_elements}")
        if self.max_dim > 0 and num_elements > self.max_dim:
            raise ValueError(f"Fail-closed: num_elements ({num_elements}) excede el límite máximo configurado max_dim ({self.max_dim})")

        np_dt = np.dtype(dtype)
        dtype_map = {
            np.dtype(np.float32): PmtpDType.FP32.value,
            np.dtype(np.float64): PmtpDType.FP64.value,
            np.dtype(np.float16): PmtpDType.FP16.value,
            np.dtype(np.int32): PmtpDType.INT32.value,
            np.dtype(np.int64): PmtpDType.INT64.value,
        }
        if np_dt not in dtype_map:
            raise TypeError(f"DType no soportado por ABI v1 (use float32/float64/float16/int32/int64): {dtype}")
        dtype_id = dtype_map[np_dt]

        itemsize = np_dt.itemsize
        payload_bytes = int(num_elements) * int(itemsize)
        total_nbytes = HEADER_COMPACT_SIZE + (2 * payload_bytes)
        max_slab_bytes = 512 * 1024 * 1024  # PMTP_MAX_SLAB_BYTES (512 MiB anti-DoS cap)
        if payload_bytes <= 0 or total_nbytes > max_slab_bytes:
            raise ValueError(f"Fail-closed: total_nbytes ({total_nbytes}) excede PMTP_MAX_SLAB_BYTES ({max_slab_bytes})")
        base_name = f"{self.prefix}_{self._instance_nonce}_{slab_id:04x}"
        with self._local_lock:
            cur_epoch = self._slab_section_epoch.get(int(slab_id), 0)
        name = base_name if cur_epoch == 0 else f"{base_name}_e{cur_epoch}"

        # Fail-closed contra name-squatting o aislamiento memfd_create en Linux
        use_memfd = (self.backend == "memfd") and hasattr(os, "memfd_create")
        # macOS POSIX shm_open limita el nombre a 31 bytes (con '/' inicial => <= 30 chars)
        if (not use_memfd) and sys.platform == "darwin" and len(name) > 30:
            short_tag = hashlib.blake2s(self.prefix.encode("utf-8"), digest_size=5).hexdigest()
            base_name = f"p_{short_tag}_{self._instance_nonce}_{slab_id:04x}"
            name = base_name if cur_epoch == 0 else f"{base_name}_e{cur_epoch}"
        flags = 0
        if use_memfd:
            shm = _MemfdShmAdapter(name=name, size=total_nbytes, seal_resize=True)
            perm_mode = "0600_MEMFD_SEALED" if shm.sealed else "0600_MEMFD"
            flags |= PMTP_FLAG_MEMFD_BACKED
            if shm.sealed:
                flags |= PMTP_FLAG_SEALED
        else:
            shm = None
            for rot_try in range(8):
                cand_epoch = cur_epoch + rot_try
                cand_name = base_name if cand_epoch == 0 else f"{base_name}_e{cand_epoch}"
                try:
                    shm = shared_memory.SharedMemory(name=cand_name, create=True, size=total_nbytes)
                    name = cand_name
                    if cand_epoch != cur_epoch:
                        with self._local_lock:
                            self._slab_section_epoch[int(slab_id)] = cand_epoch
                    break
                except FileExistsError as exc:
                    # Only rotate epoch if an authentic PMTP lockfile proves the previous owner PID died
                    # (Windows kernel handle retention after TerminateProcess). Otherwise fail-closed!
                    uid_tag = f"_{os.getuid()}" if hasattr(os, "getuid") else ""
                    lock_dir = os.path.join(tempfile.gettempdir(), f"pmtp_shm_locks{uid_tag}")
                    safe_cand = "".join(c if c.isalnum() or c in "-_" else "_" for c in cand_name)[:120]
                    cand_lp = os.path.join(lock_dir, f"{safe_cand}.lock")
                    owner_pid, owner_tok = self._read_lock_owner_identity(cand_lp) if os.path.exists(cand_lp) else (None, 0)
                    my_pid = os.getpid()
                    my_tok = self._get_pid_creation_token(my_pid)
                    is_dead_pmtp_owner = (
                        owner_pid is not None
                        and (
                            not self._is_pid_identity_alive(owner_pid, owner_tok)
                            or (owner_pid == my_pid and owner_tok == my_tok)
                        )
                    )
                    if not is_dead_pmtp_owner or rot_try == 7:
                        raise PermissionError(
                            f"Fail-closed: colisión de nombre SHM detectada en '{cand_name}' (posible name-squatting)"
                        ) from exc
            perm_mode = self._enforce_0600_permissions(name)

        self._zeroize_shm(shm)

        now_mono = time.monotonic()
        now_ns = time.time_ns()
        lock_fd, lock_path = self._open_lock_fd(name, write_owner_pid=True)
        self.slabs[slab_id] = {
            "shm": shm,
            "num_elements": num_elements,
            "dtype": dtype,
            "itemsize": itemsize,
            "payload_bytes": payload_bytes,
            "name": name,
            "perm_mode": perm_mode,
            "backend": "memfd" if use_memfd else "shm",
            "acquired_at": now_mono,
            "last_activity_at": None,
            "last_activity_ns": now_ns,
            "lock_fd": lock_fd,
            "lock_path": lock_path,
            "is_attached": False,
        }

        timestamp_ns = time.time_ns()
        zero_payload = b"\x00" * payload_bytes

        with self._local_lock:
            init_gen = self._slab_gen_hwm.get(int(slab_id), 0) + 1
            if init_gen >= 0xFFFFFFFF:
                raise OverflowError(
                    f"PMTP uint32 generation exhausted for slab_id {slab_id}; allocate a new slab_id"
                )
            self._slab_gen_hwm[int(slab_id)] = init_gen

        header_bytes = self._pack_header_with_mac(
            dtype_id=dtype_id,
            active_slot=0,
            slab_id=slab_id,
            num_elements=num_elements,
            timestamp_ns=timestamp_ns,
            scale=scale,
            generation=init_gen,
            retired_slot0=False,
            retired_slot1=True,
            reserved_flags=flags,
            state_and_readers=0,
            payload_bytes=zero_payload,
        )
        shm.buf[:HEADER_COMPACT_SIZE] = header_bytes
        with self._local_lock:
            self._seen_generations[(str(name), int(slab_id))] = init_gen
        return shm

    def read_header(self, slab_id: int) -> PmtpCompactHeader:
        """Lee, valida versión ABI y desempaqueta la cabecera atómica de 64 bytes."""
        info = self.slabs[slab_id]
        shm = info.get("shm")
        if info.get("released", False) or shm is None or getattr(shm, "buf", None) is None:
            raise RuntimeError(f"Slab {slab_id} ya fue liberado o cerrado en SHM")
        buf_bytes = bytes(shm.buf[:HEADER_COMPACT_SIZE])
        hdr = PmtpCompactHeader.unpack(buf_bytes, validate=True)
        validate_compact_header(hdr, HEADER_COMPACT_SIZE + 2 * info["payload_bytes"])
        return hdr

    def publish_snapshot_atomic(
        self,
        slab_id: int,
        data: np.ndarray,
        max_retries: int = 100,
        retry_delay_s: float = 0.0005
    ) -> bool:
        """
        Publica atómicamente un nuevo tensor autenticado en el buffer inactivo (T-MP15, T-MP20)
        bajo lock cross-process, liberando el lock antes de esperar si el slot destino tiene lectores.
        """
        raw_data = np.asarray(data)
        if raw_data.dtype.kind == "b" or raw_data.dtype.hasobject or raw_data.dtype.names is not None or raw_data.dtype.kind not in ("f", "i", "u"):
            raise TypeError(f"Fail-closed: publish_snapshot_atomic rejects dtype={raw_data.dtype!r}")
        if raw_data.dtype.kind == "f" and not bool(np.all(np.isfinite(raw_data))):
            raise ValueError("Fail-closed: publish_snapshot_atomic rejects non-finite float values (NaN/Inf)")
        info = self.slabs[slab_id]
        shm = info["shm"]

        for _ in range(max_retries):
            need_wait = False
            with self._slab_guard(slab_id):
                hdr = self.read_header(slab_id)
                if hdr.state_and_readers & (1 << 63):
                    return False

                # Reconcile dead readers across BOTH slots (slot 0 and slot 1) before snapshot write
                if (hdr.state_and_readers & 0x1FFFFFFFFFFFFFFF) != 0:
                    if self._reconcile_dead_reader_leases_locked(slab_id) > 0:
                        hdr = self.read_header(slab_id)

                current_active = hdr.active_slot
                target_slot = 1 - current_active

                target_readers = (hdr.state_and_readers >> 32) & 0x1FFFFFFF if target_slot == 1 else (hdr.state_and_readers & 0xFFFFFFFF)
                if target_readers > 0:
                    need_wait = True
                else:
                    slot_offset = HEADER_COMPACT_SIZE + (target_slot * info["payload_bytes"])
                    target_view = np.ndarray(
                        shape=(info["num_elements"],),
                        dtype=info["dtype"],
                        buffer=shm.buf,
                        offset=slot_offset
                    )
                    target_view[:] = data[:]
                    payload_raw = bytes(shm.buf[slot_offset:slot_offset + info["payload_bytes"]])

                    if hdr.generation >= 0xFFFFFFFF:
                        raise OverflowError(
                            f"PMTP uint32 generation exhausted on slab {slab_id}; release and reallocate"
                        )
                    new_gen = hdr.generation + 1
                    ret0 = (target_slot != 0)
                    ret1 = (target_slot != 1)
                    ts_ns = time.time_ns()

                    new_header_bytes = self._pack_header_with_mac(
                        dtype_id=hdr.dtype_id,
                        active_slot=target_slot,
                        slab_id=hdr.slab_id,
                        num_elements=hdr.num_elements,
                        timestamp_ns=ts_ns,
                        scale=hdr.scale,
                        generation=new_gen,
                        retired_slot0=ret0,
                        retired_slot1=ret1,
                        reserved_flags=hdr.reserved_flags,
                        state_and_readers=hdr.state_and_readers,
                        payload_bytes=payload_raw,
                    )
                    shm.buf[:HEADER_COMPACT_SIZE] = new_header_bytes
                    with self._local_lock:
                        if new_gen > self._slab_gen_hwm.get(int(slab_id), 0):
                            self._slab_gen_hwm[int(slab_id)] = int(new_gen)
                    info["last_activity_at"] = time.monotonic()
                    info["last_activity_ns"] = ts_ns
                    self._metrics._record_write(info["payload_bytes"])
                    return True
            if need_wait:
                time.sleep(retry_delay_s)

        return False

    def _acquire_reader_lease_with_snapshot(
        self,
        slab_id: int,
        max_retries: int = 50,
        retry_delay_s: float = 0.0003
    ) -> Tuple[int, int, bytes, bytes]:
        """Adquiere lease bajo lock cross-process y captura atómicamente (slot, gen, meta_48, mac_tag)."""
        shm = self.slabs[slab_id]["shm"]
        for _ in range(max_retries):
            need_wait = False
            with self._slab_guard(slab_id):
                hdr = self.read_header(slab_id)
                if hdr.state_and_readers & (1 << 63):
                    raise RuntimeError(f"Falla: Slab {hex(slab_id)} en proceso de destrucción (DESTROYING_BIT activo)")

                slot = hdr.active_slot
                is_retired = hdr.retired_slot1 if slot == 1 else hdr.retired_slot0
                if is_retired:
                    need_wait = True
                else:
                    inc = 1 if slot == 0 else (1 << 32)
                    new_sr = hdr.state_and_readers + inc
                    shm.buf[self.STATE_AND_READERS_OFFSET:self.STATE_AND_READERS_OFFSET + 8] = struct.pack("<Q", new_sr)
                    # Revalidación optimista tras escribir el lease
                    hdr_confirm = self.read_header(slab_id)
                    if (hdr_confirm.state_and_readers & (1 << 63)) or hdr_confirm.active_slot != slot or hdr_confirm.generation != hdr.generation:
                        shm.buf[self.STATE_AND_READERS_OFFSET:self.STATE_AND_READERS_OFFSET + 8] = struct.pack("<Q", hdr.state_and_readers)
                        need_wait = True
                    else:
                        self._register_reader_lease_locked(slab_id, slot)
                        meta_48 = bytes(shm.buf[:self.IMMUTABLE_META_BYTES])
                        mac_tag = hdr_confirm.reserved
                        self.slabs[slab_id]["last_activity_at"] = time.monotonic()
                        self.slabs[slab_id]["last_activity_ns"] = time.time_ns()
                        return slot, hdr_confirm.generation, meta_48, mac_tag
            if need_wait:
                time.sleep(retry_delay_s)

        raise TimeoutError(f"No fue posible adquirir reader lease atómico en slab {hex(slab_id)}")

    def acquire_reader_lease(
        self,
        slab_id: int,
        max_retries: int = 50,
        retry_delay_s: float = 0.0003
    ) -> Tuple[int, int]:
        """Adquiere lease bajo lock cross-process en state_and_readers con revalidación optimista de slot/gen."""
        slot, gen, _, _ = self._acquire_reader_lease_with_snapshot(
            slab_id, max_retries=max_retries, retry_delay_s=retry_delay_s
        )
        return slot, gen

    def release_reader_lease(self, slab_id: int, slot: int):
        """Libera el lease de lectura decrementando state_and_readers sin ocultar underflows."""
        if slab_id not in self.slabs:
            return
        shm = self.slabs[slab_id]["shm"]
        with self._slab_guard(slab_id):
            hdr = self.read_header(slab_id)
            control_bits = hdr.state_and_readers & ((1 << 63) | (1 << 62) | (1 << 61))
            r0 = hdr.state_and_readers & 0xFFFFFFFF
            r1 = (hdr.state_and_readers >> 32) & 0x1FFFFFFF

            if slot == 0:
                if r0 == 0:
                    logger.warning("PMTP: double/underflow release_reader_lease ignorado en slab=%s slot=0", hex(slab_id))
                    return
                r0 -= 1
            else:
                if r1 == 0:
                    logger.warning("PMTP: double/underflow release_reader_lease ignorado en slab=%s slot=1", hex(slab_id))
                    return
                r1 -= 1

            new_sr = control_bits | (r1 << 32) | r0
            shm.buf[self.STATE_AND_READERS_OFFSET:self.STATE_AND_READERS_OFFSET + 8] = struct.pack("<Q", new_sr)
            self._unregister_reader_lease_locked(slab_id, slot)
            if slab_id in self.slabs:
                self.slabs[slab_id]["last_activity_at"] = time.monotonic()
                self.slabs[slab_id]["last_activity_ns"] = time.time_ns()

    def signal_preempt_abort(self, slab_id: int) -> None:
        """Activa atómicamente PMTP_PREEMPT_ABORT_BIT (bit 61) en state_and_readers sin invalidar MAC64."""
        shm = self.slabs[slab_id]["shm"]
        with self._slab_guard(slab_id):
            sr = struct.unpack_from("<Q", shm.buf, self.STATE_AND_READERS_OFFSET)[0]
            struct.pack_into("<Q", shm.buf, self.STATE_AND_READERS_OFFSET, sr | (1 << 61))

    def signal_steer_delta(self, slab_id: int) -> None:
        """Activa atómicamente PMTP_STEER_DELTA_BIT (bit 62) en state_and_readers sin invalidar MAC64."""
        shm = self.slabs[slab_id]["shm"]
        with self._slab_guard(slab_id):
            sr = struct.unpack_from("<Q", shm.buf, self.STATE_AND_READERS_OFFSET)[0]
            struct.pack_into("<Q", shm.buf, self.STATE_AND_READERS_OFFSET, sr | (1 << 62))

    def clear_control_signals(self, slab_id: int, clear_preempt: bool = True, clear_steer: bool = True) -> None:
        """Limpia selectivamente PMTP_PREEMPT_ABORT_BIT y/o PMTP_STEER_DELTA_BIT preservando leases activos."""
        mask = 0
        if clear_preempt:
            mask |= (1 << 61)
        if clear_steer:
            mask |= (1 << 62)
        if mask == 0:
            return
        shm = self.slabs[slab_id]["shm"]
        with self._slab_guard(slab_id):
            sr = struct.unpack_from("<Q", shm.buf, self.STATE_AND_READERS_OFFSET)[0]
            struct.pack_into("<Q", shm.buf, self.STATE_AND_READERS_OFFSET, sr & (~mask & 0xFFFFFFFFFFFFFFFF))

    def poll_control_signals(self, slab_id: int) -> Tuple[bool, bool, bool]:
        """Lectura O(1) lock-free (<1 us) de (preempt_abort, steer_delta, destroying) desde L1/SHM."""
        shm = self.slabs[slab_id]["shm"]
        sr = struct.unpack_from("<Q", shm.buf, self.STATE_AND_READERS_OFFSET)[0]
        return bool(sr & (1 << 61)), bool(sr & (1 << 62)), bool(sr & (1 << 63))

    def read_snapshot_private_verified(self, slab_id: int, verify_mac: bool = True) -> Tuple[np.ndarray, int]:
        """
        Zero-serialization, copy-then-verify immutable private snapshot (NOT zero-copy on verified read:
        copies mapped slot into private heap bytes before SipHash-2-4 MAC64 verification to close post-mmap TOCTOU).
        """
        info = self.slabs[slab_id]
        shm = info["shm"]
        payload_bytes_len = info["payload_bytes"]
        slot, gen = self.acquire_reader_lease(slab_id)
        try:
            hdr_pre = self.read_header(slab_id)
            if hdr_pre.slab_id != slab_id:
                raise PermissionError(
                    f"PMTP slab_id binding violation on slab {hex(slab_id)}: header has {hex(hdr_pre.slab_id)}"
                )
            if hdr_pre.generation != gen or hdr_pre.active_slot != slot:
                raise RuntimeError(f"Concurrent slot/generation change detected on slab {slab_id}")
            slot_offset = HEADER_COMPACT_SIZE + (slot * payload_bytes_len)
            # Atomic snapshot into private immutable bytes BEFORE MAC verification (closes post-mmap TOCTOU)
            meta_48 = bytes(shm.buf[:self.IMMUTABLE_META_BYTES])
            raw_payload = bytes(shm.buf[slot_offset:slot_offset + payload_bytes_len])
            hdr_post = self.read_header(slab_id)
            if hdr_post.slab_id != slab_id:
                raise PermissionError(
                    f"PMTP TOCTOU slab_id mutation on slab {hex(slab_id)}: header has {hex(hdr_post.slab_id)}"
                )
            if hdr_post.generation != gen or hdr_post.active_slot != slot:
                raise RuntimeError(f"TOCTOU slot/generation mutation detected on slab {slab_id}")
            if verify_mac:
                expected_mac = self._compute_mac64(meta_48, raw_payload)
                ok = hmac.compare_digest(expected_mac, hdr_post.reserved)
                self._metrics._record_mac_event(ok)
                if not ok:
                    raise PermissionError(
                        f"PMTP MAC authentication failure on slab {hex(hdr_post.slab_id)} slot {slot}: "
                        "posible inyección o corrupción TOCTOU."
                    )
            shm_key = (str(info.get("name", "")), int(slab_id))
            with self._local_lock:
                prev_gen = self._seen_generations.get(shm_key, 0)
                if gen < prev_gen:
                    raise PermissionError(
                        f"PMTP generation rollback detected on slab {hex(slab_id)}: "
                        f"got {gen} < seen {prev_gen}"
                    )
                if gen > prev_gen:
                    self._seen_generations[shm_key] = gen
            arr = np.frombuffer(raw_payload, dtype=info["dtype"]).copy()
            return arr, gen
        finally:
            self.release_reader_lease(slab_id, slot)

    def read_snapshot_leased(self, slab_id: int, verify_mac: bool = True) -> Tuple[np.ndarray, int]:
        """Lectura snapshot libre de torn-reads y autenticada sobre copia privada inmutable."""
        return self.read_snapshot_private_verified(slab_id, verify_mac=verify_mac)

    @staticmethod
    def _release_lease_from_state(bus_ref, slab_id: int, slot: int, lease_state: Dict[str, Any]) -> None:
        lock = lease_state.get("lock")
        do_release = False
        if lock is not None:
            with lock:
                lease_state["release_requested"] = True
                if lease_state.get("active_pins", 0) == 0 and not lease_state.get("released", False):
                    lease_state["released"] = True
                    do_release = True
        else:
            if lease_state.get("released", False):
                return
            lease_state["released"] = True
            do_release = True
        if not do_release:
            return
        bus = bus_ref() if bus_ref is not None else None
        if bus is not None:
            try:
                bus.release_reader_lease(slab_id, slot)
            except (OSError, BufferError, KeyError, ValueError, RuntimeError) as _cleanup_exc:
                logger.debug("PMTP release/teardown ignored: %s", _cleanup_exc)

    def get_zero_copy_dlpack_tensor(self, slab_id: int, verify_mac: bool = True):
        """Soporte nativo DLPack Zero-Copy read-only bajo Lease Atómico y verificación SipHash-2-4."""
        info = self.slabs[slab_id]
        shm = info["shm"]
        slot, gen, meta_48, mac_tag = self._acquire_reader_lease_with_snapshot(slab_id)
        if verify_mac:
            try:
                self._verify_mac_snapshot(shm, meta_48, mac_tag, slot, info["payload_bytes"], slab_id)
            except Exception:
                self.release_reader_lease(slab_id, slot)
                raise

        slot_offset = HEADER_COMPACT_SIZE + (slot * info["payload_bytes"])
        raw_base = np.ndarray(
            shape=(info["num_elements"],),
            dtype=info["dtype"],
            buffer=shm.buf,
            offset=slot_offset
        )
        raw_view = raw_base.view(PmtpLeasedArray)
        raw_view.flags.writeable = False
        lease_state: Dict[str, Any] = {
            "released": False,
            "release_requested": False,
            "active_pins": 0,
            "lock": threading.Lock(),
            "meta_48": meta_48,
            "mac_tag": mac_tag,
            "mac_verified_on_exit": False,
        }
        raw_view._shm_owner = shm
        raw_view._bus_owner = self
        raw_view._slab_id = slab_id
        raw_view._leased_slot = slot
        raw_view._slot_offset = slot_offset
        raw_view._payload_bytes = info["payload_bytes"]
        raw_view._generation = gen
        raw_view._lease_released = False
        raw_view._lease_state = lease_state
        raw_view._finalize_handle = weakref.finalize(
            raw_view, PmtpShmBus._release_lease_from_state, weakref.ref(self), slab_id, slot, lease_state
        )
        return raw_view

    def release_all(self, strict: bool = False, force: bool = False, wait_ms: float = 20.0):
        """
        Zeroización determinista a 0x00, marcado de DESTROYING_BIT y unlink limpio en slabs propios.
        Adquiere `_slab_guard(sid)` por slab y comprueba lectores activos (`r0`, `r1`):
        - Sin lectores activos (o `force=True`): marca DESTROYING_BIT, zeroiza, cierra y unlinkea.
        - Con lectores activos y `strict=True`: falla fail-closed (`RuntimeError`) sin destruir el slab.
        - Con lectores activos y `strict=False` (teardown `finally:`): marca DESTROYING_BIT y libera
          solo los descriptores locales sin zeroizar memoria viva de lectores activos.
        """
        self.stop_watchdog()
        busy_slabs = []
        with self._local_lock:
            for sid, info in list(self.slabs.items()):
                is_attached = info.get("is_attached", False)
                if is_attached:
                    shm = info["shm"]
                    try:
                        self._safe_close_shm(shm)
                    except (OSError, FileNotFoundError, KeyError, ValueError) as _cleanup_exc:
                        logger.debug("PMTP cleanup ignored: %s", _cleanup_exc)
                    self._close_lock_fd(info, unlink_lock=False)
                    self.slabs.pop(sid, None)
                    continue

                with self._slab_guard(sid):
                    cur_info = self.slabs.get(sid)
                    if cur_info is None:
                        continue
                    shm = cur_info["shm"]
                    active_readers = (0, 0)
                    if not force and not cur_info.get("released", False):
                        deadline = time.perf_counter() + max(0.0, wait_ms) / 1000.0
                        while True:
                            try:
                                self._reconcile_dead_reader_leases_locked(sid)
                                hdr = self.read_header(sid)
                                r0 = hdr.state_and_readers & 0xFFFFFFFF
                                r1 = (hdr.state_and_readers >> 32) & 0x1FFFFFFF
                            except Exception:
                                r0, r1 = 0, 0
                            active_readers = (r0, r1)
                            if (r0 == 0 and r1 == 0) or time.perf_counter() >= deadline:
                                break
                            gc.collect()
                            time.sleep(0.002)

                    has_active = (active_readers[0] > 0 or active_readers[1] > 0) and not force
                    if has_active and strict:
                        busy_slabs.append((hex(sid), active_readers[0], active_readers[1]))
                        continue

                    try:
                        hdr = self.read_header(sid)
                        destroy_sr = hdr.state_and_readers | (1 << 63)
                        shm.buf[self.STATE_AND_READERS_OFFSET:self.STATE_AND_READERS_OFFSET + 8] = struct.pack("<Q", destroy_sr)
                    except (OSError, BufferError, KeyError, ValueError, RuntimeError) as _cleanup_exc:
                        logger.debug("PMTP release/teardown ignored: %s", _cleanup_exc)

                    if has_active:
                        logger.warning(
                            "PMTP release_all: slab_id=%s mantiene lectores activos %s; omitiendo zeroización/unlink para evitar corrupción",
                            hex(sid),
                            active_readers,
                        )
                    else:
                        try:
                            self._zeroize_shm(shm)
                        except (OSError, BufferError, KeyError, ValueError, RuntimeError) as _cleanup_exc:
                            logger.debug("PMTP release/teardown ignored: %s", _cleanup_exc)
                    try:
                        self._safe_close_shm(shm)
                    except (OSError, FileNotFoundError, KeyError, ValueError) as _cleanup_exc:
                        logger.debug("PMTP cleanup ignored: %s", _cleanup_exc)
                    if not has_active:
                        try:
                            shm.unlink()
                        except (OSError, FileNotFoundError, KeyError, ValueError) as _cleanup_exc:
                            logger.debug("PMTP cleanup ignored: %s", _cleanup_exc)
                    self._close_lock_fd(cur_info, unlink_lock=(not has_active))
                    self.slabs.pop(sid, None)

        if busy_slabs:
            raise RuntimeError(
                f"Fail-closed: release_all bloqueado por lectores activos en slabs {busy_slabs}"
            )

    def cleanup(self):
        """Alias de release_all para limpieza determinista con zeroización."""
        self.release_all()

    @property
    def _slabs(self) -> Dict[int, Tuple[int, Any]]:
        out: Dict[int, Tuple[int, Any]] = {}
        for sid, info in self.slabs.items():
            hdr = self.read_header(sid)
            out[sid] = (hdr.active_slot, info["shm"])
        return out

    def publish_tensor(self, vec: np.ndarray, aux_tag: int = 0) -> str:
        """Asigna o reutiliza primero un slab released=True, luego un slot libre, y publica `vec` con MAC devolviendo SLAB_ID."""
        raw = np.asarray(vec)
        if raw.dtype.kind == "b" or raw.dtype.hasobject or raw.dtype.names is not None or raw.dtype.kind not in ("f", "i", "u"):
            raise TypeError(f"Fail-closed: publish_tensor rejects non-numeric/bool/object dtype={raw.dtype!r}")
        arr = np.asarray(raw, dtype=np.float64).ravel()
        if arr.size == 0 or not bool(np.all(np.isfinite(arr))):
            raise ValueError("Fail-closed: publish_tensor requires non-empty finite numeric tensor (NaN/Inf rejected)")
        max_s = max(1, self.max_slabs)
        chosen_sid = None
        # Pass 1: reutilizar cualquier slab liberado previamente antes de asignar memoria SHM nueva
        for offset in range(max_s):
            cand = ((self._next_slab_seq + offset) % max_s) + 1
            if cand in self.slabs and self.slabs[cand].get("released", False) and not self.slabs[cand].get("quarantined", False):
                chosen_sid = cand
                self._next_slab_seq = cand
                break
        # Pass 2: buscar un slot aún no asignado
        if chosen_sid is None:
            for offset in range(max_s):
                cand = ((self._next_slab_seq + offset) % max_s) + 1
                if cand not in self.slabs:
                    chosen_sid = cand
                    self._next_slab_seq = cand
                    break
        if chosen_sid is None:
            chosen_sid = (self._next_slab_seq % max_s) + 1
            self._next_slab_seq += 1
        sid = chosen_sid
        if sid in self.slabs and self.slabs[sid]["num_elements"] == arr.size and not self.slabs[sid].get("released", False):
            ok = self.publish_snapshot_atomic(sid, arr)
            if not ok:
                raise RuntimeError(f"publish_snapshot_atomic rechazado/stale para slab {sid}")
        else:
            if sid in self.slabs:
                with self._slab_guard(sid):
                    cur_info = self.slabs.get(sid)
                    if cur_info is not None:
                        try:
                            self._reconcile_dead_reader_leases_locked(sid)
                            cur_hdr = self.read_header(sid)
                            r0 = cur_hdr.state_and_readers & 0xFFFFFFFF
                            r1 = (cur_hdr.state_and_readers >> 32) & 0x1FFFFFFF
                        except Exception:
                            cur_hdr, r0, r1 = None, 0, 0
                        if (r0 > 0 or r1 > 0) and not cur_info.get("released", False):
                            raise RuntimeError(
                                f"Reemplazo de slab {sid} rechazado: lectores activos (r0={r0}, r1={r1})"
                            )
                        if cur_hdr is not None:
                            with self._local_lock:
                                if int(cur_hdr.generation) > self._slab_gen_hwm.get(int(sid), 0):
                                    self._slab_gen_hwm[int(sid)] = int(cur_hdr.generation)
                        if cur_hdr is not None and not cur_info.get("is_attached", False):
                            try:
                                destroy_sr = cur_hdr.state_and_readers | (1 << 63)
                                cur_info["shm"].buf[self.STATE_AND_READERS_OFFSET:self.STATE_AND_READERS_OFFSET + 8] = struct.pack("<Q", destroy_sr)
                            except (OSError, BufferError, KeyError, ValueError, RuntimeError) as _cleanup_exc:
                                logger.debug("PMTP release/teardown ignored: %s", _cleanup_exc)
                old_info = self.slabs.pop(sid)
                old_shm = old_info["shm"]
                if not old_info.get("is_attached", False):
                    self._zeroize_shm(old_shm)
                try:
                    self._safe_close_shm(old_shm)
                    if not old_info.get("is_attached", False):
                        old_shm.unlink()
                except (OSError, FileNotFoundError, KeyError, ValueError) as _cleanup_exc:
                    logger.debug("PMTP cleanup ignored: %s", _cleanup_exc)
                self._close_lock_fd(old_info, unlink_lock=(not old_info.get("is_attached", False)))
            self.allocate_tensor_slab(sid, arr.size, dtype=np.float64, scale=1.0)
            ok = self.publish_snapshot_atomic(sid, arr)
            if not ok:
                raise RuntimeError(f"publish_snapshot_atomic falló tras realocar slab {sid}")
        self.slabs[sid]["released"] = False
        self.slabs[sid]["published_at_ns"] = time.time_ns()
        hdr = self.read_header(sid)
        return f"SLAB_ID_{sid}_{hdr.generation}"

    def get_connection_descriptor(self, slab_descriptor: str) -> str:
        """Devuelve un descriptor portable entre procesos `PMTP://<shm_name>/<slab_id>/<gen>`."""
        parts = str(slab_descriptor).split("_")
        sid = int(parts[2])
        gen = int(parts[3]) if len(parts) > 3 else self.read_header(sid).generation
        shm_name = self.slabs[sid]["name"]
        return f"PMTP://{shm_name}/{sid}/{gen}"

    @staticmethod
    def _open_shm_readonly_attached(shm_name: str) -> shared_memory.SharedMemory:
        """Opens existing SHM without registering for unlink in Python resource_tracker (reader-safe)."""
        try:
            return shared_memory.SharedMemory(name=shm_name, create=False, track=False)
        except TypeError:
            shm = shared_memory.SharedMemory(name=shm_name, create=False)
            if os.name == "posix":
                try:
                    from multiprocessing import resource_tracker
                    rname = getattr(shm, "_name", f"/{shm_name.lstrip('/')}")
                    resource_tracker.unregister(rname, "shared_memory")
                except (OSError, FileNotFoundError, KeyError, ValueError) as _cleanup_exc:
                    logger.debug("PMTP cleanup ignored: %s", _cleanup_exc)
            return shm

    def attach_slab(
        self,
        shm_name: str,
        slab_id: int,
        num_elements: int,
        dtype=np.float64,
        verify_mac: bool = True,
    ) -> str:
        """Adjunta un segmento SHM existente publicado por otro proceso OS (H-05 fix)."""
        import re
        if not re.fullmatch(r"[A-Za-z0-9_.\-]{1,128}", str(shm_name)):
            raise ValueError(f"Fail-closed: nombre SHM inválido para attach: {shm_name!r}")
        if self.max_dim > 0 and num_elements > self.max_dim:
            raise ValueError(f"Fail-closed: num_elements ({num_elements}) > max_dim ({self.max_dim})")
        np_dt = np.dtype(dtype)
        if np_dt.hasobject or np_dt.names is not None or np_dt.kind not in ("f", "i", "u"):
            raise ValueError(f"Fail-closed: dtype no numérico o estructurado rechazado en attach_slab: {np_dt!r}")
        if int(num_elements) <= 0:
            raise ValueError(f"Fail-closed: num_elements inválido ({num_elements})")
        payload_bytes = int(num_elements) * int(np_dt.itemsize)
        expected_total = HEADER_COMPACT_SIZE + (2 * payload_bytes)
        shm = self._open_shm_readonly_attached(shm_name)
        if len(shm.buf) < expected_total:
            self._safe_close_shm(shm)
            raise ValueError(f"Fail-closed: segmento SHM truncado ({len(shm.buf)} < {expected_total})")
        lock_fd, lock_path = self._open_lock_fd(shm_name)
        now_mono = time.monotonic()
        self.slabs[slab_id] = {
            "shm": shm,
            "num_elements": int(num_elements),
            "dtype": dtype,
            "itemsize": int(np_dt.itemsize),
            "payload_bytes": payload_bytes,
            "name": shm_name,
            "perm_mode": "0600_ATTACHED",
            "backend": "shm",
            "acquired_at": now_mono,
            "last_activity_at": now_mono,
            "last_activity_ns": time.time_ns(),
            "released": False,
            "is_attached": True,
            "lock_fd": lock_fd,
            "lock_path": lock_path,
        }
        try:
            hdr = self.read_header(slab_id)
            if verify_mac:
                self._verify_mac(shm, hdr, hdr.active_slot, payload_bytes)
        except Exception:
            self.slabs.pop(slab_id, None)
            self._close_lock_fd({"lock_fd": lock_fd, "lock_path": lock_path}, unlink_lock=False)
            self._safe_close_shm(shm)
            raise
        return f"SLAB_ID_{slab_id}_{hdr.generation}"

    def read_tensor(self, slab_descriptor: str, verify_stiefel: bool = True, verify_mac: bool = True, expected_elements: Optional[int] = None, dtype=np.float64) -> np.ndarray:
        """Lee un tensor validando epoch anti-ABA, autenticidad MAC SipHash-2-4 y norma Stiefel.
        Soporta descriptores locales `SLAB_ID_<sid>_<gen>` y multi-proceso `PMTP://<shm_name>/<sid>/<gen>`.
        """
        desc_str = str(slab_descriptor)
        if desc_str.startswith("PMTP://"):
            path = desc_str[len("PMTP://"):].split("/")
            if len(path) < 3:
                raise ValueError(f"Descriptor PMTP inválido: {desc_str}")
            shm_name, sid_s, gen_s = path[0], path[1], path[2]
            sid = int(sid_s)
            expected_gen = int(gen_s)
            if sid not in self.slabs:
                if expected_elements is None:
                    shm_probe = self._open_shm_readonly_attached(shm_name)
                    try:
                        hdr_probe = PmtpCompactHeader.unpack(bytes(shm_probe.buf[:HEADER_COMPACT_SIZE]), validate=True)
                        expected_elements = hdr_probe.num_elements
                    finally:
                        shm_probe.close()
                self.attach_slab(shm_name, sid, expected_elements, dtype=dtype, verify_mac=verify_mac)
        else:
            parts = desc_str.split("_")
            sid = int(parts[2])
            expected_gen = int(parts[3]) if len(parts) > 3 else None

        if sid not in self.slabs or self.slabs[sid].get("released", False):
            raise RuntimeError(f"Stale or released slab descriptor rejected: {slab_descriptor}")
        arr, gen = self.read_snapshot_private_verified(sid, verify_mac=verify_mac)
        if expected_gen is not None and gen != expected_gen:
            raise RuntimeError(f"ABA generation mismatch on slab {sid}: expected {expected_gen}, got {gen}")
        if verify_stiefel:
            nrm = math.sqrt(max(0.0, math.fsum(arr * arr)))
            if abs(nrm - 1.0) > 1e-6:
                raise ValueError(f"Stiefel unit sphere integrity violation on {slab_descriptor}: norm={nrm}")
        return arr

    def release_slab(self, slab_descriptor: str):
        """Retira un slab marcando DESTROYING_BIT y zeroizando por bloques sus ranuras bajo lock (fail-closed)."""
        desc_str = str(slab_descriptor)
        expected_gen: Optional[int] = None
        if desc_str.startswith("PMTP://"):
            path = desc_str[len("PMTP://"):].split("/")
            if len(path) < 3:
                raise ValueError(f"Descriptor PMTP inválido: {desc_str}")
            sid = int(path[1])
            expected_gen = int(path[2])
        else:
            parts = desc_str.split("_")
            sid = int(parts[2])
            expected_gen = int(parts[3]) if len(parts) > 3 else None

        with self._slab_guard(sid):
            info = self.slabs.get(sid)
            if info is None:
                return
            if info.get("quarantined", False):
                raise RuntimeError(f"Fail-closed: slab {hex(sid)} ya se encuentra en QUARANTINED")
            if info.get("is_attached", False):
                raise PermissionError(
                    f"Fail-closed: consumidor adjunto no puede destruir/zeroizar el slab ajeno {hex(sid)}"
                )
            if info.get("released", False):
                return
            shm = info.get("shm")
            try:
                self._reconcile_dead_reader_leases_locked(sid)
                hdr = self.read_header(sid)
                if expected_gen is not None and hdr.generation != expected_gen:
                    raise RuntimeError(
                        f"ABA generation mismatch on release_slab for slab {hex(sid)}: "
                        f"expected {expected_gen}, got {hdr.generation}"
                    )
                r0 = hdr.state_and_readers & 0xFFFFFFFF
                r1 = (hdr.state_and_readers >> 32) & 0x1FFFFFFF
                if r0 > 0 or r1 > 0:
                    raise RuntimeError(
                        f"Fail-closed: no se puede destruir slab {hex(sid)} con lectores activos (r0={r0}, r1={r1})"
                    )
                destroy_sr = hdr.state_and_readers | (1 << 63)
                shm.buf[self.STATE_AND_READERS_OFFSET:self.STATE_AND_READERS_OFFSET + 8] = struct.pack("<Q", destroy_sr)
            except RuntimeError:
                raise
            except Exception as exc:
                info["quarantined"] = True
                info["quarantine_reason"] = str(exc)
                logger.error("PMTP release_slab: slab_id=%s puesto en QUARANTINED (%s)", hex(sid), exc)
                raise RuntimeError(f"Fail-closed: slab {hex(sid)} puesto en QUARANTINED tras fallo de cabecera: {exc}") from exc

            try:
                payload_start = HEADER_COMPACT_SIZE
                payload_end = payload_start + 2 * info["payload_bytes"]
                total_payload = payload_end - payload_start
                chunk = b"\x00" * min(65536, total_payload)
                for off in range(payload_start, payload_end, len(chunk) if chunk else 1):
                    end = min(off + len(chunk), payload_end)
                    shm.buf[off:end] = chunk[:end - off]
            except Exception as exc:
                info["quarantined"] = True
                info["quarantine_reason"] = str(exc)
                logger.error("PMTP release_slab: fallo zeroizando slab_id=%s (%s) — QUARANTINED", hex(sid), exc)
                raise RuntimeError(f"Fail-closed: fallo zeroizando payload de slab {hex(sid)}: {exc}") from exc

            info["released"] = True

    def reap_expired_leases(self) -> int:
        """Recolecta y zeroiza únicamente slabs propios inactivos sin lectores activos en SHM (H-03 fix)."""
        now_ns = time.time_ns()
        timeout_ns = int(self.lease_timeout_ms * 1_000_000)
        reaped = 0
        for sid, info in list(self.slabs.items()):
            if info.get("released", False) or info.get("is_attached", False) or info.get("quarantined", False):
                continue
            with self._slab_guard(sid):
                cur_info = self.slabs.get(sid)
                if cur_info is None or cur_info.get("released", False) or cur_info.get("is_attached", False) or cur_info.get("quarantined", False):
                    continue
                self._reconcile_dead_reader_leases_locked(sid)
                last_ns = cur_info.get("last_activity_ns", cur_info.get("published_at_ns", now_ns))
                if (now_ns - last_ns) < timeout_ns:
                    continue
                shm = cur_info.get("shm")
                try:
                    self._reconcile_dead_reader_leases_locked(sid)
                    hdr = self.read_header(sid)
                    r0 = hdr.state_and_readers & 0xFFFFFFFF
                    r1 = (hdr.state_and_readers >> 32) & 0x1FFFFFFF
                    if r0 > 0 or r1 > 0:
                        continue
                    cur_info["released"] = True
                    if shm is not None:
                        destroy_sr = hdr.state_and_readers | (1 << 63)
                        shm.buf[self.STATE_AND_READERS_OFFSET:self.STATE_AND_READERS_OFFSET + 8] = struct.pack("<Q", destroy_sr)
                except Exception as exc:
                    cur_info["quarantined"] = True
                    cur_info["quarantine_reason"] = str(exc)
                    logger.error(
                        "PMTP Watchdog reap: slab_id=%s puesto en QUARANTINED por error al leer cabecera (%s) — no se destruye.",
                        hex(sid), exc,
                    )
                    continue
                if shm is not None:
                    try:
                        self._zeroize_shm(shm)
                    except Exception as z_exc:
                        logger.warning("PMTP reap zeroize failed for slab_id=%s: %s", hex(sid), z_exc)
                    try:
                        self._safe_close_shm(shm)
                    except Exception as c_exc:
                        logger.warning("PMTP reap close failed for slab_id=%s: %s", hex(sid), c_exc)
                    try:
                        shm.unlink()
                    except (OSError, FileNotFoundError, KeyError, ValueError) as _cleanup_exc:
                        logger.debug("PMTP cleanup ignored: %s", _cleanup_exc)
                self._close_lock_fd(cur_info, unlink_lock=True)
                reaped += 1
        return reaped

    def reap_orphan_posix_slabs(self, prefix: Optional[str] = None, ttl_seconds: Optional[float] = None) -> int:
        """Reaps expired POSIX /dev/shm slabs left behind after abrupt writer termination (e.g. SIGKILL)."""
        if os.name != "posix" or not os.path.isdir("/dev/shm"):
            return 0
        pfx = prefix if prefix is not None else self.prefix
        short_tag = hashlib.blake2s(pfx.encode("utf-8"), digest_size=5).hexdigest()
        name_prefixes = (f"{pfx}_", f"p_{short_tag}_")
        ttl_ns = int((ttl_seconds if ttl_seconds is not None else (self.lease_timeout_ms / 1000.0)) * 1_000_000_000)
        now_ns = time.time_ns()
        uid = os.getuid() if hasattr(os, "getuid") else None
        reaped = 0
        for fname in os.listdir("/dev/shm"):
            if not fname.startswith(name_prefixes):
                continue
            fpath = os.path.join("/dev/shm", fname)
            try:
                st = os.stat(fpath)
                if uid is not None and st.st_uid != uid:
                    continue
                if (now_ns - st.st_mtime_ns) < ttl_ns:
                    continue
                uid_tag = f"_{uid}" if uid is not None else ""
                lock_p = os.path.join(tempfile.gettempdir(), f"pmtp_shm_locks{uid_tag}", f"{fname}.lock")
                # Fail-closed liveness check: if lock file is missing or another live process holds flock, NEVER reap!
                if not os.path.exists(lock_p):
                    continue
                lock_probe_fd = None
                try:
                    import fcntl as _fcntl
                    lock_probe_fd = os.open(lock_p, os.O_RDWR)
                    _fcntl.flock(lock_probe_fd, _fcntl.LOCK_EX | _fcntl.LOCK_NB)
                except BlockingIOError:
                    if lock_probe_fd is not None:
                        os.close(lock_probe_fd)
                    continue
                except OSError:
                    if lock_probe_fd is not None:
                        os.close(lock_probe_fd)
                    continue
                owner_pid = self._read_lock_owner_pid(lock_p)
                if owner_pid is not None and owner_pid != os.getpid() and self._is_pid_alive(owner_pid):
                    try:
                        import fcntl as _fcntl
                        _fcntl.flock(lock_probe_fd, _fcntl.LOCK_UN)
                    except OSError:
                        pass
                    os.close(lock_probe_fd)
                    continue
                try:
                    shm = self._open_shm_readonly_attached(fname)
                    try:
                        if len(shm.buf) >= HEADER_COMPACT_SIZE:
                            hdr = PmtpCompactHeader.unpack(bytes(shm.buf[:HEADER_COMPACT_SIZE]), validate=False)
                            r0 = hdr.state_and_readers & 0xFFFFFFFF
                            r1 = (hdr.state_and_readers >> 32) & 0x1FFFFFFF
                            if hdr.magic == PMTP_MAGIC_NUMBER and (r0 > 0 or r1 > 0):
                                continue
                            if hdr.magic == PMTP_MAGIC_NUMBER:
                                ts_age = now_ns - int(hdr.timestamp_ns)
                                if ts_age < ttl_ns:
                                    continue
                        self._zeroize_shm(shm)
                    finally:
                        self._safe_close_shm(shm)
                    try:
                        os.unlink(fpath)
                    except FileNotFoundError:
                        pass
                    if os.path.exists(lock_p):
                        try:
                            os.unlink(lock_p)
                        except OSError:
                            pass
                    reaped += 1
                finally:
                    if lock_probe_fd is not None:
                        try:
                            import fcntl as _fcntl
                            _fcntl.flock(lock_probe_fd, _fcntl.LOCK_UN)
                        except OSError:
                            pass
                        try:
                            os.close(lock_probe_fd)
                        except OSError:
                            pass
            except OSError:
                continue
        return reaped

    def reap_orphan_win32_locks(self, prefix: Optional[str] = None, ttl_seconds: Optional[float] = None) -> int:
        """
        Reaps orphaned Windows `%TEMP%\\pmtp_shm_locks\\*.lock` files left behind after abrupt
        writer termination (`TerminateProcess` / power loss), using non-blocking byte-0 lock probe
        + `(owner_pid, CreationTime)` verification + zero-live-readers check.
        """
        if os.name != "nt" or msvcrt is None:
            return 0
        lock_dir = os.path.join(tempfile.gettempdir(), "pmtp_shm_locks")
        if not os.path.isdir(lock_dir):
            return 0
        eff_prefix = prefix if prefix is not None else self.prefix
        safe_pref = "".join(c if c.isalnum() or c in "-_" else "_" for c in eff_prefix)
        ttl_s = float(ttl_seconds) if ttl_seconds is not None else 0.0
        now_s = time.time()
        active_lock_paths = {
            os.path.abspath(info["lock_path"])
            for info in self.slabs.values()
            if info.get("lock_path")
        }
        reaped = 0
        for entry in list(os.listdir(lock_dir)):
            if not entry.endswith(".lock") or (safe_pref and not entry.startswith(safe_pref)):
                continue
            lp = os.path.abspath(os.path.join(lock_dir, entry))
            if lp in active_lock_paths:
                continue
            try:
                if ttl_s > 0.0 and (now_s - os.path.getmtime(lp)) < ttl_s:
                    continue
            except OSError:
                continue
            owner_pid, owner_tok = self._read_lock_owner_identity(lp)
            if owner_pid is None or self._is_pid_identity_alive(owner_pid, owner_tok):
                continue
            fd = None
            locked = False
            has_live_readers = False
            try:
                fd = os.open(lp, os.O_RDWR | getattr(os, "O_BINARY", 0), 0o600)
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                locked = True
                os.lseek(fd, self.LEASE_TABLE_OFFSET, os.SEEK_SET)
                tbl = os.read(fd, self.LEASE_TABLE_TOTAL_BYTES)
                for idx in range(min(self.LEASE_MAX_SLOTS, len(tbl) // 32)):
                    st, r_pid, r_tok, _, _ = self._unpack_lease_record(tbl[idx * 32 : (idx + 1) * 32])
                    if st == "VALID" and self._is_pid_identity_alive(r_pid, r_tok):
                        has_live_readers = True
                        break
            except OSError:
                has_live_readers = True
            finally:
                if fd is not None:
                    if locked:
                        try:
                            os.lseek(fd, 0, os.SEEK_SET)
                            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                        except OSError:
                            pass
                    try:
                        os.close(fd)
                    except OSError:
                        pass
            if not has_live_readers:
                try:
                    os.unlink(lp)
                    reaped += 1
                except OSError:
                    pass
        return reaped

    def clean_orphan_leases(self) -> int:
        """Public alias: reaps dead reader leases, expired SHM slabs, POSIX /dev/shm orphans, and Win32 orphan locks."""
        return (
            self.reap_dead_reader_leases()
            + self.reap_expired_leases()
            + self.reap_orphan_posix_slabs()
            + self.reap_orphan_win32_locks()
        )

    def publish_chunked_tensor(self, vec: np.ndarray, chunk_size: Optional[int] = None) -> list:
        """
        Publica un tensor asintótico (p.ej. D >= 10^6) particionado en chunks <= max_dim
        sobre múltiples slabs PmtpShmBus con MAC SipHash-2-4 y sin violar la cota fail-closed por slab.
        """
        arr = np.ascontiguousarray(np.asarray(vec, dtype=np.float64).ravel(), dtype=np.float64)
        if arr.size == 0 or not np.all(np.isfinite(arr)):
            raise ValueError("Fail-closed: vector vacío o no finito rechazado antes de chunked SHM")
        cap = int(chunk_size or (self.max_dim if self.max_dim > 0 else 65536))
        if cap <= 0 or (self.max_dim > 0 and cap > self.max_dim):
            raise ValueError(f"Fail-closed: chunk_size ({cap}) inválido frente a max_dim ({self.max_dim})")
        n_chunks = (arr.size + cap - 1) // cap
        if self.max_slabs > 0 and n_chunks > self.max_slabs:
            raise ValueError(
                f"Fail-closed: se requieren {n_chunks} chunks (> max_slabs={self.max_slabs}); aumente max_slabs o max_dim"
            )
        descriptors = []
        for off in range(0, arr.size, cap):
            descriptors.append(self.publish_tensor(arr[off : off + cap]))
        return descriptors

    def read_chunked_tensor(self, descriptors: list, verify_stiefel: bool = True, verify_mac: bool = True) -> np.ndarray:
        """Reensambla un tensor chunked verificando MAC por slab, anti-ABA y norma unitaria global."""
        if not descriptors:
            raise ValueError("Lista de descriptores vacía")
        chunks = [self.read_tensor(d, verify_stiefel=False, verify_mac=verify_mac) for d in descriptors]
        full = np.concatenate(chunks)
        if verify_stiefel:
            nrm = math.sqrt(max(0.0, math.fsum(full * full)))
            if abs(nrm - 1.0) > 1e-6:
                raise ValueError(f"Stiefel unit sphere integrity violation on chunked tensor: norm={nrm}")
        return full

    def create_asymmetric_pager(
        self,
        max_ssm_pages: int = 8,
        max_kv_pages: int = 24,
        ssm_elements: int = 1024,
        kv_block_elements: int = 1024,
    ):
        """Crea un paginador asimétrico SSM/KV respaldado por este bus SHM."""
        from .pmtp_asymmetric_paging import PmtpAsymmetricPager

        return PmtpAsymmetricPager(
            bus=self,
            max_ssm_pages=max_ssm_pages,
            max_kv_pages=max_kv_pages,
            ssm_elements=ssm_elements,
            kv_block_elements=kv_block_elements,
        )

    def export_atelier_slab(
        self,
        slab_id: int,
        D: int,
        k: int,
        isometry_error: float = 0.0,
        latency_us: float = 0.0,
    ) -> bytes:
        """Exporta un slab de PmtpShmBus al formato canonico 64B `AtelierSlabHeader` (C++20/Rust) firmado."""
        from .pmtp_types import pack_atelier_slab

        arr, _hdr = self.read_snapshot_leased(slab_id, verify_mac=True)
        arr_f64 = np.ascontiguousarray(arr, dtype=np.float64)
        if arr_f64.size != D * k:
            raise ValueError(f"Dimension mismatch on slab {slab_id}: {arr_f64.size} != {D * k}")
        return pack_atelier_slab(
            arr_f64.tobytes(),
            D=D,
            k=k,
            auth_key16=self._auth_key,
            isometry_error=isometry_error,
            latency_us=latency_us,
        )

    def import_atelier_slab(self, raw_slab: bytes):
        """Verifica `AtelierSlabHeader` + SipHash-2-4 MAC64 e ingesta el tensor FP64 en PmtpShmBus."""
        from .pmtp_types import verify_atelier_slab_mac64, HEADER_COMPACT_SIZE

        ok, hdr = verify_atelier_slab_mac64(raw_slab, self._auth_key)
        if not ok:
            raise ValueError("AtelierSlabHeader MAC64 or ABI validation failed (fail-closed)")
        arr = np.frombuffer(raw_slab[HEADER_COMPACT_SIZE:], dtype=np.float64).copy()
        desc = self.publish_tensor(arr)
        return desc, hdr
