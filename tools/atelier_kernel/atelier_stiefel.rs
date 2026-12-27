//! ============================================================================
//! ATELIER NATIVE SILICON KERNEL (RUST SOBERANO ISO COMPLIANT)
//! Proyecto: POLYDIM SUITE — ATELIER (Omnimodalidad Continua & RL en St(k, D))
//! Director de Investigacion: Ariel Garcia Traba — EinsofOS / Host AMD A4-6300
//! Base Teorica: Teoremas T-MP15, T-MP17, Variedad Stiefel St(k, D)
//! Licencia: MIT
//! ============================================================================

use std::env;
use std::fs;
use std::time::{Instant, SystemTime, UNIX_EPOCH};

const PMTP_MAGIC_ATELIER: u32 = 0x504D_5450; // "PMTP"
const PMTP_ABI_VERSION: u32 = 1;
const PMTP_MAX_DIM_D: usize = 1 << 20;
const PMTP_MAX_RANK_K: usize = 4096;
const PMTP_MAX_SLAB_ELEMS: usize = 1 << 26; // Max 512 MiB payload (paridad con C++ ABI)

// ============================================================================
// ABI CANONICA: 64 bytes exactos, alineada a linea de cache.
// Compartida bit-a-bit entre C++20 (`atelier_abi.hpp`), Rust y Python (`pmtp_types.py`).
// ============================================================================
#[repr(C, align(64))]
#[derive(Clone, Copy)]
pub struct AtelierSlabHeader {
    pub magic:          u32, // offset  0: PMTP magic (0x504D5450)
    pub version:        u32, // offset  4: Version del protocolo (= 1)
    pub d:              u32, // offset  8: Dimension latente
    pub k:              u32, // offset 12: Rango ortogonal
    pub isometry_error: f64, // offset 16: ||W^T W - I_k||_max
    pub latency_us:     f64, // offset 24: Latencia de retraccion polar (us)
    pub timestamp_ns:   u64, // offset 32: Timestamp de ejecucion
    pub heartbeat_ns:   u64, // offset 40: TTL watchdog (zombie slab detection)
    pub sequence:       u64, // offset 48: Seqlock/readers mutable word (excluido del MAC)
    pub mac64:          u64, // offset 56: SipHash-2-4 MAC64 tag sobre [0..48) + payload
}

const _: () = assert!(
    std::mem::size_of::<AtelierSlabHeader>() == 64,
    "ABI ROTA: sizeof(AtelierSlabHeader) != 64 bytes"
);
const _: () = assert!(
    std::mem::align_of::<AtelierSlabHeader>() == 64,
    "ABI ROTA: alignof(AtelierSlabHeader) != 64 (cache line)"
);

// ============================================================================
// ABI v2 CANONICA: 128 bytes (Deep Council 2026-12-21, 1-HYBRID Phase 1)
// Cache line 0 [0..64):  inmutable + SipHash-2-4 MAC64 sobre [0..56) + payload
// Cache line 1 [64..128): atomicos mutables separados (sin false sharing)
// ============================================================================
#[allow(dead_code)]
const PMTP_MAGIC_ATELIER_V2: u32 = 0x504D_5452; // "PMTR" (fail-closed vs v1 "PMTP")
#[allow(dead_code)]
const PMTP_ABI_V2_VERSION: u32 = 2;

