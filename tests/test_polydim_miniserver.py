# -*- coding: utf-8 -*-
"""
Silicon & Adversarial Tests for `polydim-server` (`polydim.miniserver`)
=======================================================================
Validates:
  1. Hardware RAM/VRAM tier classification + NaN/Inf/negative adversarial hounds.
  2. Real Stiefel S^{D-1} & St(k,D) silicon readiness check (dynamic defect <= 1e-15).
  3. Port guard (privileged <1024 rejection + occupied socket detection) & disk guard.
  4. `polydim-server init` (`mac-mini`, `mini-server`, `backup-aladin`) service & manifest generation.
  5. `polydim-server backup-aladin --check-only` & CLI exit codes.
"""

from __future__ import annotations

import json
import socket
from pathlib import Path

import pytest

from polydim.miniserver import (
    _resolve_safe_hf_dest,
    check_disk_headroom,
    classify_hardware_tier,
    download_hf_artifacts,
    generate_service_definitions,
    is_port_available,
    main as miniserver_main,
    run_backup_aladin,
    verify_stiefel_silicon_readiness,
)
from polydim.tensor import Tensor


def test_hardware_tier_classification_and_adversarial_bounds():
    assert classify_hardware_tier(8.0, 0.0) == "LITE_8GB"
    assert classify_hardware_tier(16.0, 0.0) == "MAC_MINI_16GB"
    assert classify_hardware_tier(64.0, 0.0) == "HEAVY_32GB_PLUS"
    # 8 GB host RAM + 16 GB discrete GPU VRAM promotes to HEAVY_32GB_PLUS
    assert classify_hardware_tier(8.0, 16.0) == "HEAVY_32GB_PLUS"

    for bad_ram in (0.0, -8.0, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            classify_hardware_tier(bad_ram, 0.0)

    for bad_vram in (-1.0, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            classify_hardware_tier(16.0, bad_vram)


def test_stiefel_silicon_readiness_and_invalid_dims():
    res = verify_stiefel_silicon_readiness(d=128, k=4)
    assert res["passed"] is True
    assert res["sphere_norm_err"] <= 1e-14
    assert res["stiefel_defect_fro"] <= 1e-15

    # Adversarial hound: k > d must be rejected
    with pytest.raises(ValueError):
        verify_stiefel_silicon_readiness(d=8, k=16)


def test_port_and_disk_adversarial_guards(tmp_path: Path):
    # Privileged ports (<1024) and out-of-range ports must raise ValueError
    for bad_port in (80, 443, 0, -5, 70000):
        with pytest.raises(ValueError):
            is_port_available("127.0.0.1", bad_port)

    # Occupied port must be detected cleanly without crashing
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen(1)
        bound_port = sock.getsockname()[1]
        assert is_port_available("127.0.0.1", bound_port) is False

    # Impossible disk space requirement (10^9 GB) must fail check and block download
    disk_fail = check_disk_headroom(tmp_path, required_gb=1e9)
    assert disk_fail["sufficient"] is False
    with pytest.raises(RuntimeError, match="Insufficient disk space"):
        download_hf_artifacts("Polydim-Einsof/test-model", tmp_path / "out", min_free_gb=1e9, dry_run=True)

    # Invalid repo_id format must raise ValueError
    for bad_repo in ("", "no_slash_repo", " Polydim/leading-space"):
        with pytest.raises(ValueError):
            download_hf_artifacts(bad_repo, tmp_path / "out", min_free_gb=0.01, dry_run=True)


@pytest.mark.slow
def test_init_and_backup_aladin_cli_workflows(tmp_path: Path, capsys):
    # 1. Generate launchd + systemd service definitions (loopback 127.0.0.1 by default; 0.0.0.0 only with lan=True)
    svcs = generate_service_definitions(tmp_path / "cfg", ollama_port=11434, gateway_port=11435)
    assert Path(svcs["macos_launchd_plist"]).exists()
    assert Path(svcs["linux_systemd_user_unit"]).exists()
    plist_default = Path(svcs["macos_launchd_plist"]).read_text(encoding="utf-8")
    assert "127.0.0.1:11434" in plist_default
    assert "0.0.0.0:11434" not in plist_default

    svcs_lan = generate_service_definitions(tmp_path / "cfg_lan", ollama_port=11434, gateway_port=11435, lan=True)
    lan_plist = Path(svcs_lan["macos_launchd_plist"]).read_text(encoding="utf-8")
    assert "127.0.0.1:11434" in lan_plist
    assert "0.0.0.0:11434" not in lan_plist
    assert "<string>--lan</string>" in lan_plist

    # 2. CLI `init --role backup-aladin --with-hf --dry-run`
    rc_init = miniserver_main([
        "init",
        "--role", "backup-aladin",
        "--config-dir", str(tmp_path / "init_cfg"),
        "--with-hf",
        "--dry-run",
    ])
    assert rc_init == 0
    out_init = json.loads(capsys.readouterr().out)
    assert out_init["status"] == "DRY_RUN_OK"
    assert out_init["silicon_stiefel"]["passed"] is True
    assert out_init["hf_artifacts"]["status"] == "DRY_RUN_READY"

    # 3. `backup-aladin` manifest persistence against unreachable primary host -> failover_recommended_now=True
    rc_bak, manifest = run_backup_aladin(
        primary_host="127.0.0.254",
        local_ollama_url="http://127.0.0.1:65431",
        gateway_port=59435,
        config_dir=tmp_path / "bak_cfg",
        check_only=False,
    )
    assert rc_bak == 0
    assert manifest["failover_recommended_now"] is True
    assert (tmp_path / "bak_cfg" / "backup_aladin_manifest.json").exists()


def test_miniserver_and_tensor_redteam_hardening(tmp_path: Path, monkeypatch):
    # 1. Path traversal, ADS, Windows reserved devices, and bad repo_id must fail closed
    for bad_repo in ("../evil/model", "org/../evil", "org/model/extra", "org/model;rm"):
        with pytest.raises(ValueError):
            download_hf_artifacts(bad_repo, tmp_path / "out", min_free_gb=0.01, dry_run=True)

    for bad_fname in ("../secret.txt", "a/../../etc/passwd", "/abs/path.gguf", "CON.gguf", "sub/NUL.txt", "file:ads", "back\\slash.gguf"):
        with pytest.raises(ValueError):
            _resolve_safe_hf_dest(tmp_path / "hf_safe", bad_fname)

    ok_dest = _resolve_safe_hf_dest(tmp_path / "hf_safe", "weights/model-00001.safetensors")
    assert ok_dest.name == "model-00001.safetensors"

    # 2. LAN bind without API key must fail closed
    monkeypatch.delenv("POLYDIM_GATEWAY_API_KEY", raising=False)
    rc_lan = miniserver_main(["serve", "--lan", "--port", "59436"])
    assert rc_lan == 1

    # 3. Tensor.randn(seed=...) must NOT mutate global NumPy RNG state, and bad shapes/dtypes fail closed
    import numpy as np
    np.random.seed(12345)
    expected_next = np.random.randn(4)
    np.random.seed(12345)
    t_a = Tensor.randn(32, 2, seed=999)
    actual_next = np.random.randn(4)
    t_b = Tensor.randn(32, 2, seed=999)
    assert np.allclose(expected_next, actual_next)
    assert np.allclose(t_a.numpy(), t_b.numpy())

    for bad_arg in (0, -3, True):
        with pytest.raises(ValueError):
            Tensor.randn(bad_arg, 1)
        with pytest.raises(ValueError):
            Tensor.ones(4, bad_arg)

    with pytest.raises(ValueError):
        Tensor(np.array([1.0 + 2.0j]))
    with pytest.raises(ValueError):
        Tensor(np.array([], dtype=np.float64))

    # Extreme scale norm & sphere projection without overflow
    t_huge = Tensor(np.full((64,), 1e200, dtype=np.float64))
    assert np.isfinite(t_huge.norm())
    assert t_huge.project_sphere().is_unit_norm(tol=1e-14)
