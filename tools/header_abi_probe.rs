use std::mem::{align_of, size_of, MaybeUninit};
use std::ptr::addr_of;

#[repr(C, align(64))]
pub struct AtelierSlabHeader {
    pub magic: u32,
    pub version: u32,
    pub d: u32,
    pub k: u32,
    pub isometry_error: f64,
    pub latency_us: f64,
    pub timestamp_ns: u64,
    pub heartbeat_ns: u64,
    pub sequence: u64,
    pub mac64: u64,
}

const _: () = assert!(size_of::<AtelierSlabHeader>() == 64);
const _: () = assert!(align_of::<AtelierSlabHeader>() == 64);

macro_rules! field_offset {
    ($ty:ty, $field:ident) => {{
        let uninit = MaybeUninit::<$ty>::uninit();
        let base = uninit.as_ptr();
        unsafe { (addr_of!((*base).$field) as usize) - (base as usize) }
    }};
}

fn main() {
    println!(
        "{{\"lang\":\"rust\",\"sizeof\":{},\"alignof\":{},\"offsets\":{{\"magic\":{},\"version\":{},\"D\":{},\"k\":{},\"isometry_error\":{},\"latency_us\":{},\"timestamp_ns\":{},\"heartbeat_ns\":{},\"sequence\":{},\"mac64\":{}}}}}",
        size_of::<AtelierSlabHeader>(),
        align_of::<AtelierSlabHeader>(),
        field_offset!(AtelierSlabHeader, magic),
        field_offset!(AtelierSlabHeader, version),
        field_offset!(AtelierSlabHeader, d),
        field_offset!(AtelierSlabHeader, k),
        field_offset!(AtelierSlabHeader, isometry_error),
        field_offset!(AtelierSlabHeader, latency_us),
        field_offset!(AtelierSlabHeader, timestamp_ns),
        field_offset!(AtelierSlabHeader, heartbeat_ns),
        field_offset!(AtelierSlabHeader, sequence),
        field_offset!(AtelierSlabHeader, mac64),
    );
}