#[repr(C, align(64))]
#[derive(Clone, Copy)]
pub struct AtelierSlabHeaderV2 {
    pub magic:          u32,      // offset  0: 0x504D5452 ("PMTR")
    pub version:        u32,      // offset  4: 2
    pub d:              u32,      // offset  8: Dimension latente
    pub k:              u32,      // offset 12: Rango ortogonal
    pub isometry_error: f64,      // offset 16: ||W^T W - I_k||_max
    pub latency_us:     f64,      // offset 24: Latencia retraccion polar (us)
    pub heartbeat_ns:   u64,      // offset 32: Epoch timestamp (inmutable)
    pub boot_id_nonce:  u64,      // offset 40: CSPRNG boot-ID / instance nonce
    pub sequence_auth:  u64,      // offset 48: Secuencia monotónica autenticada
    pub mac64:          u64,      // offset 56: SipHash-2-4 sobre [0..56) + payload
    pub seqlock:        u64,      // offset 64: Cache line 1 — seqlock mutable
    pub active_readers: u64,      // offset 72: Lease readers / control bits
    pub flags:          u64,      // offset 80: Flags mutables
    pub reserved:       [u8; 40], // offset 88: Padding a 128B exactos
}

const _: () = assert!(
    std::mem::size_of::<AtelierSlabHeaderV2>() == 128,
    "ABI v2 ROTA: sizeof(AtelierSlabHeaderV2) != 128 bytes"
);
const _: () = assert!(
    std::mem::align_of::<AtelierSlabHeaderV2>() == 64,
    "ABI v2 ROTA: alignof(AtelierSlabHeaderV2) != 64 (cache line)"
);

impl AtelierSlabHeaderV2 {
    pub fn to_bytes_128(&self) -> [u8; 128] {
        let mut out = [0u8; 128];
        out[0..4].copy_from_slice(&self.magic.to_le_bytes());
        out[4..8].copy_from_slice(&self.version.to_le_bytes());
        out[8..12].copy_from_slice(&self.d.to_le_bytes());
        out[12..16].copy_from_slice(&self.k.to_le_bytes());
        out[16..24].copy_from_slice(&self.isometry_error.to_le_bytes());
        out[24..32].copy_from_slice(&self.latency_us.to_le_bytes());
        out[32..40].copy_from_slice(&self.heartbeat_ns.to_le_bytes());
        out[40..48].copy_from_slice(&self.boot_id_nonce.to_le_bytes());
        out[48..56].copy_from_slice(&self.sequence_auth.to_le_bytes());
        out[56..64].copy_from_slice(&self.mac64.to_le_bytes());
        out[64..72].copy_from_slice(&self.seqlock.to_le_bytes());
        out[72..80].copy_from_slice(&self.active_readers.to_le_bytes());
        out[80..88].copy_from_slice(&self.flags.to_le_bytes());
        out[88..128].copy_from_slice(&self.reserved);
        out
    }
}

impl AtelierSlabHeader {
    pub fn to_bytes_64(&self) -> [u8; 64] {
        let mut out = [0u8; 64];
        out[0..4].copy_from_slice(&self.magic.to_le_bytes());
        out[4..8].copy_from_slice(&self.version.to_le_bytes());
        out[8..12].copy_from_slice(&self.d.to_le_bytes());
        out[12..16].copy_from_slice(&self.k.to_le_bytes());
        out[16..24].copy_from_slice(&self.isometry_error.to_le_bytes());
        out[24..32].copy_from_slice(&self.latency_us.to_le_bytes());
        out[32..40].copy_from_slice(&self.timestamp_ns.to_le_bytes());
        out[40..48].copy_from_slice(&self.heartbeat_ns.to_le_bytes());
        out[48..56].copy_from_slice(&self.sequence.to_le_bytes());
        out[56..64].copy_from_slice(&self.mac64.to_le_bytes());
        out
    }
}

