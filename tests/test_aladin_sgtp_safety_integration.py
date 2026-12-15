# -*- coding: utf-8 -*-
"""
Tests end-to-end de integración:
  - SGTP (StiefelTangentStreamEncoder/Decoder) + SpeculativeSafetyGate -> AladinTelepathyClient
  - everyday_mvm_mcp.tool_mvm_sgtp_safety_relay (SHM lease -> Gate 1-3 -> SGTP -> TCP BLAKE2s)
  - Verificación de resolución única pmtp -> E:\\SUITE\\pmtp sin colisión en E:\\email_AGY
"""

from __future__ import annotations

import os
import socket
import struct
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
import pytest

SUITE_ROOT = Path(__file__).resolve().parent.parent
if str(SUITE_ROOT) not in sys.path:
    sys.path.insert(0, str(SUITE_ROOT))

import pmtp
from pmtp import (
    ActionRiskClass,
    AladinTelepathyClient,
    SafetyCommitBlockedError,
    SpeculativeSafetyGate,
    StiefelTangentStreamDecoder,
    StiefelTangentStreamEncoder,
)
from pmtp.pmtp_aladin import GHOST_FORBIDDEN_KEYS, _decode_message
from mcp_servers import everyday_mvm_mcp as mvm_mcp

AUTH_KEY = b"sgtp-aladin-test-key-32-bytes!!!"[:32]
SGTP_KEY16 = b"0123456789abcdef"


def _random_stiefel(d: int, k: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    q, _ = np.linalg.qr(rng.standard_normal((d, k)))
    return np.ascontiguousarray(q, dtype=np.float64)


def _start_loopback_aladin(auth_key: bytes, expected_msgs: int) -> Tuple[int, List[Tuple[int, Dict[str, Any]]], threading.Thread]:
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)
    port = srv.getsockname()[1]
    received: List[Tuple[int, Dict[str, Any]]] = []
    seen_nonces: set[int] = set()

    def _serve() -> None:
        srv.settimeout(5.0)
        try:
            for _ in range(expected_msgs):
                conn, _addr = srv.accept()
                with conn:
                    conn.settimeout(3.0)
                    raw_len = conn.recv(4)
                    if len(raw_len) < 4:
                        continue
                    (msg_len,) = struct.unpack("<I", raw_len)
                    buf = bytearray()
                    while len(buf) < msg_len:
                        chunk = conn.recv(msg_len - len(buf))
                        if not chunk:
                            break
                        buf.extend(chunk)
                    slab_id, meta = _decode_message(auth_key, bytes(buf), seen_nonces)
                    received.append((slab_id, meta))
        finally:
            srv.close()

    t = threading.Thread(target=_serve, daemon=True)
    t.start()
    return port, received, t


def test_aladin_sgtp_and_safety_gate_loopback():
    port, received, thread = _start_loopback_aladin(AUTH_KEY, expected_msgs=2)
    client = AladinTelepathyClient(host="127.0.0.1", port=port, auth_key=AUTH_KEY)

    x0 = _random_stiefel(256, 4, seed=7)
    enc = StiefelTangentStreamEncoder(auth_key16=SGTP_KEY16)
    dec = StiefelTangentStreamDecoder(auth_key16=SGTP_KEY16)
    pkt = enc.encode(x0, force_keyframe=True)
    frame = dec.decode(pkt)
    assert frame.stiefel_defect <= 1e-14

    assert client.send_sgtp_ptr(slab_id=42, frame=frame, sgtp_packet=pkt) is True

    # Fail-closed sin aprobación humana para acción crítica
    gate = SpeculativeSafetyGate()
    try:
        with pytest.raises(SafetyCommitBlockedError):
            client.send_gated_slab_ptr(
                slab_id=43,
                action_name="dispatch_external_wire",
                state_tensor=x0,
                reference_subspace=x0,
                safety_gate=gate,
                explicit_risk=ActionRiskClass.EXTERNAL_NETWORK_SEND,
                human_approved=False,
            )

        # Con aprobación humana explícita y tensor Stiefel íntegro -> emite por TCP
        sent, verdict = client.send_gated_slab_ptr(
            slab_id=43,
            action_name="dispatch_external_wire",
            state_tensor=x0,
            reference_subspace=x0,
            safety_gate=gate,
            explicit_risk=ActionRiskClass.EXTERNAL_NETWORK_SEND,
            human_approved=True,
        )
        assert sent is True
        assert verdict.admissibility.gate2_stiefel_valid is True
    finally:
        gate.close()

    thread.join(timeout=5.0)
    assert len(received) == 2
    assert received[0][0] == 42
    assert received[0][1]["proto"] == "SGTP"
    assert received[1][0] == 43
    assert received[1][1]["proto"] == "GATED_SLAB"
    for _sid, meta in received:
        assert not (set(meta.keys()) & GHOST_FORBIDDEN_KEYS)


