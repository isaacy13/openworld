// SPDX-License-Identifier: Apache-2.0

//! What the scan engine asks of a detector and embedder.
//!
//! The ONNX networks (`onnx_exec`) are one implementation. The synthetic
//! demo markers (`fixture`, a build feature) are the other. The engine does
//! not know which it has: gates, tracks, templates, and cards are the same.

use crate::geom::Rect;
use crate::quality::{self, Measured, Reject};
use image::RgbImage;

pub const PERCEPTION_ONNX: &str = "onnx";
pub const PERCEPTION_FIDUCIAL: &str = "fiducial-v1";

/// One face on one frame, in original-frame pixels.
#[derive(Clone, Debug)]
pub struct Detection {
    pub rect: Rect,
    /// Short side of the box on the image the detector read.
    pub det_short: u32,
    pub score: f32,
    /// Eyes, nose, mouth corners, on the original frame.
    pub landmarks: Option<[(f32, f32); 5]>,
}

/// A face ready for the embedder.
#[derive(Clone, Debug)]
pub enum Aligned {
    /// The 112 px crop aligned to the ArcFace template.
    Face(RgbImage),
    /// The pixels around a face, kept until the face is embedded. A track
    /// holds a few of these; the landmarks are read again and the crop is
    /// warped only for the frames that are still kept when the face leaves.
    Patch {
        /// Twice the face box, shrunk so the face is at most 224 px across.
        pixels: RgbImage,
        /// The face box and its five points, in `pixels`.
        rect: Rect,
        points: [(f32, f32); 5],
        /// The detector saw this face smaller than the crop: read its points again.
        reread: bool,
    },
    /// A demo marker, read from the pixels.
    Marker { id: u16, rect: Rect, frame: u64 },
}

/// Milliseconds for one detector pass at a size, and one embedding.
#[derive(Clone, Copy, Debug)]
pub struct Timing {
    pub detect_ms: f64,
    pub embed_ms: f64,
}

pub trait Perception {
    /// `onnx` or `fiducial-v1`, as a poster pack names it.
    fn kind(&self) -> &'static str;
    /// The execution provider that registered, as ONNX Runtime names it.
    fn provider(&self) -> &str;
    /// The smallest face, in detection-image pixels, the detector reliably finds.
    fn min_face_px(&self) -> u32;
    /// Detections at or above this score are matched to tracks first.
    fn high_score(&self) -> f32;
    /// A face is compared only at or above this detector score.
    fn compare_score(&self) -> f32;
    /// Embedding length.
    fn dim(&self) -> usize;
    fn detect(&mut self, frame: &RgbImage, det_long: u32) -> Result<Vec<Detection>, String>;
    /// The smallest face, in original-frame pixels, this perception compares.
    /// The networks use the size their bundle's curve was measured down to.
    fn compare_px(&self, bundle_px: u32) -> u32 {
        bundle_px
    }
    /// The hard quality gates. `compare_px` is the smallest face compared.
    fn assess(&self, frame: &RgbImage, det: &Detection, compare_px: u32) -> Result<Measured, Reject> {
        quality::assess(frame, det.rect, det.score, self.compare_score(), det.landmarks.as_ref(), compare_px)
    }
    /// `None` when the face cannot be aligned. It is then not compared.
    fn align(&mut self, frame: &RgbImage, det: &Detection, index: u64) -> Result<Option<Aligned>, String>;
    /// A unit vector, or an error from the runtime.
    fn embed(&mut self, aligned: &Aligned) -> Result<Vec<f32>, String>;
    /// The demo markers use their own measured cutoff.
    fn cutoff(&self, bundle_threshold: f32) -> f32 {
        bundle_threshold
    }
    /// Time the networks on this device at `det_long`.
    fn time(&mut self, det_long: u32) -> Option<Timing>;
}

/// The detection size: the original divided by a whole number, the largest
/// at which a face `compare_px` across in the original still reaches the
/// detector at `min_face_px` or more. Never below 640 px (or the original,
/// when it is smaller). A whole number, because then each detection pixel is
/// the plain average of a block of the frame, which is exact and cheap.
pub fn auto_long_side(original_long: u32, min_face_px: u32, compare_px: u32) -> u32 {
    let original_long = original_long.max(1);
    let by_face = (compare_px / min_face_px.max(1)).max(1);
    let by_floor = (original_long / 640).max(1);
    original_long.div_ceil(by_face.min(by_floor))
}

/// The detection size for a frame, for this perception and this bundle's compare size.
pub fn detection_long_side(perception: &dyn Perception, original_long: u32, bundle_compare_px: u32) -> u32 {
    auto_long_side(original_long, perception.min_face_px(), perception.compare_px(bundle_compare_px))
}

