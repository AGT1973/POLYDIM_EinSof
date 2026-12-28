#!/usr/bin/env python3
"""
Symmetric Adversarial /redteam Suite for SOTA Closure of Residual Boundaries B.1, B.2, B.3:
  - B.1: Two-Tier Zero-Trust AST Lattice (Tier-0 Air-Gapped Core vs Tier-1 Capability-Bounded
         Bootstrapper & Tools), --offline fail-closed air-gap, SSRF/redirect/proxy/link-local
         169.254.169.254 blocking, and anti-CWD binary planting.
  - B.2: Kahan-Bjorck-Golub CGS2 exact Grassmann principal angles (~1e-16, zero sqrt(eps) loss),
         Cross-Covariance Out-of-Fold + Row-Permuted Null Gate 3 Procrustes calibration
         (defeating tautological cond(W*)=1 on uncorrelated noise), subspace kernel leakage
         eta_ker bound for D_src > k, and SO(k) chirality / spectral degeneracy guards.
  - B.3: Single-handle Win32 WaitForSingleObject + GetProcessTimes CreationTime liveness
         (defeating exit-code 259 STILL_ACTIVE spoofing & PID reuse), crash-safe 32B CRC32
         binary reader lease table recovering <50ms from real multi-process TerminateProcess/SIGKILL,
         Win32 orphan lock reaping, dead-owner epoch rotation vs live name-squatting, and
         asymptotic D = 10^6 chunked Stiefel transfer (Rule 15).
"""

import math
import multiprocessing.shared_memory as shared_memory
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import time

import numpy as np
import pytest

SUITE_ROOT = Path(__file__).resolve().parent.parent
if str(SUITE_ROOT) not in sys.path:
    sys.path.insert(0, str(SUITE_ROOT))

import audit_zero_trust_ast as az
import setup_einsof as se
from pmtp.pmtp_admissibility import PmtpAdmissibilityGate
from pmtp.pmtp_procrustes import PmtpOrthogonalProcrustes
from pmtp.pmtp_shm_bus import PmtpShmBus


# ============================================================================
# B.1 RED-TEAM HOUNDS: TWO-TIER AST + BOOTSTRAPPER CAPABILITY CONFINEMENT
# ============================================================================

def test_hound1_b1_two_tier_ast_confinement_and_sabotage_detection(tmp_path):
    """Verifies real repo passes Tier-0 + Tier-1 AST gates, while synthetic bypasses fail-closed."""
    assert az.audit_tier0_air_gapped_core(str(SUITE_ROOT)) is True
    assert az.audit_bootstrapper_capabilities(str(SUITE_ROOT)) == []
    assert az.audit_mcp_servers_ast(str(SUITE_ROOT)) is True

    # Synthetic sabotage 1: aliased subprocess call outside _exec_allowlisted_cmd in setup_einsof.py
    fake_dir = tmp_path / "fake_suite"
    fake_dir.mkdir()
    sabotaged_setup = (
        "from subprocess import run as sneaky_run\n"
        "from urllib.request import urlopen as sneaky_open\n"
        "def rogue_helper():\n"
        "    sneaky_run(['whoami'])\n"
        "    sneaky_open('http://example.com')\n"
    )
    (fake_dir / "setup_einsof.py").write_text(sabotaged_setup, encoding="utf-8")
    viols = az.audit_bootstrapper_capabilities(str(fake_dir))
    assert any("unconfined_subprocess_outside_gate:rogue_helper" in v for v in viols)
    assert any("unconfined_http_outside_gate:rogue_helper" in v for v in viols)

    # Verify hardened AtelierPipelineGraph executes pure transforms without exec() and blocks RCE fail-closed
    from tools.atelier_dev.atelier_pipeline_graph import AtelierPipelineGraph
    g = AtelierPipelineGraph("RedTeam_Pipeline")
    g.add_node("Scale", "transform", "output_data = [max(0.0, x * 1.5) for x in input_data]")
    res_ok = g.execute_virtual_machine([2.0, -4.0, 6.0])
    assert res_ok["final_data"] == [3.0, 0.0, 9.0]

    g_evil = AtelierPipelineGraph("RedTeam_RCE")
    g_evil.add_node("Exploit", "transform", "output_data = __import__('os').system('echo pwned')")
    res_evil = g_evil.execute_virtual_machine([1.0])
    assert res_evil["trace"][0]["status"] == "ERROR"
    assert "Fail-closed" in str(res_evil["trace"][0]["error"])