def test_everyday_mvm_mcp_sgtp_safety_relay_e2e(monkeypatch: pytest.MonkeyPatch):
    port, received, thread = _start_loopback_aladin(AUTH_KEY, expected_msgs=1)
    monkeypatch.setenv("PMTP_ALADIN_KEY", AUTH_KEY.decode("utf-8"))

    ing = mvm_mcp.tool_mvm_ingest_md({
        "markdown_text": "# Auditoría Financiera\nFactura de servicios cloud GPU $450 USD.",
        "mvm_id": "MVM-01",
        "mode": "duck",
        "emit_slab": True,
    })
    assert ing["status"] == "OK"
    assert ing["exit_code"] == 0
    slab_id = ing["slab_id"]
    slab_token = ing["slab_token"]

    # 1) Bloqueo fail-closed si riesgo crítico no tiene aprobación
    blocked = mvm_mcp.tool_mvm_sgtp_safety_relay({
        "slab_id_in": slab_id,
        "slab_token": slab_token,
        "action_name": "external_aladin_dispatch",
        "explicit_risk": "EXTERNAL_NETWORK_SEND",
        "human_approved": False,
        "aladin_relay": True,
        "aladin_host": "127.0.0.1",
        "aladin_port": port,
    })
    assert blocked["status"] == "BLOCKED"
    assert blocked["exit_code"] == 1

    # 2) Aprobado -> SGTP I-frame + entrega TCP autenticada a ALADIN
    relayed = mvm_mcp.tool_mvm_sgtp_safety_relay({
        "slab_id_in": slab_id,
        "slab_token": slab_token,
        "action_name": "external_aladin_dispatch",
        "explicit_risk": "EXTERNAL_NETWORK_SEND",
        "human_approved": True,
        "use_sgtp": True,
        "aladin_relay": True,
        "aladin_host": "127.0.0.1",
        "aladin_port": port,
    })
    assert relayed["status"] == "OK"
    assert relayed["exit_code"] == 0
    assert relayed["inter_mvm_tokens"] == 0
    assert relayed["sgtp"]["stiefel_defect"] <= 1e-14
    assert relayed["aladin_sent"] is True

    thread.join(timeout=5.0)
    assert len(received) == 1
    assert received[0][0] == slab_id
    assert received[0][1]["proto"] == "SGTP"


def test_email_agy_pmtp_no_shadow_collision():
    agy_dir = Path(r"E:\email_AGY")
    if not agy_dir.exists():
        pytest.skip("E:\\email_AGY no presente")
    r = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import pmtp, pmtp.pmtp_shm_bus as s; "
                "assert 'SUITE' in pmtp.__file__ and 'SUITE' in s.__file__, (pmtp.__file__, s.__file__); "
                "b = s.PmtpShmBus(prefix='pmtp_t', max_slabs=2, auth_key=b'k'*16); "
                "print('OK')"
            ),
        ],
        cwd=str(agy_dir),
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, f"stderr={r.stderr}\nstdout={r.stdout}"
    assert "OK" in r.stdout