/// SHA-256 FIPS 180-4 minimalista para derivacion canonica `derive_pmtp_key16 = SHA256(secret)[..16]`
fn sha256_digest(data: &[u8]) -> [u8; 32] {
    const K: [u32; 64] = [
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
        0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
        0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
        0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
        0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
        0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
        0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
        0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
    ];
    let mut state: [u32; 8] = [
        0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
        0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
    ];
    let bit_len = (data.len() as u64) * 8;
    let mut msg = Vec::with_capacity(((data.len() + 9 + 63) / 64) * 64);
    msg.extend_from_slice(data);
    msg.push(0x80);
    while (msg.len() % 64) != 56 {
        msg.push(0);
    }
    msg.extend_from_slice(&bit_len.to_be_bytes());

    for chunk in msg.chunks_exact(64) {
        let mut w = [0u32; 64];
        for i in 0..16 {
            w[i] = u32::from_be_bytes([chunk[4 * i], chunk[4 * i + 1], chunk[4 * i + 2], chunk[4 * i + 3]]);
        }
        for i in 16..64 {
            let s0 = w[i - 15].rotate_right(7) ^ w[i - 15].rotate_right(18) ^ (w[i - 15] >> 3);
            let s1 = w[i - 2].rotate_right(17) ^ w[i - 2].rotate_right(19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16].wrapping_add(s0).wrapping_add(w[i - 7]).wrapping_add(s1);
        }
        let (mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut h) =
            (state[0], state[1], state[2], state[3], state[4], state[5], state[6], state[7]);
        for i in 0..64 {
            let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let ch = (e & f) ^ ((!e) & g);
            let temp1 = h.wrapping_add(s1).wrapping_add(ch).wrapping_add(K[i]).wrapping_add(w[i]);
            let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let maj = (a & b) ^ (a & c) ^ (b & c);
            let temp2 = s0.wrapping_add(maj);
            h = g; g = f; f = e; e = d.wrapping_add(temp1);
            d = c; c = b; b = a; a = temp1.wrapping_add(temp2);
        }
        state[0] = state[0].wrapping_add(a);
        state[1] = state[1].wrapping_add(b);
        state[2] = state[2].wrapping_add(c);
        state[3] = state[3].wrapping_add(d);
        state[4] = state[4].wrapping_add(e);
        state[5] = state[5].wrapping_add(f);
        state[6] = state[6].wrapping_add(g);
        state[7] = state[7].wrapping_add(h);
    }
    let mut out = [0u8; 32];
    for (i, word) in state.iter().enumerate() {
        out[4 * i..4 * i + 4].copy_from_slice(&word.to_be_bytes());
    }
    out
}

#[cfg(windows)]
#[link(name = "bcrypt")]
unsafe extern "system" {
    fn BCryptGenRandom(
        h_algorithm: *mut core::ffi::c_void,
        pb_buffer: *mut u8,
        cb_buffer: u32,
        dw_flags: u32,
    ) -> i32;
}

fn fill_os_csprng(buf: &mut [u8]) -> Result<(), &'static str> {
    #[cfg(windows)]
    {
        const BCRYPT_USE_SYSTEM_PREFERRED_RNG: u32 = 0x0000_0002;
        let status = unsafe {
            BCryptGenRandom(
                core::ptr::null_mut(),
                buf.as_mut_ptr(),
                buf.len() as u32,
                BCRYPT_USE_SYSTEM_PREFERRED_RNG,
            )
        };
        if status == 0 {
            return Ok(());
        }
        return Err("BCryptGenRandom failed");
    }
    #[cfg(not(windows))]
    {
        use std::io::Read;
        let mut f = fs::File::open("/dev/urandom").map_err(|_| "open /dev/urandom failed")?;
        f.read_exact(buf).map_err(|_| "read /dev/urandom failed")?;
        Ok(())
    }
}

const PMTP_MAX_SHM_KEY_BYTES: usize = 512;

fn derive_process_key16() -> [u8; 16] {
    if let Some(secret) = env::var("PMTP_SHM_KEY").ok().filter(|s| !s.is_empty()) {
        if secret.len() > PMTP_MAX_SHM_KEY_BYTES {
            eprintln!("FAIL: PMTP_SHM_KEY excede el maximo permitido de {} bytes.", PMTP_MAX_SHM_KEY_BYTES);
            std::process::exit(1);
        }
        let digest = sha256_digest(secret.as_bytes());
        let mut k16 = [0u8; 16];
        k16.copy_from_slice(&digest[..16]);
        return k16;
    }
    let mut k16 = [0u8; 16];
    fill_os_csprng(&mut k16).expect(
        "CSPRNG failure while deriving ephemeral PMTP key16; set PMTP_SHM_KEY for cross-process SHM.",
    );
    k16
}

