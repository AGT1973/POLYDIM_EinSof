import sys
from pathlib import Path

SUITE_DIR = Path(__file__).resolve().parent.parent
TOOLS_DIR = SUITE_DIR / "tools"
for d in (str(SUITE_DIR), str(TOOLS_DIR)):
    if d not in sys.path:
        sys.path.insert(0, d)

import mthc_check_kit as kit  # noqa: E402


def _assert_exec_or_layout(res):
    assert res["layout_verified"] is True
    if res["runtime_verified"]:
        assert res["exit_code"] == 0


def test_h1_multi_slab_12(tmp_path):
    res = kit.check_h1_multi_slab(str(tmp_path))
    _assert_exec_or_layout(res)


def test_h2_high_dim_32768(tmp_path):
    res = kit.check_h2_high_dim(str(tmp_path))
    _assert_exec_or_layout(res)


def test_h5_static_bounds_ctrl_x(tmp_path):
    res = kit.check_h5_static_guards(str(tmp_path))
    assert len(res["rejected"]) == 4


def test_h6_large_text_relocation_46ops(tmp_path):
    res = kit.check_h6_large_text_reloc(str(tmp_path))
    assert res["code_bytes"] > 8192
    _assert_exec_or_layout(res)


def test_h11_empty_program_rejected(tmp_path):
    res = kit.check_h11_empty_program_rejected(str(tmp_path))
    assert len(res["rejected"]) == 2


def test_h12_k4_grassmann_logic_and_ctrl_x(tmp_path):
    res = kit.check_h12_k4_grassmann_logic(str(tmp_path))
    assert res["layout_verified"] is True
    if res["runtime_verified"]:
        assert res["pos_rc"] == 0
        assert res["ctrl_x_ortho_rc"] == 1
        assert res["ctrl_x_collinear_rc"] == 1


def test_h7_elf64_large_structural(tmp_path):
    res = kit.check_h7_elf64_large_structure(str(tmp_path))
    assert res["code_bytes"] > 8192
    assert len(res["phdrs"]) == 2


def test_h9_pcc_lean4_artifact(tmp_path):
    res = kit.check_h9_pcc_lean4_artifact(str(tmp_path))
    assert res["num_slabs"] >= 2
    assert res["lean_bytes"] > 100
