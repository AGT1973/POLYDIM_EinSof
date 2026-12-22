"""
pmtp_channel.py — Canal opcional con degradación observable garantizada a texto UTF-8.

Garantía de compatibilidad (verificada en tests/test_channel_fallback.py):
  * El texto SIEMPRE viaja en el mensaje. PMTP nunca lo reemplaza ni lo altera.
  * Si el receptor no soporta PMTP, recibe exactamente el mismo texto que recibiría
    sin PMTP: no se pierde nada y no cuesta nada.
  * Si el bus de memoria compartida falla (sin /dev/shm, permisos, slab corrupto, fallo MAC),
    el canal degrada a texto UTF-8 sin lanzar excepciones no capturadas, emite log estructurado
    WARN en stderr/JSON, activa la bandera PMTP_FLAG_FALLBACK_ACTIVE e incrementa métricas.
  * Auto-rearme: cuando una operación posterior vía SHM tiene éxito, PMTP_FLAG_FALLBACK_ACTIVE se limpia a False.
"""

from collections import deque
import hashlib
import hmac
import json
import math
import os
import secrets
import struct
import sys
from typing import Any, Dict, Optional, Tuple
import numpy as np

from .pmtp_procrustes import _chunked_fsum_sq


class PmtpChannel:
    def __init__(self, bus: Optional[Any] = None, enabled: bool = True, emit_warn_logs: bool = True):
        self.bus = bus
        self.enabled = enabled and bus is not None
        self.emit_warn_logs = emit_warn_logs
        self.last_degradation: Optional[str] = None
        self.fallback_active: bool = False
        self.fallback_count: int = 0
        self._fallback_auth_key: bytes = os.urandom(16)
        self._seen_nonces: deque = deque()
        self._seen_nonce_set: set = set()
        self._max_seen_nonces: int = 4096

    def _meta_auth_key(self) -> bytes:
        key = getattr(self.bus, "_auth_key", None)
        if isinstance(key, (bytes, bytearray)) and len(key) > 0:
            return bytes(key)
        return self._fallback_auth_key

    def _record_nonce(self, nonce: str) -> None:
        if nonce in self._seen_nonce_set:
            return
        if len(self._seen_nonces) >= self._max_seen_nonces:
            evicted = self._seen_nonces.popleft()
            self._seen_nonce_set.discard(evicted)
        self._seen_nonces.append(nonce)
        self._seen_nonce_set.add(nonce)

    def _compute_meta_mac(
        self,
        slab_desc: str,
        dim: int,
        norm_val: float,
        text: str = "",
        nonce: str = "",
    ) -> str:
        slab_b = str(slab_desc).encode("utf-8")
        text_hash = hashlib.sha256(str(text).encode("utf-8")).digest()
        nonce_b = str(nonce).encode("utf-8")
        payload = (
            b"PMTP-CH-V2|"
            + struct.pack("<I", len(slab_b))
            + slab_b
            + struct.pack("<Qd", int(dim), float(norm_val))
            + text_hash
            + struct.pack("<I", len(nonce_b))
            + nonce_b
        )
        return hashlib.blake2s(payload, key=self._meta_auth_key(), digest_size=16).hexdigest()

    def _record_degradation(self, phase: str, exc: Exception) -> None:
        reason = f"{phase}: {type(exc).__name__}: {exc}"
        self.last_degradation = reason
        self.fallback_active = True
        self.fallback_count += 1
        if self.emit_warn_logs:
            event = {
                "level": "WARN",
                "flag": "PMTP_FLAG_FALLBACK_ACTIVE",
                "phase": phase,
                "error_type": type(exc).__name__,
                "detail": str(exc),
                "fallback_count": self.fallback_count,
            }
            print(json.dumps(event, ensure_ascii=False), file=sys.stderr)

    def send(self, text: str, latent: Optional[np.ndarray] = None) -> Dict[str, Any]:
        """Construye el mensaje. El texto es obligatorio; el latente es un adjunto opcional."""
        if not isinstance(text, str):
            raise TypeError("text debe ser str: el canal de texto es la base obligatoria")
        msg: Dict[str, Any] = {"text": text, "pmtp": None}
        self.last_degradation = None
        if not self.enabled or latent is None:
            return msg
        try:
            vec = np.asarray(latent, dtype=np.float64).ravel()
            if vec.size == 0 or not bool(np.all(np.isfinite(vec))):
                raise ValueError("latente vacío o con NaN/Inf")
            max_abs = float(np.max(np.abs(vec)))
            if max_abs == 0.0:
                raise ValueError("latente nulo")
            scaled = vec / max_abs
            norm_scaled = math.sqrt(max(0.0, _chunked_fsum_sq(scaled)))
            nrm = max_abs * norm_scaled
            if not math.isfinite(nrm) or nrm <= 0.0:
                raise ValueError("norma latente no finita o fuera de rango FP64")
            unit = scaled / norm_scaled
            desc = self.bus.publish_tensor(unit)
            get_conn = getattr(self.bus, "get_connection_descriptor", None)
            if callable(get_conn):
                try:
                    conn_desc = get_conn(desc)
                    if isinstance(conn_desc, str) and conn_desc.startswith("PMTP://"):
                        desc = conn_desc
                except Exception:
                    pass
            nonce = secrets.token_hex(16)
            meta_mac = self._compute_meta_mac(str(desc), int(vec.size), nrm, text=text, nonce=nonce)
            msg["pmtp"] = {"slab": desc, "dim": int(vec.size), "norm": nrm, "nonce": nonce, "mac": meta_mac}
            self.fallback_active = False  # Auto-rearme tras éxito en SHM
        except Exception as exc:  # Degradación observable garantizada a UTF-8
            self._record_degradation("send", exc)
        return msg

    def receive(self, msg: Dict[str, Any], supports_pmtp: bool) -> Tuple[str, Optional[np.ndarray]]:
        """Devuelve (texto, latente|None). Un receptor sin PMTP sólo ve el texto."""
        text = msg["text"]
        self.last_degradation = None
        meta = msg.get("pmtp")
        if not supports_pmtp or not meta or self.bus is None:
            return text, None
        try:
            if not isinstance(meta, dict):
                raise ValueError("metadatos PMTP inválidos")
            norm_val = float(meta["norm"])
            if not math.isfinite(norm_val) or norm_val <= 0.0:
                raise ValueError(f"norma PMTP inválida en metadatos: {norm_val}")
            slab_desc = meta.get("slab")
            expected_dim = meta.get("dim")
            meta_mac = meta.get("mac")
            nonce = meta.get("nonce")
            if expected_dim is None or not isinstance(meta_mac, str):
                raise PermissionError("faltan dim o MAC autenticado en metadatos PMTP")
            if not isinstance(nonce, str) or not nonce or len(nonce) > 128:
                raise PermissionError("falta nonce válido anti-replay en metadatos PMTP")
            if nonce in self._seen_nonce_set:
                raise PermissionError("replay detectado: nonce PMTP ya consumido")
            expected_mac = self._compute_meta_mac(
                str(slab_desc),
                int(expected_dim),
                norm_val,
                text=text,
                nonce=nonce,
            )
            if not hmac.compare_digest(expected_mac, meta_mac):
                raise PermissionError("fallo de autenticación MAC en metadatos text/nonce/norm/dim/slab PMTP")
            unit = self.bus.read_tensor(slab_desc, verify_stiefel=True)
            if int(unit.size) != int(expected_dim):
                raise ValueError(f"dimensión divergente en slab ({unit.size} != {expected_dim})")
            out = unit * norm_val
            if not bool(np.all(np.isfinite(out))):
                raise ValueError("overflow no finito al reescalar latente en receive")
            self._record_nonce(nonce)
            self.fallback_active = False  # Auto-rearme tras lectura autenticada exitosa
            return text, out
        except Exception as exc:
            self._record_degradation("receive", exc)
            return text, None