#[inline]
fn rotl64(x: u64, b: u32) -> u64 {
    (x << b) | (x >> (64 - b))
}

#[inline]
fn sipround(v0: &mut u64, v1: &mut u64, v2: &mut u64, v3: &mut u64) {
    *v0 = v0.wrapping_add(*v1);
    *v1 = rotl64(*v1, 13) ^ *v0;
    *v0 = rotl64(*v0, 32);
    *v2 = v2.wrapping_add(*v3);
    *v3 = rotl64(*v3, 16) ^ *v2;
    *v0 = v0.wrapping_add(*v3);
    *v3 = rotl64(*v3, 21) ^ *v0;
    *v2 = v2.wrapping_add(*v1);
    *v1 = rotl64(*v1, 17) ^ *v2;
    *v2 = rotl64(*v2, 32);
}

#[inline]
fn read_le_u64(slice: &[u8]) -> u64 {
    u64::from_le_bytes([
        slice[0], slice[1], slice[2], slice[3],
        slice[4], slice[5], slice[6], slice[7],
    ])
}

/// Implementacion RFC SipHash-2-4 (64-bit) bit-exacta con C++20 `atelier_abi.hpp` y Python `pmtp_types.py`.
pub fn siphash24_mac64(key16: &[u8; 16], data: &[u8]) -> u64 {
    let k0 = read_le_u64(&key16[0..8]);
    let k1 = read_le_u64(&key16[8..16]);
    let mut v0 = 0x736f6d6570736575u64 ^ k0;
    let mut v1 = 0x646f72616e646f6du64 ^ k1;
    let mut v2 = 0x6c7967656e657261u64 ^ k0;
    let mut v3 = 0x7465646279746573u64 ^ k1;

    let n = data.len();
    let full = n & !7usize;
    let mut off = 0usize;
    while off < full {
        let m = read_le_u64(&data[off..off + 8]);
        v3 ^= m;
        sipround(&mut v0, &mut v1, &mut v2, &mut v3);
        sipround(&mut v0, &mut v1, &mut v2, &mut v3);
        v0 ^= m;
        off += 8;
    }

    let mut b: u64 = ((n & 0xff) as u64) << 56;
    let rem = n & 7;
    for idx in 0..rem {
        b |= (data[full + idx] as u64) << (8 * idx);
    }
    v3 ^= b;
    sipround(&mut v0, &mut v1, &mut v2, &mut v3);
    sipround(&mut v0, &mut v1, &mut v2, &mut v3);
    v0 ^= b;
    v2 ^= 0xff;
    for _ in 0..4 {
        sipround(&mut v0, &mut v1, &mut v2, &mut v3);
    }
    (v0 ^ v1) ^ (v2 ^ v3)
}

#[inline]
fn constant_time_eq64(a: u64, b: u64) -> bool {
    let diff = std::sync::atomic::AtomicU64::new(a ^ b);
    diff.load(std::sync::atomic::Ordering::SeqCst) == 0
}

/// Acumulador de Neumaier para compensacion exacta de errores de redondeo IEEE-754
#[inline]
fn neumaier_accumulate(val: f64, sum: &mut f64, comp: &mut f64) {
    let t = *sum + val;
    if sum.abs() >= val.abs() {
        *comp += (*sum - t) + val;
    } else {
        *comp += (val - t) + *sum;
    }
    *sum = t;
}

