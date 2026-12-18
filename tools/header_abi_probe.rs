use std::mem::{align_of, offset_of, size_of};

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

fn main() {
    println!(
        "{{\"lang\":\"rust\",\"sizeof\":{},\"alignof\":{},\"offsets\":{{\"magic\":{},\"version\":{},\"D\":{},\"k\":{},\"isometry_error\":{},\"latency_us\":{},\"timestamp_ns\":{},\"heartbeat_ns\":{},\"sequence\":{},\"mac64\":{}}}}}",
        size_of::<AtelierSlabHeader>(),
        align_of::<AtelierSlabHeader>(),
        offset_of!(AtelierSlabHeader, magic),
        offset_of!(AtelierSlabHeader, version),
        offset_of!(AtelierSlabHeader, d),
        offset_of!(AtelierSlabHeader, k),
        offset_of!(AtelierSlabHeader, isometry_error),
        offset_of!(AtelierSlabHeader, latency_us),
        offset_of!(AtelierSlabHeader, timestamp_ns),
        offset_of!(AtelierSlabHeader, heartbeat_ns),
        offset_of!(AtelierSlabHeader, sequence),
        offset_of!(AtelierSlabHeader, mac64),
    );
}
