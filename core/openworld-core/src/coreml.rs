// SPDX-License-Identifier: Apache-2.0

//! Core ML sessions, for the `coreml` feature (decisions §22: Apple's engine).
//!
//! A model is a Core ML package `eval/coreml/convert.py` made from a pinned ONNX file, pinned
//! itself in the bundle and copied from the bytes the bundle checked (`Bundle::verified_package`).
//! The shim (`cpp/coreml.mm`) compiles it and runs it in fp32 on the CPU, or on the CPU and GPU:
//! on Apple's own Macs that path gives the same bytes on two chips and stays inside the
//! load-time tolerance of the reference. The calls are those `onnx_exec` makes of ONNX Runtime.

use ndarray::Array4;
use std::ffi::{c_char, c_int, CStr, CString};
use std::path::Path;
use std::ptr::NonNull;

/// The provider a scan reports on the CPU path.
pub const CPU_PROVIDER: &str = "CoreMlCpu";
/// The provider a scan reports on the fast path: the CPU and GPU.
pub const GPU_PROVIDER: &str = "CoreMlGpu";

#[repr(C)]
struct Model {
    _opaque: [u8; 0],
}

extern "C" {
    fn ow_cml_last_error() -> *const c_char;
    fn ow_cml_load(package: *const c_char, gpu: c_int) -> *mut Model;
    fn ow_cml_copy(model: *const Model) -> *mut Model;
    fn ow_cml_free(model: *mut Model);
    fn ow_cml_kind(model: *const Model) -> c_int;
    fn ow_cml_size_count(model: *const Model) -> usize;
    fn ow_cml_size(model: *const Model, i: usize, h: *mut c_int, w: *mut c_int);
    fn ow_cml_output_count(model: *const Model) -> usize;
    fn ow_cml_output_name(model: *const Model, i: usize) -> *const c_char;
    fn ow_cml_run(model: *mut Model, data: *const f32, n: c_int, c: c_int, h: c_int, w: c_int) -> c_int;
    fn ow_cml_output(model: *const Model, i: usize, len: *mut usize) -> *const f32;
}

/// The input sizes a model reads, as (height, width).
#[derive(Clone, Debug, PartialEq)]
enum Sizes {
    Fixed(u32, u32),
    Any,
    Listed(Vec<(u32, u32)>),
}

pub struct Session {
    model: NonNull<Model>,
    names: Vec<String>,
    sizes: Sizes,
}

// A model is used by one caller at a time (`&mut self`); Core ML allows moving it between threads.
unsafe impl Send for Session {}

impl Drop for Session {
    fn drop(&mut self) {
        unsafe { ow_cml_free(self.model.as_ptr()) }
    }
}

fn last_error() -> String {
    let text = unsafe { CStr::from_ptr(ow_cml_last_error()) }.to_string_lossy().into_owned();
    text.lines().map(str::trim).find(|line| !line.is_empty()).unwrap_or("Core ML gave no reason.").to_string()
}

/// A session of the package at `package`, on the CPU and GPU when `gpu`, else on the CPU only.
pub fn session(package: &Path, gpu: bool) -> Result<(Session, &'static str), String> {
    let path = CString::new(package.to_string_lossy().as_bytes()).map_err(|_| "The model path is not usable.")?;
    let model = NonNull::new(unsafe { ow_cml_load(path.as_ptr(), c_int::from(gpu)) }).ok_or_else(last_error)?;
    let ptr = model.as_ptr();
    let names = (0..unsafe { ow_cml_output_count(ptr) })
        .map(|i| unsafe { CStr::from_ptr(ow_cml_output_name(ptr, i)) }.to_string_lossy().into_owned())
        .collect();
    let listed: Vec<(u32, u32)> = (0..unsafe { ow_cml_size_count(ptr) })
        .map(|i| {
            let (mut h, mut w) = (0, 0);
            unsafe { ow_cml_size(ptr, i, &mut h, &mut w) };
            (h.max(0) as u32, w.max(0) as u32)
        })
        .collect();
    let sizes = match unsafe { ow_cml_kind(ptr) } {
        1 => Sizes::Any,
        // A list of one size is a fixed size.
        2 if listed.len() > 1 => Sizes::Listed(listed),
        _ => listed.first().map(|&(h, w)| Sizes::Fixed(h, w)).unwrap_or(Sizes::Any),
    };
    let session = Session { model, names, sizes };
    Ok((session, if gpu { GPU_PROVIDER } else { CPU_PROVIDER }))
}

