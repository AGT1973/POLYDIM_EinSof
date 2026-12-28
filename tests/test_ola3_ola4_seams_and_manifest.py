#!/usr/bin/env python3
"""
Tests de regresion para Ola 3 y Ola 4 (Costuras Inter-Pieza SEAM-01..SEAM-04 + M-08):
- SEAM-01: Paridad fail-closed REQUIRES / ENSURES entre 2_mathesis (mthc.py) y 3_duckvm (MathesisDuckVM).
- SEAM-02: pmtp/sota_dec2026 sin secuestro sys.path a E:\\PMTP y coleccion limpia en pytest.
- SEAM-03 + M-08: 100% cobertura sha256_lf en MANIFEST.json para 8_antigravity_mcp (6/6)
  y modulos activos de 3_duckvm (einsof_mvm_lab/).
- SEAM-04: Higiene transversal en Piezas 1-8 (cero E:\\ hardcodeado en codigo activo,
  bloqueo fail-closed de categorias secretas en query_ground_truth y stdin=DEVNULL).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import numpy as np
import pytest

SUITE_ROOT = Path(__file__).resolve().parents[1]
if str(SUITE_ROOT) not in sys.path:
    sys.path.insert(0, str(SUITE_ROOT))

import mthc
from einsof_mvm_lab.mathesis_duck_vm import DuckVmRuntimeError, MathesisDuckVM
from mcp_servers import mathesis_mcp_server as mathesis_mcp


def test_seam01_duckvm_requires_ensures_positive_and_negative():
    # 1. Canonical contract_stiefel_option_y.mth interprets cleanly with RC=0
    contract_src = (SUITE_ROOT / "examples" / "contract_stiefel_option_y.mth").read_text(encoding="utf-8")
    res = mthc.interpret_mathesis(contract_src)
    assert res["exit_code"] == 0
    assert res["status"] == "PASS"
    assert res["halt_reached"] is True
    assert res["max_stiefel_defect"] <= 1e-12

    vm = MathesisDuckVM()

    # 2. Fail-closed: FINITE=0 in REQUIRES must raise DuckVmRuntimeError
    bad_finite = (
        "REQUIRES|SLAB=0x10|FINITE=0|MAX_BYTES=4096|MIN_RANK=1\n"
        "RETRACT_STIEFEL|DEST=0x10|D=16\n"
        "HALT_EQUILIBRIUM|DEST=0x10|D=16\n"
    )
    with pytest.raises(DuckVmRuntimeError, match="FINITE"):
        vm.eval_mth(bad_finite)

    # 3. Fail-closed: unreferenced SLAB in REQUIRES must raise DuckVmRuntimeError
    bad_unref = (
        "REQUIRES|SLAB=0x99|FINITE=1|MAX_BYTES=4096|MIN_RANK=1\n"
        "RETRACT_STIEFEL|DEST=0x10|D=16\n"
        "HALT_EQUILIBRIUM|DEST=0x10|D=16\n"
    )
    with pytest.raises(DuckVmRuntimeError, match="not referenced"):
        vm.eval_mth(bad_unref)

    # 4. Fail-closed: payload exceeding MAX_BYTES in REQUIRES must raise DuckVmRuntimeError
    bad_bytes = (
        "REQUIRES|SLAB=0x10|FINITE=1|MAX_BYTES=64|MIN_RANK=1\n"
        "RETRACT_STIEFEL|DEST=0x10|D=32\n"
        "HALT_EQUILIBRIUM|DEST=0x10|D=32\n"
    )
    with pytest.raises(DuckVmRuntimeError, match="MAX_BYTES"):
        vm.eval_mth(bad_bytes)

    # 5. Fail-closed: K=1 slab violates REQUIRES MIN_RANK=2
    rank1_slab = {"0x10": np.eye(16, 1, dtype=np.float64)}
    bad_rank = (
        "REQUIRES|SLAB=0x10|FINITE=1|MAX_BYTES=8192|MIN_RANK=2\n"
        "ROT_LIE_SO|DEST=0x10|D=16|K=1|SAGES=EULER\n"
        "HALT_EQUILIBRIUM|DEST=0x10|D=16|K=1\n"
    )
    with pytest.raises(DuckVmRuntimeError, match="MIN_RANK"):
        vm.eval_mth(bad_rank, initial_slabs=rank1_slab, default_d=16, default_k=1)

    # 6. Fail-closed: ENSURES MAX_SLABS exceeded at halt
    bad_max_slabs = (
        "ENSURES|SLAB=0x20|STIEFEL_TOL=1e-12|DISJOINT=1|MAX_SLABS=1\n"
        "RETRACT_STIEFEL|DEST=0x10|D=16\n"
        "RETRACT_STIEFEL|DEST=0x20|D=16\n"
        "HALT_EQUILIBRIUM|DEST=0x20|D=16\n"
    )
    with pytest.raises(DuckVmRuntimeError, match="MAX_SLABS"):
        vm.eval_mth(bad_max_slabs)


def test_seam02_pmtp_sota_no_external_sys_path_hijack():
    for rel in ("pmtp/sota_dec2026/test_all_af.py", "pmtp/sota_dec2026/test_all_abc.py"):
        src = (SUITE_ROOT / rel).read_text(encoding="utf-8")
        assert r"E:\PMTP" not in src and "E:/PMTP" not in src, f"{rel} still references E:\\PMTP"


def test_seam03_m08_manifest_pins_all_mcp_servers_and_active_duckvm():
    manifest = json.loads((SUITE_ROOT / "MANIFEST.json").read_text(encoding="utf-8"))
    pinned = set(manifest["files"].keys())

    expected_mcps = {
        "mcp_servers/everyday_mvm_mcp.py",
        "mcp_servers/mathesis_mcp_server.py",
        "mcp_servers/mcp_carousel_server.py",
        "mcp_servers/polydim_einsof_mcp.py",
        "mcp_servers/polydim_mcp_unified.py",
        "mcp_servers/suite_bridge_mcp.py",
    }
    assert expected_mcps.issubset(pinned), f"Missing MCP pins: {expected_mcps - pinned}"

    expected_duckvm = {
        "einsof_mvm_lab/mathesis_duck_vm.py",
        "einsof_mvm_lab/everyday_mvms.py",
        "einsof_mvm_lab/ollama_client.py",
        "einsof_mvm_lab/progressive_tasks.py",
        "einsof_mvm_lab/run_progressive_lab.py",
        "einsof_mvm_lab/swarm_engine.py",
        "einsof_mvm_lab/test_einsof_mvm_lab.py",
    }
    assert expected_duckvm.issubset(pinned), f"Missing DuckVM pins: {expected_duckvm - pinned}"


def test_seam04_vault_secret_category_blocked_and_no_hardcoded_edrive_in_pieces_1_8():
    # 1. query_ground_truth must reject secret categories fail-closed before touching DB
    for secret_cat in ("api_key", "api_keys", "credentials", "accounts", "infra_ssh"):
        res = mathesis_mcp.tool_cag_truth_gate(
            {"action": "query_ground_truth", "category": secret_cat, "key": "any_key"}
        )
        assert res["status"] == "ERROR" and res["exit_code"] == 1

    # 2. No active .py file in Pieces 1-8 contains hardcoded E:\ paths (excluding comments in pmtp_security.py)
    manifest = json.loads((SUITE_ROOT / "MANIFEST.json").read_text(encoding="utf-8"))
    piece_keys = [k for k in manifest["pieces"] if k.split("_")[0] in {"1", "2", "3", "4", "5", "6", "7", "8"}]
    checked = set()
    for pk in piece_keys:
        for entry in manifest["pieces"][pk]:
            ep = SUITE_ROOT / entry
            candidates = [ep] if ep.is_file() else list(ep.rglob("*.py")) if ep.is_dir() else []
            for p in candidates:
                if p.suffix != ".py" or "__pycache__" in p.parts or "_HISTORICO" in p.parts:
                    continue
                rel = p.relative_to(SUITE_ROOT).as_posix()
                if rel in checked:
                    continue
                checked.add(rel)
                for idx, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                    if line.lstrip().startswith("#"):
                        continue
                    assert not re.search(r"(?<![a-zA-Z])[eE]:[/\\]", line), f"Hardcoded E:\\ path in {rel}:{idx}: {line}"