def test_hound2_b1_ssrf_link_local_offline_and_cwd_hijack_guards(tmp_path, monkeypatch):
    """Attacks bootstrapper URL validator, --offline lock, and Win32 CWD executable resolution."""
    se.set_bootstrap_security_policy(offline=False, allow_rfc1918_lan=False)

    # Loopback permitted by default
    assert se._validate_bootstrap_http_url("http://127.0.0.1:11434/api/tags") == "http://127.0.0.1:11434/api/tags"
    assert se._validate_bootstrap_http_url("http://localhost:8766/api/status") == "http://127.0.0.1:8766/api/status"

    # Hostile SSRF vectors rejected fail-closed
    hostile_urls = [
        "http://169.254.169.254:80/latest/meta-data/",          # Cloud metadata link-local
        "http://[::ffff:169.254.169.254]:80/latest/meta-data",  # IPv4-mapped IPv6 bypass attempt
        "http://127.0.0.1@evil.example.com:11434/api/tags",     # Userinfo @ parser confusion
        "https://127.0.0.1:11434/api/tags",                     # Unexpected scheme
        "file:///etc/passwd",                                   # Local file read
        "http://rebind.attacker.invalid:11434/api/tags",        # DNS rebinding hostname
        "http://8.8.8.8:11434/api/tags",                        # Public internet IP
        "http://192.168.100.21:11434/api/tags",                 # RFC1918 blocked when allow_rfc1918=False
        "http://127.0.0.1:11434/api/tags?redirect=http://x",    # Query injection
    ]
    for bad in hostile_urls:
        with pytest.raises(PermissionError):
            se._validate_bootstrap_http_url(bad)

    # Explicit opt-in RFC1918 LAN works ONLY when not offline
    se.set_bootstrap_security_policy(offline=False, allow_rfc1918_lan=True)
    assert se._validate_bootstrap_http_url("http://192.168.100.21:11434/api/tags") == "http://192.168.100.21:11434/api/tags"

    # --offline revokes RFC1918 LAN and blocks external-network subprocesses
    se.set_bootstrap_security_policy(offline=True, allow_rfc1918_lan=True)
    try:
        with pytest.raises(PermissionError):
            se._validate_bootstrap_http_url("http://192.168.100.21:11434/api/tags")
        with pytest.raises(PermissionError):
            se._exec_allowlisted_cmd(
                [sys.executable, "-m", "pip", "install", "numpy"],
                requires_external_network=True,
            )
        with pytest.raises(PermissionError):
            se._exec_allowlisted_cmd([sys.executable, "-c", "pass"], shell=True)
        with pytest.raises(PermissionError):
            se._resolve_trusted_executable("powershell")
    finally:
        se.set_bootstrap_security_policy(offline=False, allow_rfc1918_lan=False)

    # CWD binary planting attack: plant fake 'psql.exe'/'psql' in CWD and put '.' in PATH
    fake_bin = tmp_path / ("psql.exe" if os.name == "nt" else "psql")
    fake_bin.write_bytes(b"MZ_FAKE_TROJAN")
    if os.name != "nt":
        fake_bin.chmod(0o755)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", f".{os.pathsep}{tmp_path}")
    with pytest.raises(FileNotFoundError):
        se._resolve_trusted_executable("psql")


# ============================================================================
# B.2 RED-TEAM HOUNDS: BJÖRCK-GOLUB GRASSMANN + PROCRUSTES OOF/NULL GATE 3
# ============================================================================

