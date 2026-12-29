# Security Policy — POLYDIM SUITE

## Supported Versions

Only the latest release on the `main` branch receives active security updates and vulnerability verification.

| Version | Supported          | Security Status |
| ------- | ------------------ | --------------- |
| 1.0.x (main) | :white_check_mark: | Active Verification (5-Cell OS×Py Matrix + Docker ASan + Lean 4) |
| < 1.0.0 | :x:                | Historical Preprints (Archived in Zenodo) |

---

## Security Model & Threat Boundaries

POLYDIM SUITE is designed under strict minimal-privilege and zero-attack-surface engineering standards:

1. **User-Space Operation Only (Zero-Root):**
   - The suite operates 100% within user-space permissions.
   - It **does not install** kernel drivers, system daemons, Windows services, or require `sudo` / Administrator privileges.

2. **Isolated Shared Memory IPC (`PmtpShmBus` & Atelier ABI v1):**
   - Inter-process communication uses operating system native shared memory APIs (`memfd_create` + `F_SEAL_*` / POSIX `shm_open` 0600 on Linux / `CreateFileMapping` on Win32).
   - Memory segments are authenticated via **SipHash-2-4 MAC-64** (computed over immutable metadata `[0..48)` + payload) with constant-time equality checks.
   - Cryptographic keys are derived deterministically via `SHA-256[:16]` (`derive_pmtp_key16`, bit-exact across Python/C++20/Rust) from `PMTP_SHM_KEY` (use high-entropy >= 32 random bytes, e.g. `secrets.token_hex(32)`) or generated via cryptographically secure OS PRNG (`fill_csprng_bytes`).
   - Slabs implement deterministic zeroization (`explicit_zeroize` overwriting with `0x00`) before `close` and `unlink` (note: user-space `mmap` operates without root `mlock` limits; avoid placing unencrypted secrets in swap-backed SHM).
   - Native Zero-Copy ingestion via DLPack (`read_dlpack` / `__dlpack__`, `__dlpack_device__`) ensures zero redundant memory copies under an active read-only lease with MAC verification at release, while `read_snapshot_private_verified` intentionally performs a private `.copy()` under seqlock + SipHash-2-4 MAC-64 to isolate callers from TOCTOU mutation.
   - Memory segments are strictly constrained to pre-allocated buffers with atomic seqlock generation counters.
   - Memory slabs are bounded, non-executable, and restricted to local process access.
   - Memory is explicitly unlinked and cleaned up via `bus.cleanup()` or context managers.

3. **Zero Unsolicited Network Egress & Zero Telemetry:**
   - POLYDIM SUITE contains **zero telemetry**, zero external analytics, zero tracking beacons, and zero port scanning.
   - Default IPC is strictly local to the host machine's RAM/VRAM; MCP stdio servers (`mathesis_mcp_server.py`, `everyday_mvm_mcp.py`) do not open listening TCP sockets and restrict optional peer/embedding egress to loopback/RFC1918 private LAN or HTTPS allowlists.

4. **Zero-Risk Degradation Contract (Safe Text Fallback):**
   - As implemented in `pmtp/pmtp_channel.py` and audited in `tests/test_channel_fallback.py`: if shared memory is unavailable, disabled, corrupt, or if an endpoint does not support PMTP, the system silently and deterministically degrades to standard UTF-8 text transfer with **zero exceptions** and **zero system disruption**.

5. **Two-Tier Zero-Trust AST Lattice & Fail-Closed HTTP Perimeter (Pieces 1–11):**
   - `audit_zero_trust_ast.py` enforces **Tier-0 Air-Gapped Core** (`5` core modules: `0` network/subprocess/dynamic exec) and **Tier-1 Capability-Bounded Perimeter** (`124` active files incl. `setup_einsof.py`, `6` MCP servers, and `24` `tools/*.py`).
   - Local/LAN HTTP clients (`setup_einsof.py`, `ollama_client.py`, `talos_tap`, `polydim_einsof_mcp.py`, `brain_hygiene_7d.py`) disable proxy hijacking (`ProxyHandler({})`), block 3xx SSRF redirects, reject embedded URL userinfo/non-`http(s)` schemes, and enforce bounded response reads.
   - Single-handle OS PID liveness (`WaitForSingleObject` + `GetProcessTimes` `CreationTime`/`ExitTime` on Win32; `/proc/<pid>/stat` on Linux; UTC `/bin/ps lstart` on Darwin) and binary `CRC32` reader lease slots protect SHM cleanup against PID recycling and `STILL_ACTIVE == 259` spoofing.

6. **Sandbox & Cloud Verification (Colab 1-Click):**
   - For corporate environments or researchers evaluating the software without installing it locally, official 1-click sandboxes are provided on Google Colab (isolated temporary cloud containers with free NVIDIA T4 GPUs).

---

## Reporting a Vulnerability

We welcome responsible security disclosures from researchers, students, and institutional security auditors.

If you discover a security vulnerability, buffer defect, or memory leak in POLYDIM SUITE:

1. **Do not open a public GitHub issue.**
2. Email the lead researcher directly at:
   - **`polydim.einsof@gmail.com`**
3. Include:
   - A description of the vulnerability and potential attack vector.
   - Steps to reproduce (proof-of-concept script or command).
   - Environment details (OS, Python version, hardware).

### Response SLA:
- **Initial acknowledgment:** Within 24 hours.
- **Triage & severity assessment:** Within 48 hours.
- **Patch release & public advisory:** Within 7 calendar days.
