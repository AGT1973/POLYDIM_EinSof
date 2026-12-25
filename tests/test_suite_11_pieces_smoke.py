#!/usr/bin/env python3
"""Unified smoke test covering all 11 POLYDIM architectural pieces + ENTRY_CONTRACT + MANIFEST."""

from __future__ import annotations

import hashlib
import json
import py_compile
import re
import sys
import tempfile
from pathlib import Path

SUITE = Path(__file__).resolve().parent.parent
if str(SUITE) not in sys.path:
    sys.path.insert(0, str(SUITE))


def _sha_lf(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def test_1_einsof_present() -> None:
    assert (SUITE / "setup_einsof.py").is_file()
    assert (SUITE / "ollama_models").is_dir()
    assert (SUITE / "qlora_2027_core").is_dir()


def test_2_mathesis_contracts_and_pcc() -> None:
    import mthc

    src = (SUITE / "examples" / "contract_stiefel_option_y.mth").read_text(encoding="utf-8")
    toks = mthc.Lexer(src, "contract_stiefel_option_y.mth").tokenize()
    ast = mthc.Parser(toks, "contract_stiefel_option_y.mth").parse_program()
    info = mthc.validate_program_static_bounds(ast)
    assert len(info["contracts"]["requires"]) == 2
    assert len(info["contracts"]["ensures"]) == 1

    with tempfile.TemporaryDirectory() as td:
        mthc.emit_lean_proof_and_verify(info, src, str(Path(td) / "smoke"), verify_lean=False)
        lean_files = list(Path(td).glob("*.lean"))
        assert lean_files, "Missing generated Lean 4 PCC certificate"
        lean_txt = lean_files[0].read_text(encoding="utf-8")
        for thm in ("theorem all_requires_valid", "theorem all_ensures_valid", "theorem all_ops_satisfy_requires"):
            assert thm in lean_txt

    bad = src.replace("FINITE=1", "FINITE=0", 1)
    try:
        mthc.validate_program_static_bounds(mthc.Parser(mthc.Lexer(bad).tokenize()).parse_program())
    except ValueError:
        pass
    else:
        raise AssertionError("REQUIRES FINITE=0 must fail closed")


def test_3_duckvm_present() -> None:
    assert (SUITE / "einsof_mvm_lab" / "mathesis_duck_vm.py").is_file()
    assert (SUITE / "einsof_mvm_lab" / "everyday_mvms.py").is_file()


def test_4_pmtp_stiefel_and_sota_dec2026() -> None:
    from pmtp.pmtp_stiefel import PmtpStiefelAdapter

    a_def = PmtpStiefelAdapter(128, 16, seed=3, use_sym_res=False)
    a_sym = PmtpStiefelAdapter(128, 16, seed=3, use_sym_res=True)
    assert a_def.frob_defect < 1e-12
    assert a_sym.frob_defect < 1e-12
    assert (SUITE / "pmtp" / "sota_dec2026" / "test_all_af.py").is_file()


def test_5_6_talos_in_and_tap() -> None:
    import talos_tap
    from talos_tap import talos_ir, talos_isa_v2_gate, talos_tap_mcp  # noqa: F401

    assert (SUITE / "transducer_t2" / "schema_t2.py").is_file()
    assert talos_tap is not None


def test_7_atelier_ui_parity() -> None:
    ui = SUITE / "ui" / "atelier_co_working_studio.html"
    intro = SUITE / "introduction" / "atelier_co_working_studio.html"
    assert ui.is_file() and intro.is_file()
    assert _sha_lf(ui) == _sha_lf(intro), "Atelier HTML drifted between ui/ and introduction/"


def test_8_mcp_servers_compile() -> None:
    for fn in ("polydim_einsof_mcp.py", "mathesis_mcp_server.py", "everyday_mvm_mcp.py", "mcp_carousel_server.py"):
        fp = SUITE / "mcp_servers" / fn
        assert fp.is_file(), f"Missing MCP server: {fn}"
        py_compile.compile(str(fp), doraise=True)


def test_9_10_pgvector_and_graphrag_scripts() -> None:
    for rel in (
        "scripts/check_pgvector_graphrag_health.py",
        "tools/setup_pgvector_graphrag.py",
        "tools/kag_graphrag_latent_enricher.py",
        "tools/migrate_markdown_to_graphrag.py",
    ):
        fp = SUITE / rel
        assert fp.is_file(), f"Missing {rel}"
        py_compile.compile(str(fp), doraise=True)


def test_11_entry_contract_and_manifest_hashes() -> None:
    ec_txt = (SUITE / "ENTRY_CONTRACT.yaml").read_text(encoding="utf-8")
    pinned = re.findall(r'^\s+([\w/.\-]+):\s*"([0-9a-f]{64})"', ec_txt, re.M)
    assert pinned, "No pinned SHA-256 hashes found in ENTRY_CONTRACT.yaml"
    for rel, expected in pinned:
        actual = _sha_lf(SUITE / rel)
        assert actual == expected, f"ENTRY_CONTRACT mismatch for {rel}: {actual} != {expected}"

    manifest = json.loads((SUITE / "MANIFEST.json").read_text(encoding="utf-8"))
    assert len(manifest.get("pieces", {})) == 11
    for rel, meta in manifest.get("files", {}).items():
        actual = _sha_lf(SUITE / rel)
        assert actual == meta["sha256_lf"], f"MANIFEST mismatch for {rel}: {actual} != {meta['sha256_lf']}"


def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in tests:
        fn()
        print(f"[PASS] {fn.__name__}")
    print(f"ALL_{len(tests)}_SMOKE_CHECKS_PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