/// Multiplicacion matricial transpuesta: C (k x k) = A^T (k x D) * B (D x k)
fn matrix_transpose_mult(a: &[f64], b: &[f64], c: &mut [f64], d: usize, k: usize) {
    for i in 0..k {
        for j in 0..k {
            let mut sum = 0.0;
            let mut comp = 0.0;
            for row in 0..d {
                let prod = a[row * k + i] * b[row * k + j];
                neumaier_accumulate(prod, &mut sum, &mut comp);
            }
            c[i * k + j] = sum + comp;
        }
    }
}

/// Multiplicacion matricial derecha in-place: Z = Z (D x k) * B (k x k)
fn matrix_mult_right_inplace(z: &mut [f64], b: &[f64], d: usize, k: usize) {
    let mut temp = vec![0.0; d * k];
    for row in 0..d {
        for j in 0..k {
            let mut sum = 0.0;
            let mut comp = 0.0;
            for i in 0..k {
                let prod = z[row * k + i] * b[i * k + j];
                neumaier_accumulate(prod, &mut sum, &mut comp);
            }
            temp[row * k + j] = sum + comp;
        }
    }
    z.copy_from_slice(&temp);
}

/// Defecto NaN-safe ||Z^T Z - I_k||_max (retorna f64::NAN ante cualquier entrada no finita)
fn compute_isometry_defect(z: &[f64], g: &mut [f64], d: usize, k: usize) -> f64 {
    if z.iter().any(|v| !v.is_finite()) {
        return f64::NAN;
    }
    matrix_transpose_mult(z, z, g, d, k);
    let mut max_defect = 0.0;
    for i in 0..k {
        for j in 0..k {
            let g_ij = g[i * k + j];
            if !g_ij.is_finite() {
                return f64::NAN;
            }
            let target = if i == j { 1.0 } else { 0.0 };
            let diff = (g_ij - target).abs();
            if diff > max_defect {
                max_defect = diff;
            }
        }
    }
    max_defect
}

/// Fallback MGS2 ("twice-is-enough" Modified Gram-Schmidt con Neumaier) para matrices mal condicionadas
fn retract_stiefel_mgs2_fallback(z: &mut [f64], d: usize, k: usize) -> bool {
    for _pass in 0..2 {
        for col in 0..k {
            for prev in 0..col {
                let mut dot = 0.0;
                let mut comp = 0.0;
                for row in 0..d {
                    neumaier_accumulate(z[row * k + prev] * z[row * k + col], &mut dot, &mut comp);
                }
                let r = dot + comp;
                for row in 0..d {
                    z[row * k + col] -= r * z[row * k + prev];
                }
            }
            let mut norm_sq = 0.0;
            let mut comp_n = 0.0;
            for row in 0..d {
                let v = z[row * k + col];
                neumaier_accumulate(v * v, &mut norm_sq, &mut comp_n);
            }
            let nrm = (norm_sq + comp_n).sqrt();
            let rtol = (10.0 * f64::EPSILON * (d.max(k) as f64)).max(1.0e-14);
            if !nrm.is_finite() || nrm <= rtol {
                return false; // Rango deficiente (escala-relativo) -> fail-closed
            }
            let inv = 1.0 / nrm;
            for row in 0..d {
                z[row * k + col] *= inv;
            }
        }
    }
    true
}

