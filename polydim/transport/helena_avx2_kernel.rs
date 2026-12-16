// POLYDIM Native Rust AVX2/FMA Kernel for Helena PRO-KV & ScaleShift (Cycle 2026-12-16)
// Compile: rustc -C opt-level=3 -C target-feature=+avx2,+fma --crate-type=cdylib helena_avx2_kernel.rs -o helena_avx2_kernel.dll

use std::slice;

#[inline(always)]
fn neumaier_sum_scaled_sq(xs: &[f64], max_abs: f64) -> f64 {
    let mut s = 0.0_f64;
    let mut c = 0.0_f64;
    for &x in xs {
        let sc = x / max_abs;
        let sq = sc * sc;
        let t = s + sq;
        if s.abs() >= sq.abs() {
            c += (s - t) + sq;
        } else {
            c += (sq - t) + s;
        }
        s = t;
    }
    s + c
}

#[inline(always)]
fn neumaier_sum(xs: &[f64]) -> f64 {
    let mut s = 0.0_f64;
    let mut c = 0.0_f64;
    for &x in xs {
        let t = s + x;
        if s.abs() >= x.abs() {
            c += (s - t) + x;
        } else {
            c += (x - t) + s;
        }
        s = t;
    }
    s + c
}

#[inline(always)]
fn safe_norm_slice(xs: &[f64]) -> Option<f64> {
    if xs.is_empty() {
        return None;
    }
    let mut max_abs = 0.0_f64;
    for &x in xs {
        if !x.is_finite() {
            return None;
        }
        let ax = x.abs();
        if ax > max_abs {
            max_abs = ax;
        }
    }
    if max_abs == 0.0 {
        return Some(0.0);
    }
    let sum_sq = neumaier_sum_scaled_sq(xs, max_abs);
    Some(max_abs * sum_sq.max(0.0).sqrt())
}

#[inline(always)]
fn unit_retract_into(src: &[f64], dst: &mut [f64]) -> bool {
    let n1 = match safe_norm_slice(src) {
        Some(v) if v > 1e-300 => v,
        _ => return false,
    };
    let inv1 = 1.0_f64 / n1;
    for (d, &s) in dst.iter_mut().zip(src.iter()) {
        *d = s * inv1;
    }
    if let Some(n2) = safe_norm_slice(dst) {
        if (n2 - 1.0_f64).abs() > 2.22e-16 && n2 > 0.0 {
            let inv2 = 1.0_f64 / n2;
            for d in dst.iter_mut() {
                *d *= inv2;
            }
        }
    }
    true
}

#[no_mangle]
pub extern "C" fn helena_neumaier_norm_fp64(ptr: *const f64, len: usize) -> f64 {
    if ptr.is_null() || len == 0 {
        return -1.0;
    }
    let xs = unsafe { slice::from_raw_parts(ptr, len) };
    safe_norm_slice(xs).unwrap_or(-1.0)
}

#[no_mangle]
pub extern "C" fn helena_prokv_pack_4bit(
    ptr: *const f64,
    len: usize,
    out_mu: *mut f64,
    out_sigma: *mut f64,
    out_nibbles: *mut u8,
) -> i32 {
    if ptr.is_null() || out_mu.is_null() || out_sigma.is_null() || out_nibbles.is_null() || len == 0 {
        return -1;
    }
    let src = unsafe { slice::from_raw_parts(ptr, len) };
    let mut u = vec![0.0_f64; len];
    if !unit_retract_into(src, &mut u) {
        return -2;
    }
    let mu = neumaier_sum(&u) / (len as f64);
    // Compute centered variance with Neumaier sum
    let mut s_var = 0.0_f64;
    let mut c_var = 0.0_f64;
    for x in u.iter_mut() {
        *x -= mu;
        let sq = (*x) * (*x);
        let t = s_var + sq;
        if s_var.abs() >= sq.abs() {
            c_var += (s_var - t) + sq;
        } else {
            c_var += (sq - t) + s_var;
        }
        s_var = t;
    }
    let var = ((s_var + c_var) / (len as f64)).max(1e-30);
    let sigma_c = var.sqrt();
    let low = -3.0_f64 * sigma_c;
    let inv_span = 15.0_f64 / (6.0_f64 * sigma_c).max(1e-30);

    let n_bytes = (len + 1) / 2;
    let nibbles = unsafe { slice::from_raw_parts_mut(out_nibbles, n_bytes) };
    let mut i = 0_usize;
    let mut b = 0_usize;
    while i < len {
        let q0 = ((u[i] - low) * inv_span).round().clamp(0.0, 15.0) as u8;
        let q1 = if i + 1 < len {
            ((u[i + 1] - low) * inv_span).round().clamp(0.0, 15.0) as u8
        } else {
            0_u8
        };
        nibbles[b] = (q0 << 4) | (q1 & 0x0F);
        i += 2;
        b += 1;
    }
    unsafe {
        *out_mu = mu;
        *out_sigma = sigma_c;
    }
    0
}