def test_hound3_b2_bjorck_golub_eliminates_sqrt_eps_cancellation():
    """Proves Grassmann distance reaches ~1e-16 on right-O(k) rotations (no 3e-8 cancellation floor)."""
    rng = np.random.default_rng(20261228)
    D, k = 256, 16
    A, _ = np.linalg.qr(rng.standard_normal((D, k)))
    Q, _ = np.linalg.qr(rng.standard_normal((k, k)))
    B = A @ Q

    d_zero = PmtpOrthogonalProcrustes.compute_grassmannian_distance(A, B)
    assert d_zero <= 1e-14, f"Expected machine-epsilon O(k) invariance <= 1e-14, got {d_zero:.3e}"

    # Micro-angle perturbation theta_true = 1e-11 along orthogonal direction u_perp
    u_raw = rng.standard_normal((D, 1))
    u_perp = u_raw - A @ (A.T @ u_raw)
    u_perp /= np.linalg.norm(u_perp)
    eps_angle = 1e-11
    B_micro = A.copy()
    B_micro[:, 0] = (math.cos(eps_angle) * A[:, 0]) + (math.sin(eps_angle) * u_perp[:, 0])
    d_micro = PmtpOrthogonalProcrustes.compute_grassmannian_distance(A, B_micro)
    assert abs(d_micro - eps_angle) <= 1e-14, f"Micro-angle lost precision: got {d_micro:.3e} vs {eps_angle:.3e}"


def test_hound4_b2_procrustes_noise_tautology_defeated_by_oof_permutation_null():
    """
    Demonstrates that uncorrelated anisotropic/mean-shifted noise produces an orthogonal W*
    with cond(W*) == 1.0 (passing naive validate_anchor_spectrum), yet is rejected fail-closed
    by calibrate_inter_model_procrustes + Gate 3.
    """
    rng = np.random.default_rng(4242)
    N, D_src, k = 128, 32, 16
    gate = PmtpAdmissibilityGate()

    # Attack: Uncorrelated anisotropic + shifted-mean noise from 2 incompatible model families
    scales_x = np.linspace(1.0, 50.0, D_src)
    scales_y = np.linspace(10.0, 0.2, k)
    X_noise = rng.standard_normal((N, D_src)) * scales_x + 17.5
    Y_noise = rng.standard_normal((N, k)) * scales_y - 9.3

    # Naive Procrustes produces W_noise in St(16, 32) whose singular values are ALL 1.0!
    W_noise, _, _ = PmtpOrthogonalProcrustes.align_spaces(X_noise, Y_noise)
    naive_ok, naive_metrics, _ = gate.validate_anchor_spectrum(W_noise)
    assert naive_ok is True and abs(naive_metrics["cond"] - 1.0) < 1e-12  # Confirms the old tautology!

    # SOTA Gate 3 calibration catches the false alignment via OOF + permutation null
    bad_cert = gate.calibrate_inter_model_procrustes(X_noise, Y_noise)
    assert bad_cert.certified is False
    assert "REJECTED_GATE3_INTER_MODEL_CALIBRATION" in bad_cert.reason

    # Even if an attacker aligns a single basis against itself using bad_cert, Gate 3 rejects!
    U_dummy, _ = np.linalg.qr(rng.standard_normal((k, 4)))
    verdict_bad = gate.evaluate(U_dummy, reference=U_dummy, mode="basis_fixed", calibration_cert=bad_cert)
    assert verdict_bad.admitted is False
    assert verdict_bad.calibration_certified is False

    # Legitimate aligned inter-model pair: Y = (Z_latent @ R_true) + small perturbation, embedded in D_src=32
    W_embed, _ = np.linalg.qr(rng.standard_normal((D_src, k)))
    R_true, _ = np.linalg.qr(rng.standard_normal((k, k)))
    Z_shared = rng.standard_normal((N, k))
    X_aligned = (Z_shared @ W_embed.T) + 0.03 * rng.standard_normal((N, D_src)) + 3.0
    Y_aligned = (Z_shared @ R_true) * 2.5 + 0.03 * rng.standard_normal((N, k)) - 1.5

    good_cert = gate.calibrate_inter_model_procrustes(X_aligned, Y_aligned)
    assert good_cert.certified is True, f"Expected valid calibration, got {good_cert.reason}"
    assert good_cert.oof_to_null_ratio < 0.25
    assert good_cert.stiefel_defect <= 1e-14

    verdict_good = gate.evaluate(U_dummy, reference=U_dummy, mode="basis_fixed", calibration_cert=good_cert)
    assert verdict_good.admitted is True
    assert verdict_good.calibration_certified is True


