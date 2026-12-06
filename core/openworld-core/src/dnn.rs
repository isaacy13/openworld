// SPDX-License-Identifier: Apache-2.0

//! OpenCV DNN sessions, for the `opencv` feature (decisions §22: Linux's engine).
//!
//! OpenCV 5.1.0 is built from pinned source by `scripts/build_opencv.py` and linked
//! statically, so there is no library file to find or hash at run time. A network is
//! read from the exact bytes whose SHA-256 the bundle checked, on OpenCV's own engine,
//! on the CPU. The calls are those `onnx_exec` makes of ONNX Runtime: build a session,
//! read its declared input size, run one picture.

use ndarray::Array4;
use std::ffi::{c_char, c_int, CStr};
use std::ptr::NonNull;

/// The provider a scan reports for this engine. It is the CPU.
pub const CPU_PROVIDER: &str = "OpenCvCpu";

#[repr(C)]
struct Net {
    _opaque: [u8; 0],
}

extern "C" {
    fn ow_dnn_last_error() -> *const c_char;
    fn ow_dnn_load(bytes: *const u8, len: usize) -> *mut Net;
    fn ow_dnn_free(net: *mut Net);
    fn ow_dnn_output_count(net: *const Net) -> usize;
    fn ow_dnn_output_name(net: *const Net, i: usize) -> *const c_char;
    fn ow_dnn_run(net: *mut Net, data: *const f32, n: c_int, c: c_int, h: c_int, w: c_int) -> c_int;
    fn ow_dnn_output(net: *const Net, i: usize, len: *mut usize) -> *const f32;
}

pub struct Session {
    net: NonNull<Net>,
    names: Vec<String>,
    input: Option<(u64, u64)>,
}

// A network is used by one caller at a time (`&mut self`); OpenCV allows moving it between threads.
unsafe impl Send for Session {}

impl Drop for Session {
    fn drop(&mut self) {
        unsafe { ow_dnn_free(self.net.as_ptr()) }
    }
}

/// OpenCV's message, first line only: it follows a sentence a person reads.
fn last_error() -> String {
    let text = unsafe { CStr::from_ptr(ow_dnn_last_error()) }.to_string_lossy().into_owned();
    text.lines().map(str::trim).find(|line| !line.is_empty()).unwrap_or("OpenCV gave no reason.").to_string()
}

/// A session read from `bytes`. OpenCV's engine runs on the CPU, so `accelerate` changes nothing.
pub fn session(bytes: &[u8], _accelerate: bool) -> Result<(Session, &'static str), String> {
    let net = NonNull::new(unsafe { ow_dnn_load(bytes.as_ptr(), bytes.len()) }).ok_or_else(last_error)?;
    let count = unsafe { ow_dnn_output_count(net.as_ptr()) };
    let names = (0..count).map(|i| unsafe { CStr::from_ptr(ow_dnn_output_name(net.as_ptr(), i)) }.to_string_lossy().into_owned()).collect();
    Ok((Session { net, names, input: crate::onnx_shape::input_size(bytes) }, CPU_PROVIDER))
}

impl Session {
    /// The fixed (height, width) the model declares for its picture.
    pub fn input_size(&self) -> Option<(u64, u64)> {
        self.input
    }

    /// Each output by name, in output order.
    pub fn run(&mut self, input: &Array4<f32>) -> Result<Vec<(String, Vec<f32>)>, String> {
        let input = input.as_standard_layout();
        let dims: Vec<c_int> =
            input.shape().iter().map(|&d| c_int::try_from(d).map_err(|_| "The picture is too large.")).collect::<Result<_, _>>()?;
        let data = input.as_slice().ok_or("The picture is not contiguous.")?;
        if unsafe { ow_dnn_run(self.net.as_ptr(), data.as_ptr(), dims[0], dims[1], dims[2], dims[3]) } != 0 {
            return Err(last_error());
        }
        let mut out = Vec::with_capacity(self.names.len());
        for (i, name) in self.names.iter().enumerate() {
            let mut len = 0usize;
            let ptr = unsafe { ow_dnn_output(self.net.as_ptr(), i, &mut len) };
            if ptr.is_null() {
                return Err(format!("The output {name} is missing."));
            }
            out.push((name.clone(), unsafe { std::slice::from_raw_parts(ptr, len) }.to_vec()));
        }
        Ok(out)
    }
}
