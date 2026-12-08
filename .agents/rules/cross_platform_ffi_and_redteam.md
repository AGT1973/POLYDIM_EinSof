---
trigger: model_decision
description: Cross-platform FFI, Rust/C++ ABI compatibility, dtype-aware Stiefel tolerances, and fail-closed redteam invariants across Windows, ALADIN Debian, and GitHub CI.
---

# Cross-Platform FFI, Silicon ABI & Redteam Gate

1. **Platform-Gated Native Loaders (`sys.platform`):**
   - Filter `.dll` (win32), `.so` (linux), and `.dylib` (darwin) candidates by `sys.platform` in every FFI loader (`pmtp/pmtp_types.py`, `polydim/tensor.py`); synced repos otherwise crash Linux with `OSError: invalid ELF header`.
   - Guard POSIX-only `os.*` syscalls (`os.fchmod`, `os.getuid`, `os.O_NOFOLLOW`) with `hasattr(os, ...)` / `getattr(os, ..., 0)` and catch `AttributeError` alongside `OSError` (Python `<=3.12` on Windows raises `AttributeError` on `os.fchmod`).
2. **Legacy Toolchain Portability (`rustc` + MSVC):**
   - Avoid newly stabilized intrinsics (e.g. `std::hint::black_box`, unavailable on older container `rustc` toolchains); prefer portable `AtomicU64::load(Ordering::SeqCst)` / `read_volatile`.
   - Use LF line endings (`input=bytes`) when piping `bash -s` over `ssh` from Windows PowerShell/Python.
3. **Fail-Closed Stiefel & Polar Invariants:**
   - Reject non-finite (`NaN`/`Inf`), complex/bool, empty, and rank-deficient (`sigma_min <= max(shape) * eps * sigma_max` after `max_abs` pre-scaling) inputs *before* printing telemetry or `ExitCode=0` banners. Never evaluate `NaN > tol` alone (`!is_finite()`).
   - Return true polar factor `Q_qr @ (U_R @ Vt_R)` (not raw QR), and report dtype-aware Stiefel defects (`defect_fp64` vs deployed `fp32`/`fp16`).