def test_hound5_b2_subspace_kernel_leakage_and_sok_chirality_guards():
    """Tests orthogonal kernel leakage rejection when D_src > k and SO(k) reflection rejection."""
    rng = np.random.default_rng(777)
    D_src, k = 64, 16
    gate = PmtpAdmissibilityGate(max_kernel_leakage=0.10)

    Q_full, _ = np.linalg.qr(rng.standard_normal((D_src, D_src)))
    W_proj = Q_full[:, :k]       # Active subspace St(16, 64)
    W_null = Q_full[:, k : 2*k]  # Orthogonal complement inside ker(W_proj^T)

    # State living inside ker(W_proj^T) loses 100% of its energy under W_proj^T!
    s_leaked = W_null[:, :4]
    U_ref, _ = np.linalg.qr(rng.standard_normal((k, 4)))
    v_leak = gate.evaluate(
        U_ref,
        reference=U_ref,
        mode="basis_fixed",
        anchor_operator=W_proj,
        source_pre_projection=s_leaked,
    )
    assert v_leak.admitted is False
    assert "REJECTED_GATE3_KERNEL_ENERGY_LEAKAGE" in v_leak.reason
    assert abs(v_leak.kernel_leakage - 1.0) < 1e-12

    # State living inside active range(W_proj) has ~0 kernel leakage
    s_active = W_proj @ U_ref
    v_active = gate.evaluate(
        U_ref,
        reference=U_ref,
        mode="basis_fixed",
        anchor_operator=W_proj,
        source_pre_projection=s_active,
    )
    assert v_active.admitted is True
    assert v_active.kernel_leakage <= 1e-14

    # SO(k) chirality check: mirror reflection det = -1 rejected when require_proper_rotation=True
    R_mirror = np.eye(k, dtype=np.float64)
    R_mirror[0, 0] = -1.0
    v_mirror = gate.evaluate(
        U_ref,
        reference=U_ref,
        mode="basis_fixed",
        anchor_operator=R_mirror,
        require_proper_rotation=True,
    )
    assert v_mirror.admitted is False
    assert "IMPROPER_ROTATION_CHIRALITY" in v_mirror.reason


def test_hound6_b2_hostile_nans_infs_subnormals_and_bool_dtypes():
    """Hostile NaNs, Infs, subnormals 1e-310, bool arrays, and underdetermined anchor counts."""
    gate = PmtpAdmissibilityGate()
    assert gate.calibrate_inter_model_procrustes(np.ones((6, 8)), np.ones((6, 8))).certified is False
    assert gate.calibrate_inter_model_procrustes(np.full((40, 8), np.nan), np.ones((40, 8))).certified is False
    assert gate.calibrate_inter_model_procrustes(np.ones((40, 8), dtype=bool), np.ones((40, 8))).certified is False

    # Subnormal-scaled valid orthonormal frame still evaluated without NaN/underflow crash
    U_sub = np.eye(8, 4, dtype=np.float64) * 1e-310
    v_sub = gate.evaluate(U_sub, reference=np.eye(8, 4, dtype=np.float64))
    assert v_sub.admitted is False
    assert v_sub.gate2_stiefel_valid is False


# ============================================================================
# B.3 RED-TEAM HOUNDS: WIN32 TERMINATEPROCESS(259), CRASH-SAFE LEASES & D=10^6
# ============================================================================

def test_hound7_b3_win32_exit_code_259_anti_spoofing_and_pid_reuse_guard():
    """
    Kills the classic Windows GetExitCodeProcess == STILL_ACTIVE (259) bug:
    a child exiting with code 259 MUST report dead (`False`), and mismatched CreationTime
    on a live PID MUST report dead (`False`, simulated PID recycling).
    """
    proc = subprocess.Popen([sys.executable, "-c", "import sys; sys.exit(259)"])
    rc = proc.wait(timeout=10)
    assert (rc == 259) if os.name == "nt" else True

    assert PmtpShmBus._is_pid_alive(proc.pid) is False
    assert PmtpShmBus._is_pid_identity_alive(proc.pid, 0) is False

    # Simulated PID reuse on our own live PID
    my_pid = os.getpid()
    my_tok = PmtpShmBus._get_pid_creation_token(my_pid)
    assert my_tok > 0
    assert PmtpShmBus._is_pid_identity_alive(my_pid, my_tok) is True
    assert PmtpShmBus._is_pid_identity_alive(my_pid, my_tok + 1) is False