impl Session {
    /// The fixed (height, width) the model declares for its picture.
    pub fn input_size(&self) -> Option<(u64, u64)> {
        match self.sizes {
            Sizes::Fixed(h, w) => Some((u64::from(h), u64::from(w))),
            _ => None,
        }
    }

    /// The size a `w` x `h` picture is padded to before this model reads it: itself, or the
    /// smallest listed size that holds it. `None` when no listed size does.
    pub fn padded(&self, w: u32, h: u32) -> Option<(u32, u32)> {
        match &self.sizes {
            Sizes::Listed(sizes) => padded_to(sizes, w, h),
            _ => Some((w, h)),
        }
    }

    /// The listed size a `w` x `h` picture is padded to, as `padded`; `None` for a model
    /// that takes a fixed size or any size.
    pub fn listed_size(&self, w: u32, h: u32) -> Option<(u32, u32)> {
        match &self.sizes {
            Sizes::Listed(sizes) => padded_to(sizes, w, h),
            _ => None,
        }
    }

    /// Another instance of this model, compiled once. On the GPU, Core ML readies a model for
    /// the size it last read: one instance kept to one size does not pay for switching.
    pub fn copy(&self) -> Result<Session, String> {
        let model = NonNull::new(unsafe { ow_cml_copy(self.model.as_ptr()) }).ok_or_else(last_error)?;
        Ok(Session { model, names: self.names.clone(), sizes: self.sizes.clone() })
    }

    /// Each output by name, in name order.
    pub fn run(&mut self, input: &Array4<f32>) -> Result<Vec<(String, Vec<f32>)>, String> {
        let input = input.as_standard_layout();
        let dims: Vec<c_int> =
            input.shape().iter().map(|&d| c_int::try_from(d).map_err(|_| "The picture is too large.")).collect::<Result<_, _>>()?;
        let data = input.as_slice().ok_or("The picture is not contiguous.")?;
        if unsafe { ow_cml_run(self.model.as_ptr(), data.as_ptr(), dims[0], dims[1], dims[2], dims[3]) } != 0 {
            return Err(last_error());
        }
        let mut out = Vec::with_capacity(self.names.len());
        for (i, name) in self.names.iter().enumerate() {
            let mut len = 0usize;
            let ptr = unsafe { ow_cml_output(self.model.as_ptr(), i, &mut len) };
            if ptr.is_null() {
                return Err(format!("The output {name} is missing."));
            }
            out.push((name.clone(), unsafe { std::slice::from_raw_parts(ptr, len) }.to_vec()));
        }
        Ok(out)
    }
}

/// The smallest of `sizes` (height, width) that holds a `w` x `h` picture, as (width, height).
fn padded_to(sizes: &[(u32, u32)], w: u32, h: u32) -> Option<(u32, u32)> {
    sizes.iter().filter(|&&(sh, sw)| sh >= h && sw >= w).min_by_key(|&&(sh, sw)| u64::from(sh) * u64::from(sw)).map(|&(sh, sw)| (sw, sh))
}

#[cfg(test)]
mod tests {
    use super::padded_to;

    #[test]
    fn a_picture_is_padded_to_the_smallest_listed_size_that_holds_it() {
        let sizes = [(640, 640), (320, 640), (544, 960), (960, 544), (2048, 2048)];
        assert_eq!(padded_to(&sizes, 640, 320), Some((640, 320)));
        assert_eq!(padded_to(&sizes, 960, 544), Some((960, 544)));
        // 320 x 224 fits 640 x 320 and 640 x 640; the smaller wins.
        assert_eq!(padded_to(&sizes, 320, 224), Some((640, 320)));
        // Taller than any portrait size but 2048: the catch-all.
        assert_eq!(padded_to(&sizes, 544, 1088), Some((2048, 2048)));
        assert_eq!(padded_to(&sizes, 2080, 64), None);
    }
}