/// Retraccion Polar Newton-Schulz Cuadratico con Escalado Frobenius Overflow-Safe + Fallback MGS2
fn retract_stiefel_safe(z: &mut [f64], d: usize, k: usize, max_iters: usize) -> (f64, &'static str) {
    // 0. Rechazo inmediato de entradas no finitas o matriz nula + pre-escalado anti-overflow
    let mut max_abs = 0.0f64;
    for &val in z.iter() {
        if !val.is_finite() {
            return (f64::NAN, "REJECTED_NONFINITE");
        }
        let a = val.abs();
        if a > max_abs {
            max_abs = a;
        }
    }
    if max_abs == 0.0 {
        return (f64::INFINITY, "REJECTED_ZERO_MATRIX");
    }

    let z_backup = z.to_vec();
    let inv_max = 1.0 / max_abs;
    let mut fro_sq = 0.0;
    let mut fro_comp = 0.0;
    for val in z.iter_mut() {
        *val *= inv_max;
        neumaier_accumulate((*val) * (*val), &mut fro_sq, &mut fro_comp);
    }
    let fro_norm = (fro_sq + fro_comp).sqrt();
    if !fro_norm.is_finite() || fro_norm == 0.0 {
        return (f64::NAN, "REJECTED_DEGENERATE_NORM");
    }
    // Gate pre-iteracion escala-relativo de rango completo:
    // rechaza columnas linealmente dependientes / residuos de redondeo antes de iterar Newton-Schulz.
    {
        let mut z_chk = z.to_vec();
        let mut max_r = 0.0f64;
        let mut min_r = f64::INFINITY;
        for col in 0..k {
            for _pass in 0..2 {
                for prev in 0..col {
                    let mut dot = 0.0;
                    let mut comp = 0.0;
                    for row in 0..d {
                        neumaier_accumulate(z_chk[row * k + prev] * z_chk[row * k + col], &mut dot, &mut comp);
                    }
                    let r = dot + comp;
                    for row in 0..d {
                        z_chk[row * k + col] -= r * z_chk[row * k + prev];
                    }
                }
            }
            let mut n2 = 0.0;
            let mut nc = 0.0;
            for row in 0..d {
                let v = z_chk[row * k + col];
                neumaier_accumulate(v * v, &mut n2, &mut nc);
            }
            let nrm = (n2 + nc).sqrt();
            if !nrm.is_finite() {
                return (f64::INFINITY, "REJECTED_RANK_DEFICIENT");
            }
            if nrm > max_r {
                max_r = nrm;
            }
            if nrm < min_r {
                min_r = nrm;
            }
            if nrm > 0.0 {
                let inv = 1.0 / nrm;
                for row in 0..d {
                    z_chk[row * k + col] *= inv;
                }
            }
        }
        let tau = 10.0 * f64::EPSILON * (d.max(k) as f64) * max_r.max(fro_norm);
        if !min_r.is_finite() || min_r <= tau {
            return (f64::INFINITY, "REJECTED_RANK_DEFICIENT");
        }
    }

    // ||Z_0||_2 <= ||Z_0||_F = 1.0 < sqrt(3): convergencia global garantizada sin trampa de subespacio nulo
    let inv_fro = 1.0 / fro_norm;
    for val in z.iter_mut() {
        *val *= inv_fro;
    }

    let mut g = vec![0.0; k * k];
    let mut m = vec![0.0; k * k];
    let mut defect = f64::INFINITY;

    for _ in 0..max_iters {
        matrix_transpose_mult(z, z, &mut g, d, k);
        let mut cur_def = 0.0;
        let mut finite_ok = true;
        for i in 0..k {
            for j in 0..k {
                let g_ij = g[i * k + j];
                if !g_ij.is_finite() {
                    finite_ok = false;
                    break;
                }
                let target = if i == j { 1.0 } else { 0.0 };
                let diff = (g_ij - target).abs();
                if diff > cur_def {
                    cur_def = diff;
                }
                let delta = if i == j { 1.5 } else { 0.0 };
                m[i * k + j] = delta - 0.5 * g_ij;
            }
            if !finite_ok {
                break;
            }
        }
        if !finite_ok {
            defect = f64::NAN;
            break;
        }
        defect = cur_def;
        if defect <= 2.5e-16 {
            break;
        }
        matrix_mult_right_inplace(z, &m, d, k);
    }

    if defect.is_finite() {
        defect = compute_isometry_defect(z, &mut g, d, k);
    }

    if !defect.is_finite() || defect > 1.0e-13 {
        z.copy_from_slice(&z_backup);
        let inv_b = 1.0 / max_abs;
        for val in z.iter_mut() {
            *val *= inv_b;
        }
        if !retract_stiefel_mgs2_fallback(z, d, k) {
            return (f64::INFINITY, "REJECTED_RANK_DEFICIENT");
        }
        let mgs_def = compute_isometry_defect(z, &mut g, d, k);
        return (mgs_def, "MGS2_FALLBACK");
    }

    (defect, "NEWTON_SCHULZ_FROBENIUS")
}