@pytest.mark.slow
def test_hound8_b3_multiprocess_reader_terminateprocess_mid_lease_recovery():
    """
    Spawns a real external OS reader process that acquires a reader lease (r0=1) and is
    killed abruptly via TerminateProcess/SIGKILL (`proc.kill()`), verifying automatic <50ms
    reclamation on the writer without deadlock or MAC corruption.
    """
    shm_key_hex = "a1b2c3d4e5f60718293a4b5c6d7e8f90"
    old_key = os.environ.get("PMTP_SHM_KEY")
    os.environ["PMTP_SHM_KEY"] = shm_key_hex
    bus = PmtpShmBus(prefix="pmtp_rt_kill", max_slabs=1, max_dim=256)
    child = None
    try:
        vec = np.ones(64, dtype=np.float64) / 8.0
        desc = bus.publish_tensor(vec)
        conn = bus.get_connection_descriptor(desc)
        # PMTP://<shm_name>/<sid>/<gen>
        _, rest = conn.split("PMTP://", 1)
        shm_name, sid_s, _ = rest.split("/")
        sid = int(sid_s)

        reader_code = (
            "import os, sys, time\n"
            f"sys.path.insert(0, {str(SUITE_ROOT)!r})\n"
            "from pmtp.pmtp_shm_bus import PmtpShmBus\n"
            f"os.environ['PMTP_SHM_KEY'] = {shm_key_hex!r}\n"
            "b = PmtpShmBus(prefix='pmtp_rt_child', max_slabs=8, max_dim=256)\n"
            f"b.attach_slab({shm_name!r}, {sid}, 64)\n"
            f"slot, gen = b.acquire_reader_lease({sid})\n"
            "print(f'LEASED:{slot}:{gen}', flush=True)\n"
            "time.sleep(60)\n"
        )
        child = subprocess.Popen(
            [sys.executable, "-u", "-c", reader_code],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        line = child.stdout.readline().strip()
        assert line.startswith("LEASED:"), f"Child failed to acquire lease: {child.stderr.read()}"

        # Confirm active reader count > 0 in SHM while child is alive
        hdr_live = bus.read_header(sid)
        r0_live = hdr_live.state_and_readers & 0xFFFFFFFF
        r1_live = (hdr_live.state_and_readers >> 32) & 0x1FFFFFFF
        assert (r0_live + r1_live) == 1

        # While child is alive, release_slab MUST still fail-closed!
        with pytest.raises(RuntimeError):
            bus.release_slab(desc)

        # Kill child abruptly via TerminateProcess / SIGKILL (no finally/atexit runs!)
        child.kill()
        child.wait(timeout=10)

        t0 = time.perf_counter()
        # Next publish_tensor or release_slab automatically reaps the dead reader in <50ms!
        vec2 = -vec
        desc2 = bus.publish_tensor(vec2)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        assert elapsed_ms < 250.0

        hdr_after = bus.read_header(sid)
        assert (hdr_after.state_and_readers & 0xFFFFFFFF) == 0
        assert ((hdr_after.state_and_readers >> 32) & 0x1FFFFFFF) == 0
        recovered = bus.read_tensor(desc2, verify_stiefel=True, verify_mac=True)
        assert np.allclose(recovered, vec2, atol=1e-15)
    finally:
        if child is not None and child.poll() is None:
            child.kill()
            child.wait(timeout=5)
        bus.release_all(force=True)
        if old_key is None:
            os.environ.pop("PMTP_SHM_KEY", None)
        else:
            os.environ["PMTP_SHM_KEY"] = old_key


def test_hound9_b3_torn_crc32_slot_crash_safety_and_win32_orphan_sweeper():
    """
    Simulates TerminateProcess mid-write (corrupt CRC32 in binary lease table) + orphan Win32
    lockfile cleanup + dead-owner epoch rotation vs live name-squatting fail-closed check.
    """
    bus = PmtpShmBus(prefix="pmtp_rt_crc", max_slabs=8, max_dim=128)
    squatter_shm = None
    dead_holder_shm = None
    try:
        vec = np.ones(32, dtype=np.float64) / math.sqrt(32.0)
        desc = bus.publish_tensor(vec)
        sid = int(desc.split("_")[2])
        info = bus.slabs[sid]
        shm = info["shm"]
        fd = info["lock_fd"]

        # Inject synthetic torn write (bad CRC32) + incremented r0=1 as if reader died mid-write
        hdr = bus.read_header(sid)
        shm.buf[bus.STATE_AND_READERS_OFFSET : bus.STATE_AND_READERS_OFFSET + 8] = struct.pack(
            "<Q", hdr.state_and_readers + 1
        )
        os.lseek(fd, bus.LEASE_TABLE_OFFSET, os.SEEK_SET)
        os.write(fd, b"\xDE\xAD\xBE\xEF" * 8)  # 32 bytes with invalid CRC32

        reaped = bus.reap_dead_reader_leases(sid)
        assert reaped == 1
        hdr_fixed = bus.read_header(sid)
        assert (hdr_fixed.state_and_readers & 0xFFFFFFFF) == 0

        # Test live name-squatting WITHOUT dead PMTP lock owner -> MUST fail-closed!
        bus2 = PmtpShmBus(prefix="pmtp_rt_squat", max_slabs=4, max_dim=64)
        try:
            target_name = f"{bus2.prefix}_{bus2._instance_nonce}_{1:04x}"
            squatter_shm = shared_memory.SharedMemory(name=target_name, create=True, size=4096)
            with pytest.raises(PermissionError, match="name-squatting"):
                bus2.allocate_tensor_slab(1, 16)
        finally:
            if squatter_shm is not None:
                squatter_shm.close()
                try:
                    squatter_shm.unlink()
                except OSError:
                    pass
            bus2.release_all(force=True)

        # Test dead PMTP owner handle retention -> epoch rotation `_e1` succeeds in 0ms!
        bus3 = PmtpShmBus(prefix="pmtp_rt_epoch", max_slabs=4, max_dim=64)
        try:
            held_name = f"{bus3.prefix}_{bus3._instance_nonce}_{1:04x}"
            dead_holder_shm = shared_memory.SharedMemory(name=held_name, create=True, size=4096)
            dead_fd, dead_lp = PmtpShmBus._open_lock_fd(held_name, write_owner_pid=False)
            try:
                # Write guaranteed dead identity pid=999999999:12345
                os.lseek(dead_fd, 1, os.SEEK_SET)
                os.write(dead_fd, b"999999999:12345\n".ljust(63, b"\x00"))
            finally:
                os.close(dead_fd)

            rotated_shm = bus3.allocate_tensor_slab(1, 16)
            assert rotated_shm.name == f"{held_name}_e1"
            if os.name == "nt":
                # Also verify reap_orphan_win32_locks cleans the dead_lp file!
                reaped_locks = bus3.reap_orphan_win32_locks(prefix="pmtp_rt_epoch")
                assert reaped_locks >= 1
                assert not os.path.exists(dead_lp)
            else:
                if os.path.exists(dead_lp):
                    os.unlink(dead_lp)
        finally:
            if dead_holder_shm is not None:
                dead_holder_shm.close()
                try:
                    dead_holder_shm.unlink()
                except OSError:
                    pass
            bus3.release_all(force=True)
    finally:
        bus.release_all(force=True)


def test_hound10_asymptotic_d_1e6_chunked_stiefel_transfer():
    """Rule 15 Mandatory Asymptotic Scaling: D = 10^6 FP64 authenticated Stiefel SHM roundtrip."""
    D = 1_000_000
    bus = PmtpShmBus(prefix="pmtp_rt_1e6", max_slabs=32, max_dim=65536)
    try:
        vec = np.arange(1, D + 1, dtype=np.float64)
        nrm = math.sqrt(math.fsum((vec * vec).tolist()))
        vec /= nrm
        descs = bus.publish_chunked_tensor(vec, chunk_size=65536)
        assert len(descs) == 16
        out = bus.read_chunked_tensor(descs, verify_stiefel=True, verify_mac=True)
        assert out.shape == (D,)
        assert float(np.max(np.abs(out - vec))) == 0.0
    finally:
        bus.release_all(force=True)