/// A vector the cutoff can be applied to: the right length, finite, unit length.
pub fn valid_vector(v: &[f32], dim: usize) -> bool {
    if v.len() != dim || v.iter().any(|x| !x.is_finite()) {
        return false;
    }
    let norm: f32 = v.iter().map(|x| x * x).sum::<f32>().sqrt();
    (norm - 1.0).abs() < 1e-3
}

pub fn normalize(v: &mut [f32]) -> bool {
    let norm: f32 = v.iter().map(|x| x * x).sum::<f32>().sqrt();
    if !(norm > 1e-6) || !norm.is_finite() {
        return false;
    }
    v.iter_mut().for_each(|x| *x /= norm);
    true
}

/// Cosine of two unit vectors of the same length. `None` when they are not.
pub fn cosine(a: &[f32], b: &[f32]) -> Option<f32> {
    if a.len() != b.len() || a.is_empty() {
        return None;
    }
    let dot: f32 = a.iter().zip(b).map(|(x, y)| x * y).sum();
    dot.is_finite().then_some(dot)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_smallest_compared_face_reaches_the_detector_at_its_minimum() {
        // A 48 px face reaches a detector that finds 24 px faces when the frame is halved.
        assert_eq!(auto_long_side(3840, 24, 48), 1920);
        assert_eq!(auto_long_side(1920, 24, 48), 960);
        // 12 megapixels, and an odd width: the last column is a narrower block.
        assert_eq!(auto_long_side(4032, 24, 48), 2016);
        assert_eq!(auto_long_side(1921, 24, 48), 961);
        // 720p halved is exactly the 640 floor. 1000 px halved would be under it.
        assert_eq!(auto_long_side(1280, 24, 48), 640);
        assert_eq!(auto_long_side(1000, 24, 48), 1000);
        // A bundle that compares from 112 px divides further: 4K by four, 1080p by three (the floor).
        assert_eq!(auto_long_side(3840, 28, 112), 960);
        assert_eq!(auto_long_side(1920, 28, 112), 640);
        // A small file is read at its own size, never enlarged.
        assert_eq!(auto_long_side(500, 28, 112), 500);
        assert_eq!(auto_long_side(4000, 112, 112), 4000);
        assert_eq!(auto_long_side(0, 28, 112), 1);
    }

    #[test]
    fn vectors_are_checked_before_a_cutoff_is_applied() {
        let mut v = vec![3.0, 4.0];
        assert!(!valid_vector(&v, 2));
        assert!(normalize(&mut v));
        assert!(valid_vector(&v, 2));
        assert!(!valid_vector(&v, 3));
        assert!(!valid_vector(&[f32::NAN, 1.0], 2));
        assert!(!normalize(&mut [0.0, 0.0]));
        assert_eq!(cosine(&v, &v).map(|c| (c * 1000.0).round()), Some(1000.0));
        assert_eq!(cosine(&v, &[1.0]), None);
        assert_eq!(cosine(&[], &[]), None);
    }
}

/// One face on a still, as a scan sees it: its box, what the gates said, and
/// its vector when it passed them. For measuring a bundle (`eval/`); a scan
/// itself goes through the engine.
#[derive(Clone, Debug, serde::Serialize)]
pub struct FaceVector {
    pub rect: Rect,
    pub det_short: u32,
    pub score: f32,
    /// Why the gates refused it, when they did.
    pub reject: Option<String>,
    pub embedding: Option<Vec<f32>>,
}

/// The faces on one still, through the same detection size, gates, alignment,
/// and embedder a scan uses.
pub fn face_vectors(perception: &mut dyn Perception, frame: &RgbImage, bundle_compare_px: u32) -> Result<Vec<FaceVector>, String> {
    let compare_px = perception.compare_px(bundle_compare_px);
    let det_long = detection_long_side(perception, frame.width().max(frame.height()), bundle_compare_px);
    let mut out = Vec::new();
    for det in perception.detect(frame, det_long)? {
        let mut face = FaceVector { rect: det.rect, det_short: det.det_short, score: det.score, reject: None, embedding: None };
        match perception.assess(frame, &det, compare_px) {
            Err(reject) => face.reject = Some(reject.copy().0.into()),
            Ok(_) => match perception.align(frame, &det, 0)? {
                None => face.reject = Some(Reject::Unaligned.copy().0.into()),
                Some(aligned) => {
                    let v = perception.embed(&aligned)?;
                    if valid_vector(&v, perception.dim()) {
                        face.embedding = Some(v);
                    } else {
                        face.reject = Some("face_unscored".into());
                    }
                }
            },
        }
        out.push(face);
    }
    Ok(out)
}