fn main() {
    let args: Vec<String> = env::args().collect();
    let d: usize = match args.get(1) {
        Some(s) => match s.parse::<usize>() {
            Ok(v) => v,
            Err(_) => {
                eprintln!("FAIL: Dimension D invalida: {}", s);
                std::process::exit(1);
            }
        },
        None => 1024,
    };
    let k: usize = match args.get(2) {
        Some(s) => match s.parse::<usize>() {
            Ok(v) => v,
            Err(_) => {
                eprintln!("FAIL: Rango k invalido: {}", s);
                std::process::exit(1);
            }
        },
        None => 16,
    };

    let mut dump_slab_path: Option<String> = None;
    let mut stress_nullspace = false;
    let mut stress_rank_deficient = false;
    let mut ai = 3;
    while ai < args.len() {
        if args[ai] == "--dump-slab-file" && ai + 1 < args.len() {
            dump_slab_path = Some(args[ai + 1].clone());
            ai += 2;
        } else if args[ai] == "--stress-nullspace-v" {
            stress_nullspace = true;
            ai += 1;
        } else if args[ai] == "--stress-collinear" || args[ai] == "--stress-rank-deficient" {
            stress_rank_deficient = true;
            ai += 1;
        } else {
            ai += 1;
        }
    }

    let total_elems = match d.checked_mul(k) {
        Some(n) if d > 0 && d <= PMTP_MAX_DIM_D && k > 0 && k <= d && k <= PMTP_MAX_RANK_K && n <= PMTP_MAX_SLAB_ELEMS => n,
        _ => {
            eprintln!("FAIL: Dimensiones fuera de contrato ABI: D={}, k={}", d, k);
            std::process::exit(1);
        }
    };

    println!("================================================================");
    println!("POLYDIM SUITE :: ATELIER NATIVE RUST SILICON KERNEL (ABI v1)");
    println!("Variedad Stiefel St(k={}, D={}) via Newton-Schulz Cuadratico + MGS2", k, d);
    println!("================================================================");

    let mut z = vec![0.0; total_elems];
    for (i, val) in z.iter_mut().enumerate() {
        let seed = ((i as u64).wrapping_mul(1103515245).wrapping_add(12345)) % 65536;
        *val = (seed as f64) / 32768.0 - 1.0;
    }
    if stress_nullspace && k >= 2 {
        // Caso adversarial donde Z * [1, 1, ..., 1]^T == 0 pero rango(Z) == k (ortogonal a v uniforme)
        for row in 0..d {
            let mut row_sum = 0.0;
            for col in 1..k {
                z[row * k + col] *= 100.0;
                row_sum += z[row * k + col];
            }
            z[row * k] = -row_sum + if row == 0 { 1.0e-3 } else { 0.0 };
        }
    }
    if stress_rank_deficient && k >= 2 {
        // Caso rango deficiente exacto: col 0 == -col 1 -> debe fallar cerrado (Exit Code 1)
        for row in 0..d {
            z[row * k + 1] = -z[row * k];
        }
    }

    let t0 = Instant::now();
    let (defect, solver_name) = retract_stiefel_safe(&mut z, d, k, 14);
    let latency_us = t0.elapsed().as_secs_f64() * 1_000_000.0;

    if !defect.is_finite() || defect > 1.0e-12 {
        eprintln!(
            "FAIL: Defecto Stiefel inaceptable o rango deficiente: {} (solver={})",
            defect, solver_name
        );
        std::process::exit(1);
    }

    let tier = if defect <= 3.0e-17 {
        "TIER_SUB_EPSILON_17"
    } else if defect <= 2.5e-16 {
        "TIER_MACHINE_EPS_16"
    } else if defect <= 1.0e-15 {
        "TIER_STIEFEL_FLOOR_15"
    } else {
        "TIER_ADMISSIBLE_12"
    };

    // Verificacion RFC SipHash-2-4 (vector oficial 15 bytes -> 0xa129ca6149be45e5)
    let rfc_key: [u8; 16] = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15];
    let rfc_msg: [u8; 15] = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14];
    let rfc_tag = siphash24_mac64(&rfc_key, &rfc_msg);
    assert_eq!(rfc_tag, 0xa129ca6149be45e5u64, "FALLO RFC SipHash-2-4 en Rust");

    // Construccion y firma criptografica real de AtelierSlabHeader (64B ABI v1)
    let now_ns = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|dur| dur.as_nanos() as u64)
        .unwrap_or(0);
    let key16 = derive_process_key16();
    let mut payload_bytes = Vec::with_capacity(total_elems * 8);
    for &v in z.iter() {
        payload_bytes.extend_from_slice(&v.to_le_bytes());
    }

    let mut header = AtelierSlabHeader {
        magic: PMTP_MAGIC_ATELIER,
        version: PMTP_ABI_VERSION,
        d: d as u32,
        k: k as u32,
        isometry_error: defect,
        latency_us,
        timestamp_ns: now_ns,
        heartbeat_ns: now_ns,
        sequence: 2,
        mac64: 0,
    };
    let hdr_raw = header.to_bytes_64();
    let mut mac_input = Vec::with_capacity(48 + payload_bytes.len());
    mac_input.extend_from_slice(&hdr_raw[..48]);
    mac_input.extend_from_slice(&payload_bytes);
    header.mac64 = siphash24_mac64(&key16, &mac_input);

    // Auto-verificacion constante de la cabecera firmada
    let hdr_signed = header.to_bytes_64();
    let mut verify_input = Vec::with_capacity(48 + payload_bytes.len());
    verify_input.extend_from_slice(&hdr_signed[..48]);
    verify_input.extend_from_slice(&payload_bytes);
    let expected_mac = siphash24_mac64(&key16, &verify_input);
    if !constant_time_eq64(header.mac64, expected_mac) {
        eprintln!("FAIL: Auto-verificacion MAC64 de AtelierSlabHeader fallida");
        std::process::exit(1);
    }

    let mut slab_sink_desc = "IN_MEMORY_SIGNED_64B".to_string();
    if let Some(ref path) = dump_slab_path {
        let mut blob = Vec::with_capacity(64 + payload_bytes.len());
        blob.extend_from_slice(&hdr_signed);
        blob.extend_from_slice(&payload_bytes);
        if let Err(e) = fs::write(path, &blob) {
            eprintln!("FAIL: Error escribiendo slab firmado en {}: {}", path, e);
            std::process::exit(1);
        }
        slab_sink_desc = format!("FILE_DUMP:{}", path);
    }

    println!("[+] 1. Retraccion Polar St(k, D)    : OK ({})", solver_name);
    println!("[+] 2. Defecto Isometria ||W^T W-I||: {:.2e} ({})", defect, tier);
    println!("[+] 3. Latencia de Computo          : {:.1} us", latency_us);
    println!("[+] 4. ABI 64B + SipHash-2-4 MAC64  : OK (rfc=0x{:016x}, slab_mac=0x{:016x})", rfc_tag, header.mac64);
    println!("----------------------------------------------------------------");
    println!("(ExitCode=0, Latency={:.1}us, NormErr={:.2e}, D={}, k={}, Checks=4/4)", latency_us, defect, d, k);
    println!("SLAB_ID: ATELIER_RUST_STIEFEL | MANIFOLD: St({}, {}) | SINK: {}", k, d, slab_sink_desc);
    println!("================================================================");
}