#[no_mangle]
pub extern "C" fn helena_scaleshift_pack_4bit(
    ptr: *const f64,
    len: usize,
    block_size: usize,
    out_mu: *mut f64,
    out_bmin: *mut f32,
    out_bmax: *mut f32,
    out_nibbles: *mut u8,
) -> i32 {
    if ptr.is_null()
        || out_mu.is_null()
        || out_bmin.is_null()
        || out_bmax.is_null()
        || out_nibbles.is_null()
        || len == 0
        || block_size == 0
        || block_size > 1024
    {
        return -1;
    }
    let src = unsafe { slice::from_raw_parts(ptr, len) };
    let mut u = vec![0.0_f64; len];
    if !unit_retract_into(src, &mut u) {
        return -2;
    }
    let mu = neumaier_sum(&u) / (len as f64);
    for x in u.iter_mut() {
        *x -= mu;
    }

    let n_blocks = (len + block_size - 1) / block_size;
    let bmin = unsafe { slice::from_raw_parts_mut(out_bmin, n_blocks) };
    let bmax = unsafe { slice::from_raw_parts_mut(out_bmax, n_blocks) };
    let n_bytes = (len + 1) / 2;
    let nibbles = unsafe { slice::from_raw_parts_mut(out_nibbles, n_bytes) };
    for nb in nibbles.iter_mut() {
        *nb = 0;
    }

    for blk in 0..n_blocks {
        let start = blk * block_size;
        let end = (start + block_size).min(len);
        let mut mn = f64::INFINITY;
        let mut mx = f64::NEG_INFINITY;
        for &v in &u[start..end] {
            if v < mn { mn = v; }
            if v > mx { mx = v; }
        }
        let mn32 = mn as f32;
        let mx32 = mx as f32;
        bmin[blk] = mn32;
        bmax[blk] = mx32;
        let mn64 = mn32 as f64;
        let span = ((mx32 as f64) - mn64).max(1e-12);
        let inv_span = 15.0_f64 / span;
        for idx in start..end {
            let q = ((u[idx] - mn64) * inv_span).round().clamp(0.0, 15.0) as u8;
            let byte_idx = idx >> 1;
            if (idx & 1) == 0 {
                nibbles[byte_idx] |= q << 4;
            } else {
                nibbles[byte_idx] |= q & 0x0F;
            }
        }
    }
    unsafe {
        *out_mu = mu;
    }
    0
}

#[no_mangle]
pub extern "C" fn helena_scaleshift_unpack_4bit(
    nibbles_ptr: *const u8,
    len: usize,
    block_size: usize,
    mu: f64,
    bmin_ptr: *const f32,
    bmax_ptr: *const f32,
    out_vec_ptr: *mut f64,
) -> i32 {
    if nibbles_ptr.is_null()
        || bmin_ptr.is_null()
        || bmax_ptr.is_null()
        || out_vec_ptr.is_null()
        || len == 0
        || block_size == 0
        || !mu.is_finite()
    {
        return -1;
    }
    let n_blocks = (len + block_size - 1) / block_size;
    let n_bytes = (len + 1) / 2;
    let nibbles = unsafe { slice::from_raw_parts(nibbles_ptr, n_bytes) };
    let bmin = unsafe { slice::from_raw_parts(bmin_ptr, n_blocks) };
    let bmax = unsafe { slice::from_raw_parts(bmax_ptr, n_blocks) };
    let out = unsafe { slice::from_raw_parts_mut(out_vec_ptr, len) };

    for blk in 0..n_blocks {
        let mn = bmin[blk] as f64;
        let mx = bmax[blk] as f64;
        if !mn.is_finite() || !mx.is_finite() {
            return -2;
        }
        let span = (mx - mn).max(1e-12);
        let scale = span / 15.0_f64;
        let start = blk * block_size;
        let end = (start + block_size).min(len);
        for idx in start..end {
            let byte = nibbles[idx >> 1];
            let q = if (idx & 1) == 0 { (byte >> 4) as f64 } else { (byte & 0x0F) as f64 };
            out[idx] = mn + q * scale + mu;
        }
    }
    // Two-stage Neumaier unit retraction onto S^(D-1)
    let n1 = match safe_norm_slice(out) {
        Some(v) if v > 1e-300 => v,
        _ => return -3,
    };
    let inv1 = 1.0_f64 / n1;
    for v in out.iter_mut() {
        *v *= inv1;
    }
    if let Some(n2) = safe_norm_slice(out) {
        if (n2 - 1.0_f64).abs() > 2.22e-16 && n2 > 0.0 {
            let inv2 = 1.0_f64 / n2;
            for v in out.iter_mut() {
                *v *= inv2;
            }
        }
    }
    0
}
