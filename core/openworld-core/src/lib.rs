// SPDX-License-Identifier: Apache-2.0

//! On-device scan for OpenWorld.
//!
//! Shells in `apple/`, `android/`, and `desktop/` call this library through
//! `ffi` (or, on a computer, link it directly). They do not detect, track, or
//! compare. The `openworld` CLI is a thin wrapper over the same calls.

// `!(x > 0.0)` is deliberate throughout: it is true for NaN, so a NaN refuses.
#![allow(clippy::neg_cmp_op_on_partial_ord)]
// A refusal is a whole report, so the shells read one shape either way.
#![allow(clippy::result_large_err)]

// The models run on OpenCV DNN (Linux), Core ML (Apple), or ONNX Runtime (the rest), decisions §22.
#[cfg(not(any(feature = "opencv", feature = "coreml", feature = "ort")))]
compile_error!("Build the core with an engine: `opencv` on Linux, `coreml` on Apple, `ort-dynamic` (or `ort`) elsewhere.");
#[cfg(all(feature = "opencv", feature = "coreml"))]
compile_error!("Build the core with one engine: `opencv` or `coreml`, not both.");

pub mod arcface;
pub mod bench;
pub mod bundle;
pub mod copy;
#[cfg(feature = "coreml")]
pub mod coreml;
pub mod decode;
#[cfg(feature = "opencv")]
pub mod dnn;
pub mod engine;
pub mod estimate;
pub mod ffi;
#[cfg(feature = "fixture")]
pub mod fixture;
pub mod geom;
pub mod hardware;
pub mod invoke;
pub mod legal;
#[cfg(feature = "fixture")]
pub mod measure;
#[cfg(feature = "network")]
pub mod net;
pub mod onnx_exec;
pub mod onnx_shape;
pub mod outdir;
pub mod perception;
pub mod posters;
pub mod quality;
pub mod report;
#[cfg(feature = "ort")]
pub mod runtime;
pub mod scan;
pub mod scrfd;
pub mod timeutil;
pub mod track;
pub mod update;
pub mod yunet;

pub use bundle::{load_bundles, Bundle};
pub use copy::Line;
pub use engine::{DecodeEnd, Engine, Event, StopFlag, StopReason};
pub use estimate::{Coverage, Device, Estimate};
pub use hardware::{execution_from_provider, Execution};
pub use posters::{load_pack, PosterPack};
pub use report::{ScanReport, Status, TrackStatus};
pub use scan::{delete_output, estimate_for, leave_prompt, media_warnings, scan_path, MediaFacts, ScanRequest};
