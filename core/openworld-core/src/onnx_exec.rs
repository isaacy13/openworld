// SPDX-License-Identifier: Apache-2.0

//! ONNX Runtime sessions for a bundle whose weights are pinned and present.
//!
//! Each session is committed from the exact bytes whose SHA-256 was checked.
//! A session that does not load, or whose outputs are not SCRFD, YuNet,
//! ArcFace, or SFace, refuses the scan. An empty detection list is never
//! produced in that case.
//!
//! A detector exported with a fixed square input reads the detection image
//! letterboxed into it; a larger image is read twice, shrunk whole for large
//! faces and in overlapping tiles for small ones. A detector with a dynamic
//! input reads the detection image once, at its own size.
// Core ML reads checked packages, not ONNX bytes: the ONNX-only checks and the
// per-shape sessions are not used in that build.
#![cfg_attr(feature = "coreml", allow(dead_code))]

use crate::arcface::{self, CROP};
use crate::bundle::{Bundle, PathCheck};
use crate::geom::{self, FrameMap, Rect};
use crate::hardware::{execution_from_provider, Execution};
use crate::perception::{cosine, Aligned, Detection, Perception, Timing, PERCEPTION_ONNX};
use crate::scrfd::{self, nms, FaceBox, Letterbox};
use crate::yunet;
use image::imageops::{self, FilterType};
use image::RgbImage;
use ndarray::Array4;
// The engine the sessions come from (decisions §22): OpenCV DNN with the `opencv` feature,
// Core ML with `coreml`, else ONNX Runtime.
#[cfg(feature = "coreml")]
pub use crate::coreml::CPU_PROVIDER;
#[cfg(feature = "coreml")]
use crate::coreml::{session as new_session, Session};
#[cfg(feature = "opencv")]
pub use crate::dnn::CPU_PROVIDER;
#[cfg(feature = "opencv")]
use crate::dnn::{session as new_session, Session};
#[cfg(not(any(feature = "opencv", feature = "coreml")))]
use {crate::runtime::session as new_session, ort::session::Session, ort::value::TensorRef};
/// The provider name of the CPU, the path the curve is measured on.
#[cfg(not(any(feature = "opencv", feature = "coreml")))]
pub const CPU_PROVIDER: &str = "CPUExecutionProvider";

/// The chip family `provider` runs on (decisions §22): this build's system and processor, and
/// for a unit ONNX Runtime drives, the unit's maker. A curve covers only its family.
pub fn family(provider: &str) -> String {
    let system = format!("{}-{}", std::env::consts::OS, std::env::consts::ARCH);
    match unit_maker(provider) {
        Some(maker) => format!("{system}-{maker}"),
        None => system,
    }
}

/// OpenCV runs on the CPU, and Core ML's GPU is Apple's on every Apple build.
#[cfg(any(feature = "opencv", feature = "coreml"))]
fn unit_maker(_provider: &str) -> Option<String> {
    None
}

#[cfg(not(any(feature = "opencv", feature = "coreml")))]
fn unit_maker(provider: &str) -> Option<String> {
    (execution_from_provider(provider) != Execution::Cpu).then(|| crate::runtime::device_maker(provider))
}

/// Provider names this build can run the models on, CPU last.
pub fn available_providers() -> Vec<&'static str> {
    #[cfg(feature = "opencv")]
    let names = vec![CPU_PROVIDER];
    #[cfg(feature = "coreml")]
    let names = vec![crate::coreml::GPU_PROVIDER, CPU_PROVIDER];
    #[cfg(not(any(feature = "opencv", feature = "coreml")))]
    let names = crate::runtime::available_providers();
    names
}
use std::time::Instant;

/// SCRFD keeps a box at this score. Its outputs are already calibrated low.
const SCRFD_SCORE: f32 = 0.3;
/// YuNet keeps a box at this score. OpenCV's sample uses 0.9; the scan wants
/// fewer misses in the inventory, and the compare gate is stricter.
pub const YUNET_SCORE: f32 = 0.6;
/// Tiles share this many pixels, so a face cut by one tile is whole in the next.
const TILE_OVERLAP: u32 = 160;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum DetectorKind {
    /// RGB, `(pixel - 127.5) / 128`, six or nine outputs.
    Scrfd,
    /// BGR, raw pixels, twelve outputs named by stride.
    Yunet,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum EmbedderKind {
    /// RGB, `(pixel - 127.5) / 127.5`.
    ArcFace,
    /// RGB, raw pixels. That is how OpenCV's `FaceRecognizerSF` feeds it.
    SFace,
}

pub struct FaceModels {
    detector: Session,
    detector_kind: DetectorKind,
    /// The square the detector was exported with. `None` is a dynamic input.
    side: Option<u32>,
    /// The pinned detector read at each frame's own shape, when that was
    /// checked against the square reading at load. `None` reads squares.
    /// Core ML reads it from its own package, made from the same weights.
    own_shape: Option<OwnShape>,
    embedder: Session,
    embedder_kind: EmbedderKind,
    dim: usize,
    provider: &'static str,
}

/// Sessions of the pinned detector with its declared input size changed
/// (`onnx_shape`). The weights are the pinned ones.
struct OwnShape {
    model: Vec<u8>,
    accelerate: bool,
    /// The provider the scan reports. A session that lands on another is not used.
    provider: &'static str,
    /// One session for every shape. The CPU provider takes any size.
    free: Option<Session>,
    /// A session per frame shape, for providers that compile a fixed shape
    /// (Core ML, NNAPI). A video is one shape; the last few are kept.
    sized: Vec<((u32, u32), Session)>,
}

/// Frame shapes kept ready on a provider that needs fixed shapes.
const SIZED_SESSIONS: usize = 3;

impl OwnShape {
    /// The detector with its input size set free, kept only when it reads the
    /// square picture exactly as the pinned model does, and reads a picture of
    /// another shape into planes of that shape.
    fn checked(
        model: Vec<u8>,
        mut free: Session,
        accelerate: bool,
        provider: &'static str,
        pinned: &mut Session,
        side: u32,
    ) -> Option<Self> {
        if !side.is_multiple_of(64) {
            return None;
        }
        let picture = check_picture(side, side);
        let pinned_planes = run(pinned, &picture).ok()?;
        let free_planes = run(&mut free, &picture).ok()?;
        let same = pinned_planes.len() == free_planes.len()
            && pinned_planes.iter().zip(&free_planes).all(|((name, a), (other, b))| {
                name == other && a.len() == b.len() && a.iter().zip(b).all(|(x, y)| (x - y).abs() <= 1e-3 * (1.0 + x.abs()))
            });
        // Half the height is half the cells, on every plane.
        let half = run(&mut free, &check_picture(side, side / 2)).ok()?;
        let shaped = half.len() == pinned_planes.len() && half.iter().zip(&pinned_planes).all(|((_, h), (_, p))| h.len() * 2 == p.len());
        if !same || !shaped {
            return None;
        }
        // Core ML's free detector reads any size on the CPU, and a list of sizes on the GPU.
        let free = (provider == CPU_PROVIDER || cfg!(feature = "coreml")).then_some(free);
        Some(Self { model, accelerate, provider, free, sized: Vec::new() })
    }

    /// Whether one session reads every shape. When not, each new shape is a
    /// new session, and only frames are worth one.
    fn any_shape(&self) -> bool {
        self.free.is_some()
    }

    /// The session that reads a `w` x `h` picture. `None` when one cannot be built.
    fn session(&mut self, w: u32, h: u32) -> Option<&mut Session> {
        match self.sized_key(w, h) {
            None => self.free.as_mut(),
            Some(size) => self.sized_session(size),
        }
    }

    /// The size a session of its own reads a `w` x `h` picture at, when it needs one: every
    /// size when there is no free session.
    #[cfg(not(feature = "coreml"))]
    fn sized_key(&self, w: u32, h: u32) -> Option<(u32, u32)> {
        self.free.is_none().then_some((w, h))
    }

    /// Core ML's GPU detector: an instance per listed size. The CPU's reads any size in one.
    #[cfg(feature = "coreml")]
    fn sized_key(&self, w: u32, h: u32) -> Option<(u32, u32)> {
        self.free.as_ref()?.listed_size(w, h)
    }

    #[cfg(not(feature = "coreml"))]
    fn build(&self, (w, h): (u32, u32)) -> Option<Session> {
        let sized = crate::onnx_shape::with_input_size(&self.model, Some((w, h)))?;
        let (session, built_on) = new_session(&sized, self.accelerate).ok()?;
        // The report names one provider. A shape it will not build is read as squares.
        (built_on == self.provider).then_some(session)
    }

    #[cfg(feature = "coreml")]
    fn build(&self, _size: (u32, u32)) -> Option<Session> {
        self.free.as_ref()?.copy().ok()
    }

    fn sized_session(&mut self, size: (u32, u32)) -> Option<&mut Session> {
        if let Some(at) = self.sized.iter().position(|(kept, _)| *kept == size) {
            let last = self.sized.remove(at);
            self.sized.push(last);
        } else {
            let session = self.build(size)?;
            if self.sized.len() >= SIZED_SESSIONS {
                self.sized.remove(0);
            }
            self.sized.push((size, session));
        }
        self.sized.last_mut().map(|(_, session)| session)
    }
}

/// A fixed picture of noise for comparing two sessions. Not a face.
fn check_picture(w: u32, h: u32) -> Array4<f32> {
    let mut state = 0x2545_F491_4F6C_DD1Du64;
    Array4::from_shape_fn((1, 3, h as usize, w as usize), |_| {
        state ^= state << 13;
        state ^= state >> 7;
        state ^= state << 17;
        (state >> 56) as f32
    })
}

/// Load the bundle's detector and embedder from the bytes the catalog verified.
///
/// The scan path always runs the embedder on the CPU (`accelerate_embedder` false): the
/// cutoff was measured on CPU embeddings, and a provider that drifts would move scores
/// near it, while five embeddings a face cost little on the CPU. Only the bench sets it,
/// to measure how far an accelerated provider's embeddings drift from the CPU's.
pub fn load(bundle: &Bundle, accelerate: bool, accelerate_embedder: bool) -> Result<FaceModels, String> {
    let EngineModels { mut detector, provider, mut embedder, free_detector, model } =
        engine_models(bundle, accelerate, accelerate_embedder)?;
    let side = square_side(&detector);
    let detector_kind = check_detector(&mut detector, side.unwrap_or(640))?;
    let embedder_kind = if bundle.embedder.to_ascii_lowercase().starts_with("sface") { EmbedderKind::SFace } else { EmbedderKind::ArcFace };
    let dim = check_embedder(&mut embedder)?;
    let own_shape =
        side.zip(free_detector).and_then(|(side, free)| OwnShape::checked(model, free, accelerate, provider, &mut detector, side));
    Ok(FaceModels { detector, detector_kind, side, own_shape, embedder, embedder_kind, dim, provider })
}

/// The models a scan or a poster update runs (decisions §22). With `accelerate`, the fast
/// path: both models on the engine's fast unit, kept only when their outputs on fixed inputs
/// match those recorded with that path's curve. Otherwise, or when they do not, the CPU path.
/// The bench measures each provider as it is, with `load`.
pub fn load_path(bundle: &Bundle, accelerate: bool) -> Result<FaceModels, String> {
    if accelerate {
        if let Ok(mut fast) = load(bundle, true, true) {
            if execution_from_provider(fast.provider()) == Execution::Cpu {
                return Ok(fast);
            }
            let recorded = bundle.curve_for(fast.provider()).and_then(|curve| curve.check.clone());
            if recorded.zip(fast.path_check().ok()).is_some_and(|(recorded, now)| check_holds(&recorded, &now)) {
                return Ok(fast);
            }
        }
    }
    load(bundle, false, false)
}

/// Every this many-th detector output is recorded for the load-time check.
const CHECK_STRIDE: usize = 97;

/// Whether `now` is `recorded` within the core's tolerances (decisions §22): each detector
/// output within 1e-3 x (1 + |value|), each vector at a cosine of 0.99 or more.
pub fn check_holds(recorded: &PathCheck, now: &PathCheck) -> bool {
    let detector = recorded.detector.len() == now.detector.len()
        && !recorded.detector.is_empty()
        && recorded.detector.iter().zip(&now.detector).all(|(x, y)| (x - y).abs() <= 1e-3 * (1.0 + x.abs()));
    let embedder = recorded.embedder.len() == now.embedder.len()
        && !recorded.embedder.is_empty()
        && recorded.embedder.iter().zip(&now.embedder).all(|(a, b)| cosine(a, b).is_some_and(|c| c >= 0.99));
    detector && embedder
}

impl FaceModels {
    /// This path's outputs on fixed inputs: the detector on a picture of noise at its input
    /// size, and the embedder on the bench's synthetic crops.
    pub fn path_check(&mut self) -> Result<PathCheck, String> {
        let side = self.side.unwrap_or(640);
        let planes = run(&mut self.detector, &check_picture(side, side))?;
        let detector = planes.iter().flat_map(|(_, plane)| plane.iter().copied()).step_by(CHECK_STRIDE).collect();
        let embedder = crate::bench::crops().iter().map(|crop| self.embed(crop)).collect::<Result<_, _>>()?;
        Ok(PathCheck { detector, embedder })
    }
}

/// The engine's sessions of the bundle's models, and the detector that reads other sizes.
struct EngineModels {
    detector: Session,
    provider: &'static str,
    embedder: Session,
    /// The detector with its input size free, when the engine builds one.
    free_detector: Option<Session>,
    /// The detector's ONNX bytes, for engines that build a session a shape.
    model: Vec<u8>,
}

#[cfg(not(feature = "coreml"))]
fn engine_models(bundle: &Bundle, accelerate: bool, accelerate_embedder: bool) -> Result<EngineModels, String> {
    let detector_bytes = bundle.verified_bytes("detector").map_err(|err| err.text)?;
    let embedder_bytes = bundle.verified_bytes("embedder").map_err(|err| err.text)?;
    inline_only(&detector_bytes, "detector")?;
    inline_only(&embedder_bytes, "embedder")?;
    let (detector, provider) =
        new_session(&detector_bytes, accelerate).map_err(|err| format!("The detector did not load. Refusing. {err}"))?;
    let (embedder, _) =
        new_session(&embedder_bytes, accelerate_embedder).map_err(|err| format!("The embedder did not load. Refusing. {err}"))?;
    let free_detector = crate::onnx_shape::with_input_size(&detector_bytes, None)
        .and_then(|free| new_session(&free, accelerate).ok())
        .filter(|(_, built_on)| *built_on == provider)
        .map(|(session, _)| session);
    Ok(EngineModels { detector, provider, embedder, free_detector, model: detector_bytes })
}

/// Core ML reads packages made from the pinned weights and pinned themselves (decisions §22).
#[cfg(feature = "coreml")]
fn engine_models(bundle: &Bundle, accelerate: bool, accelerate_embedder: bool) -> Result<EngineModels, String> {
    let package = |role: &str, sizes: &str| bundle.verified_package(role, sizes).map_err(|err| err.text);
    let (detector, provider) = new_session(package("detector", "fixed")?.path(), accelerate)
        .map_err(|err| format!("The detector did not load. Refusing. {err}"))?;
    let (embedder, _) = new_session(package("embedder", "fixed")?.path(), accelerate_embedder)
        .map_err(|err| format!("The embedder did not load. Refusing. {err}"))?;
    // The GPU takes a list of sizes, not a range; the CPU takes any size.
    let free_detector = package("detector", if accelerate { "enum" } else { "any" })
        .ok()
        .and_then(|free| new_session(free.path(), accelerate).ok())
        .map(|(session, _)| session);
    Ok(EngineModels { detector, provider, embedder, free_detector, model: Vec::new() })
}

/// A model whose tensors name external data makes ONNX Runtime read those
/// files by path. Those bytes were never hashed. A model this cannot read is
/// refused too.
fn inline_only(bytes: &[u8], what: &str) -> Result<(), String> {
    match walk_proto(bytes, Proto::Model, 0) {
        Some(false) => Ok(()),
        Some(true) => Err(format!("The {what} keeps weights outside its file. Refusing.")),
        None => Err(format!("The {what} did not load. Refusing.")),
    }
}

/// The ONNX messages on the way to a tensor (onnx.proto field numbers).
#[derive(Clone, Copy, PartialEq)]
enum Proto {
    Model,
    Graph,
    Node,
    Attribute,
    Function,
    Training,
    Sparse,
    Tensor,
}

impl Proto {
    /// The message a length-delimited field holds, when it can lead to a tensor.
    fn child(self, field: u64) -> Option<Proto> {
        use Proto::*;
        match (self, field) {
            // ModelProto.graph, AttributeProto.g and .graphs, TrainingInfoProto.initialization and .algorithm.
            (Model, 7) | (Attribute, 6) | (Attribute, 11) | (Training, 1) | (Training, 2) => Some(Graph),
            (Model, 20) => Some(Training),
            (Model, 25) => Some(Function),
            // GraphProto.node, FunctionProto.node.
            (Graph, 1) | (Function, 7) => Some(Node),
            // NodeProto.attribute, FunctionProto.attribute_proto.
            (Node, 5) | (Function, 11) => Some(Attribute),
            // GraphProto.initializer, AttributeProto.t and .tensors, SparseTensorProto.values and .indices.
            (Graph, 5) | (Attribute, 5) | (Attribute, 10) | (Sparse, 1) | (Sparse, 2) => Some(Tensor),
            // GraphProto.sparse_initializer, AttributeProto.sparse_tensor and .sparse_tensors.
            (Graph, 15) | (Attribute, 22) | (Attribute, 23) => Some(Sparse),
            _ => None,
        }
    }
}

/// Whether any tensor under `proto` names external data. `None` when the bytes
/// are not a protobuf this can read.
fn walk_proto(mut bytes: &[u8], proto: Proto, depth: u32) -> Option<bool> {
    if depth > 64 {
        return None;
    }
    while !bytes.is_empty() {
        let key = varint(&mut bytes)?;
        let (field, wire) = (key >> 3, key & 7);
        match wire {
            0 => {
                // TensorProto.data_location: anything but DEFAULT.
                if varint(&mut bytes)? != 0 && proto == Proto::Tensor && field == 14 {
                    return Some(true);
                }
            }
            1 => bytes = bytes.get(8..)?,
            5 => bytes = bytes.get(4..)?,
            2 => {
                let len = usize::try_from(varint(&mut bytes)?).ok()?;
                let body = bytes.get(..len)?;
                bytes = &bytes[len..];
                // TensorProto.external_data.
                if proto == Proto::Tensor && field == 13 {
                    return Some(true);
                }
                if let Some(child) = proto.child(field) {
                    if walk_proto(body, child, depth + 1)? {
                        return Some(true);
                    }
                }
            }
            _ => return None,
        }
    }
    Some(false)
}

fn varint(bytes: &mut &[u8]) -> Option<u64> {
    let mut value = 0u64;
    for shift in (0..64).step_by(7) {
        let (&byte, rest) = bytes.split_first()?;
        *bytes = rest;
        value |= u64::from(byte & 0x7f) << shift;
        if byte & 0x80 == 0 {
            return Some(value);
        }
    }
    None
}

/// The square input a model was exported with, when its shape says so.
#[cfg(not(any(feature = "opencv", feature = "coreml")))]
fn square_side(session: &Session) -> Option<u32> {
    let shape = session.inputs().first()?.dtype().tensor_shape()?;
    if shape.len() == 4 && shape[2] > 0 && shape[2] == shape[3] && shape[2] <= 4096 {
        Some(shape[2] as u32)
    } else {
        None
    }
}

#[cfg(any(feature = "opencv", feature = "coreml"))]
fn square_side(session: &Session) -> Option<u32> {
    session.input_size().filter(|(h, w)| h == w && *h <= 4096).map(|(h, _)| h as u32)
}

fn check_detector(session: &mut Session, side: u32) -> Result<DetectorKind, String> {
    let outputs = run_zeros(session, side, side)?;
    match outputs.len() {
        6 | 9 if scrfd_shapes_fit(&outputs, side) => Ok(DetectorKind::Scrfd),
        12 if yunet_planes(&outputs).is_some() => Ok(DetectorKind::Yunet),
        _ => Err("The detector output was not recognized. Refusing.".into()),
    }
}

/// SCRFD's planes are scores, then boxes, then landmarks, stride 8 first. An
/// export in another order would decode to nothing and read as "no faces".
fn scrfd_shapes_fit(outputs: &[(String, Vec<f32>)], side: u32) -> bool {
    scrfd::STRIDES.iter().enumerate().all(|(level, stride)| {
        let cells = ((side / stride) * (side / stride) * scrfd::ANCHORS) as usize;
        outputs[level].1.len() == cells
            && outputs[level + 3].1.len() == cells * 4
            && (outputs.len() == 6 || outputs[level + 6].1.len() == cells * 10)
    })
}

fn check_embedder(session: &mut Session) -> Result<usize, String> {
    let outputs = run_zeros(session, CROP, CROP)?;
    match outputs.first() {
        Some((_, first)) if first.len() >= 128 && first.len() <= 4096 => Ok(first.len()),
        _ => Err("The embedder output was not recognized. Refusing.".into()),
    }
}

fn run_zeros(session: &mut Session, w: u32, h: u32) -> Result<Vec<(String, Vec<f32>)>, String> {
    let input = Array4::<f32>::zeros((1, 3, h as usize, w as usize));
    run(session, &input)
}

#[cfg(any(feature = "opencv", feature = "coreml"))]
fn run(session: &mut Session, input: &Array4<f32>) -> Result<Vec<(String, Vec<f32>)>, String> {
    session.run(input)
}

/// The size a picture already padded to `w` x `h` is read at: Core ML's GPU detector reads
/// a list of sizes, and a picture is padded to the smallest that holds it.
#[cfg(feature = "coreml")]
fn padded(session: &Session, w: u32, h: u32) -> Option<(u32, u32)> {
    session.padded(w, h)
}

#[cfg(not(feature = "coreml"))]
fn padded(_session: &Session, w: u32, h: u32) -> Option<(u32, u32)> {
    Some((w, h))
}

#[cfg(not(any(feature = "opencv", feature = "coreml")))]
fn run(session: &mut Session, input: &Array4<f32>) -> Result<Vec<(String, Vec<f32>)>, String> {
    let outputs =
        session.run(ort::inputs![TensorRef::from_array_view(input).map_err(|err| err.to_string())?]).map_err(|err| err.to_string())?;
    let mut planes = Vec::new();
    for (name, value) in &outputs {
        let (_shape, data) = value.try_extract_tensor::<f32>().map_err(|err| err.to_string())?;
        planes.push((name.to_string(), data.to_vec()));
    }
    Ok(planes)
}

/// YuNet names each output by kind and stride. Those names are the layout.
fn yunet_planes(outputs: &[(String, Vec<f32>)]) -> Option<yunet::Planes<'_>> {
    let find = |kind: &str, stride: u32| {
        let name = format!("{kind}_{stride}");
        outputs.iter().find(|(n, _)| *n == name).map(|(_, data)| data.as_slice())
    };
    let level = |kind: &str| -> Option<[&[f32]; 3]> { Some([find(kind, 8)?, find(kind, 16)?, find(kind, 32)?]) };
    Some(yunet::Planes { cls: level("cls")?, obj: level("obj")?, bbox: level("bbox")?, kps: level("kps")? })
}

impl FaceModels {
    /// Whether the detector reads a frame at the frame's own shape. When not,
    /// it reads squares and overlapping tiles, which is slower on large frames.
    pub fn reads_frame_shape(&self) -> bool {
        self.own_shape.is_some()
    }
}

impl Perception for FaceModels {
    fn kind(&self) -> &'static str {
        PERCEPTION_ONNX
    }

    fn provider(&self) -> &str {
        self.provider
    }

    fn min_face_px(&self) -> u32 {
        match self.detector_kind {
            // On LFW faces shrunk onto a frame, YuNet found 97 in 100 at 24 px,
            // and 92 at 20 px. `eval/` reports its recall by size on WIDER FACE.
            DetectorKind::Yunet => 24,
            DetectorKind::Scrfd => 24,
        }
    }

    fn high_score(&self) -> f32 {
        match self.detector_kind {
            DetectorKind::Yunet => 0.8,
            DetectorKind::Scrfd => 0.6,
        }
    }

    fn compare_score(&self) -> f32 {
        match self.detector_kind {
            DetectorKind::Yunet => 0.75,
            DetectorKind::Scrfd => 0.5,
        }
    }

    fn dim(&self) -> usize {
        self.dim
    }

    fn detect(&mut self, frame: &RgbImage, det_long: u32) -> Result<Vec<Detection>, String> {
        let (det_img, map) = geom::resize_long_side_smooth(frame, det_long);
        let faces = self.detect_on(&det_img)?;
        Ok(faces
            .into_iter()
            .filter_map(|face| {
                let rect = map.to_original(face.rect).clamp(frame.width(), frame.height())?;
                Some(Detection {
                    rect,
                    det_short: face.rect.short(),
                    score: face.score,
                    landmarks: face.landmarks.map(|points| map.points_to_original(points)),
                })
            })
            .collect())
    }

    /// Cuts out the pixels around the face and stops there: no network runs.
    /// A track offers many frames and keeps five, so the second look at the
    /// landmarks and the warp wait for `embed`.
    ///
    /// Landmarks found on a face the network saw under 112 px land several
    /// original pixels off; on 12-megapixel photos of LFW faces that cost
    /// about 0.02 of cosine. Those landmarks are read again near the face.
    fn align(&mut self, frame: &RgbImage, det: &Detection, _index: u64) -> Result<Option<Aligned>, String> {
        let Some(points) = det.landmarks else {
            return Ok(None);
        };
        if arcface::similarity(&points, &arcface::TEMPLATE_112).is_none() {
            return Ok(None);
        }
        let seen = self.network_short(det, frame);
        let reread = seen < det.rect.short() as f32 && seen < CROP as f32;
        Ok(patch_around(frame, det.rect, points, reread))
    }

    fn embed(&mut self, aligned: &Aligned) -> Result<Vec<f32>, String> {
        let warped;
        let face = match aligned {
            Aligned::Face(face) => face,
            Aligned::Patch { pixels, rect, points, reread } => {
                let read = if *reread { self.landmarks_in(pixels, *rect)? } else { None };
                // Points read again that cannot be warped fall back to the first reading.
                warped = read
                    .and_then(|points| arcface::warp_112(pixels, &points))
                    .or_else(|| arcface::warp_112(pixels, points))
                    .ok_or("The face could not be aligned. Refusing.")?;
                &warped
            }
            Aligned::Marker { .. } => return Err("The embedder was given a demo marker. Refusing.".into()),
        };
        let layout = match self.embedder_kind {
            EmbedderKind::ArcFace => Layout::RgbArcFace,
            EmbedderKind::SFace => Layout::RgbRaw,
        };
        let outputs = run(&mut self.embedder, &to_tensor(face, layout))?;
        let (_name, mut embedding) = outputs.into_iter().next().ok_or("The embedder returned nothing. Refusing.")?;
        crate::perception::normalize(&mut embedding);
        Ok(embedding)
    }

    fn time(&mut self, det_long: u32) -> Option<Timing> {
        self.timed(det_long).ok()
    }
}

impl FaceModels {
    /// `time`, with the reason a network did not run.
    pub(crate) fn timed(&mut self, det_long: u32) -> Result<Timing, String> {
        let frame = RgbImage::from_pixel(det_long, (det_long * 9 / 16).max(1), image::Rgb([96, 96, 96]));
        let face = Aligned::Face(RgbImage::from_pixel(CROP, CROP, image::Rgb([128, 128, 128])));
        // The first pass warms the runtime. The median of three follows.
        self.detect_on(&frame)?;
        self.embed(&face)?;
        let mut detect = Vec::new();
        let mut embed = Vec::new();
        for _ in 0..3 {
            let start = Instant::now();
            self.detect_on(&frame)?;
            detect.push(start.elapsed().as_secs_f64() * 1000.0);
            let start = Instant::now();
            self.embed(&face)?;
            embed.push(start.elapsed().as_secs_f64() * 1000.0);
        }
        detect.sort_by(f64::total_cmp);
        embed.sort_by(f64::total_cmp);
        Ok(Timing { detect_ms: detect[1], embed_ms: embed[1] })
    }
}

impl FaceModels {
    /// Faces on the detection image, in its pixels.
    fn detect_on(&mut self, image: &RgbImage) -> Result<Vec<FaceBox>, String> {
        let (w, h) = image.dimensions();
        if w == 0 || h == 0 {
            return Ok(Vec::new());
        }
        let whole = Rect { x: 0, y: 0, w, h };
        let Some(side) = self.side else {
            return self.faces_at_own_shape(image, false);
        };
        // A provider that compiles each shape reads a small patch in the pinned
        // square, unshrunk, instead of compiling a session for every face.
        if self.own_shape.as_ref().is_some_and(|own| own.any_shape() || w.max(h) > side) {
            match self.faces_near_and_far(image, side) {
                Ok(faces) => return Ok(faces),
                // A provider that will not build this shape: squares, from here on.
                Err(_) => self.own_shape = None,
            }
        }
        let fit = Letterbox::within(w, h, side);
        let square = letterbox_image(image, &fit, side);
        let mut faces = self.faces_in(&square, &fit, side, whole, (w, h))?;
        if fit.scale < 1.0 {
            for region in tiles(w, h, side) {
                let view = imageops::crop_imm(image, region.x, region.y, region.w, region.h).to_image();
                let tile_fit = Letterbox::within(region.w, region.h, side);
                let tile = letterbox_image(&view, &tile_fit, side);
                faces.extend(self.faces_in(&tile, &tile_fit, side, region, (w, h))?);
            }
            nms(&mut faces, 0.4);
        }
        Ok(faces)
    }

    /// One pass at the picture's own shape finds the small and middle faces.
    /// A face that fills a large picture is wider than the network can take
    /// in, so a picture larger than the size the detector was made for is
    /// also read shrunk to that size, as the square reading always did.
    ///
    /// A picture over `OWN_SHAPE_SIDE` on a side is read as a few overlapping
    /// parts of one shape, so the memory of a pass does not grow with the
    /// photo. A face too large for the overlap is one the shrunk reading finds.
    fn faces_near_and_far(&mut self, image: &RgbImage, side: u32) -> Result<Vec<FaceBox>, String> {
        let (w, h) = image.dimensions();
        let mut faces = Vec::new();
        for part in parts(w, h, OWN_SHAPE_SIDE, part_overlap(w, h)) {
            if (part.w, part.h) == (w, h) {
                faces = self.faces_at_own_shape(image, true)?;
                break;
            }
            let view = imageops::crop_imm(image, part.x, part.y, part.w, part.h).to_image();
            for mut face in self.faces_at_own_shape(&view, true)? {
                face.rect.x += part.x;
                face.rect.y += part.y;
                if let Some(points) = face.landmarks.as_mut() {
                    for point in points.iter_mut() {
                        *point = (point.0 + part.x as f32, point.1 + part.y as f32);
                    }
                }
                faces.push(face);
            }
        }
        if w.max(h) > side {
            let (small, map) = geom::resize_long_side_smooth(image, side);
            for face in self.faces_at_own_shape(&small, true)? {
                let rect = map.to_original(face.rect);
                if let Some(rect) = rect.clamp(w, h) {
                    faces.push(FaceBox { rect, score: face.score, landmarks: face.landmarks.map(|points| map.points_to_original(points)) });
                }
            }
            nms(&mut faces, 0.4);
        }
        Ok(faces)
    }

    /// Reads the picture once, at its own size padded to the largest stride:
    /// with the detector's own dynamic input, or with the pinned detector's
    /// input size set to this picture (`reshaped`).
    fn faces_at_own_shape(&mut self, image: &RgbImage, reshaped: bool) -> Result<Vec<FaceBox>, String> {
        let (w, h) = image.dimensions();
        let layout = self.layout();
        let (mut pw, mut ph) = (w.div_ceil(32) * 32, h.div_ceil(32) * 32);
        let outputs = if reshaped {
            let session = self.own_shape.as_mut().and_then(|own| own.session(pw, ph)).ok_or("The detector could not read this size.")?;
            (pw, ph) = padded(session, pw, ph).ok_or("The detector could not read this size.")?;
            run(session, &to_tensor_padded(image, pw, ph, layout))?
        } else {
            run(&mut self.detector, &to_tensor_padded(image, pw, ph, layout))?
        };
        let mut faces = self.decode(&outputs, pw, ph)?;
        faces.retain_mut(|face| {
            match source_rect(
                face.rect.x as f32,
                face.rect.y as f32,
                (face.rect.x + face.rect.w) as f32,
                (face.rect.y + face.rect.h) as f32,
                (w, h),
            ) {
                Some(rect) => {
                    face.rect = rect;
                    true
                }
                None => false,
            }
        });
        Ok(faces)
    }

    fn layout(&self) -> Layout {
        match self.detector_kind {
            DetectorKind::Scrfd => Layout::RgbScrfd,
            DetectorKind::Yunet => Layout::BgrRaw,
        }
    }

    fn decode(&self, outputs: &[(String, Vec<f32>)], w: u32, h: u32) -> Result<Vec<FaceBox>, String> {
        match self.detector_kind {
            DetectorKind::Scrfd => scrfd_faces(outputs, w, h),
            DetectorKind::Yunet => {
                let planes = yunet_planes(outputs)
                    .filter(|planes| yunet::fits(w, h, planes))
                    .ok_or("The detector output was not recognized. Refusing.")?;
                Ok(yunet::decode(w, h, &planes, YUNET_SCORE))
            }
        }
    }

    /// The short side of this face as the network saw it.
    fn network_short(&self, det: &Detection, frame: &RgbImage) -> f32 {
        // At its own shape the detection image is not shrunk again.
        if self.own_shape.is_some() {
            return det.det_short as f32;
        }
        let long = frame.width().max(frame.height()).max(1) as f32;
        let det_scale = det.det_short as f32 / det.rect.short().max(1) as f32;
        let det_long = long * det_scale;
        let input = self.side.map(|side| (side as f32 / det_long).min(1.0)).unwrap_or(1.0);
        det.det_short as f32 * input
    }

    /// Five landmarks from a second pass over the face's own neighbourhood of
    /// `frame`, twice the face across, where the network sees the face at up to
    /// half its input instead of shrunk with the whole frame.
    /// The five points of the face at `face`, read again on the patch cut around it.
    fn landmarks_in(&mut self, patch: &RgbImage, face: Rect) -> Result<Option<[(f32, f32); 5]>, String> {
        let faces = self.detect_on(patch)?;
        Ok(faces
            .into_iter()
            .filter_map(|found| {
                let overlap = found.rect.iou(face);
                (overlap >= 0.5).then_some((overlap, found.landmarks?))
            })
            .max_by(|a, b| a.0.total_cmp(&b.0))
            .map(|(_, points)| points))
    }

    /// Faces on one network input, in the detection image's pixels.
    /// A tile box that touches an inside edge of that tile is left to the
    /// neighbouring tile or the whole-image pass, where it is not cut.
    fn faces_in(&mut self, square: &RgbImage, fit: &Letterbox, side: u32, region: Rect, size: (u32, u32)) -> Result<Vec<FaceBox>, String> {
        let input = to_tensor(square, self.layout());
        let outputs = run(&mut self.detector, &input)?;
        let decoded = self.decode(&outputs, side, side)?;
        let tiled = region.w != size.0 || region.h != size.1;
        let mut out = Vec::new();
        for face in decoded {
            let map = |x: f32, y: f32| {
                ((x - fit.pad_x.round()) / fit.scale + region.x as f32, (y - fit.pad_y.round()) / fit.scale + region.y as f32)
            };
            let (x1, y1) = map(face.rect.x as f32, face.rect.y as f32);
            let (x2, y2) = map((face.rect.x + face.rect.w) as f32, (face.rect.y + face.rect.h) as f32);
            if tiled && touches_inner_edge((x1, y1, x2, y2), region, size) {
                continue;
            }
            let Some(rect) = source_rect(x1, y1, x2, y2, size) else {
                continue;
            };
            let landmarks = face.landmarks.map(|points| points.map(|(x, y)| map(x, y)));
            out.push(FaceBox { rect, score: face.score, landmarks });
        }
        Ok(out)
    }
}

fn scrfd_faces(planes: &[(String, Vec<f32>)], w: u32, h: u32) -> Result<Vec<FaceBox>, String> {
    if planes.len() != 6 && planes.len() != 9 {
        return Err("The detector output was not recognized. Refusing.".into());
    }
    let p = |i: usize| planes[i].1.as_slice();
    let kps = if planes.len() == 9 { [Some(p(6)), Some(p(7)), Some(p(8))] } else { [None, None, None] };
    Ok(scrfd::decode(w, h, [p(0), p(1), p(2)], [p(3), p(4), p(5)], kps, SCRFD_SCORE))
}

fn touches_inner_edge((x1, y1, x2, y2): (f32, f32, f32, f32), region: Rect, (w, h): (u32, u32)) -> bool {
    let margin = 2.0;
    (region.x > 0 && x1 <= region.x as f32 + margin)
        || (region.y > 0 && y1 <= region.y as f32 + margin)
        || (region.x + region.w < w && x2 >= (region.x + region.w) as f32 - margin)
        || (region.y + region.h < h && y2 >= (region.y + region.h) as f32 - margin)
}

fn source_rect(x1: f32, y1: f32, x2: f32, y2: f32, (w, h): (u32, u32)) -> Option<Rect> {
    let left = x1.clamp(0.0, w as f32);
    let top = y1.clamp(0.0, h as f32);
    let right = x2.clamp(0.0, w as f32);
    let bottom = y2.clamp(0.0, h as f32);
    let rw = (right - left).round();
    let rh = (bottom - top).round();
    if !(rw >= 1.0 && rh >= 1.0) {
        return None;
    }
    Some(Rect { x: left.round() as u32, y: top.round() as u32, w: rw as u32, h: rh as u32 })
}

/// The longest side read in one pass at the picture's own shape: about
/// 50 MB of input. A 12-megapixel photo at half size is one pass.
const OWN_SHAPE_SIDE: u32 = 2048;

/// How far the parts of a large picture overlap: wider than any face the
/// shrunk reading of the whole picture could miss (it finds a face from
/// about a twenty-third of the long side), with room to spare.
fn part_overlap(w: u32, h: u32) -> u32 {
    (w.max(h) / 16).max(TILE_OVERLAP)
}

/// Equal parts, as few as cover the picture with `overlap` between
/// neighbours, none over `side` on a side. One part when the picture fits.
fn parts(w: u32, h: u32, side: u32, overlap: u32) -> Vec<Rect> {
    let overlap = overlap.min(side / 2);
    let along = |length: u32| -> (u32, Vec<u32>) {
        if length <= side {
            return (length, vec![0]);
        }
        let count = (length - overlap).div_ceil(side - overlap);
        let part = (length + (count - 1) * overlap).div_ceil(count).min(side);
        let starts = (0..count).map(|i| (u64::from(i) * u64::from(length - part) / u64::from(count - 1)) as u32).collect();
        (part, starts)
    };
    let ((pw, xs), (ph, ys)) = (along(w), along(h));
    ys.iter().flat_map(|y| xs.iter().map(move |x| Rect { x: *x, y: *y, w: pw, h: ph })).collect()
}

/// Overlapping squares that cover a picture larger than the network input.
fn tiles(w: u32, h: u32, side: u32) -> Vec<Rect> {
    let starts = |length: u32| -> Vec<u32> {
        if length <= side {
            return vec![0];
        }
        let step = side.saturating_sub(TILE_OVERLAP).max(1);
        let mut out: Vec<u32> = (0..).map(|i| i * step).take_while(|start| start + side < length).collect();
        out.push(length - side);
        out
    };
    let mut out = Vec::new();
    for y in starts(h) {
        for x in starts(w) {
            out.push(Rect { x, y, w: side.min(w), h: side.min(h) });
        }
    }
    out
}

#[derive(Clone, Copy)]
enum Layout {
    RgbScrfd,
    RgbArcFace,
    RgbRaw,
    BgrRaw,
}

/// NCHW float input. One pass over the pixels, writing each plane in order.
/// A face wider than this in its patch is shrunk to it. The warp to 112 px
/// then halves the picture at most, which a two-by-two sample reads without
/// skipping pixels; a 600 px face warped directly would skip four in five.
const PATCH_FACE_PX: u32 = 224;

/// Twice the face box around its center, clipped to the frame, with the box
/// and points moved into it.
fn patch_around(frame: &RgbImage, face: Rect, points: [(f32, f32); 5], reread: bool) -> Option<Aligned> {
    let (w, h) = frame.dimensions();
    let reach = face.w.max(face.h);
    let (cx, cy) = (face.x + face.w / 2, face.y + face.h / 2);
    let (x0, y0) = (cx.saturating_sub(reach), cy.saturating_sub(reach));
    let (x1, y1) = ((cx + reach).min(w), (cy + reach).min(h));
    if x1 <= x0 || y1 <= y0 {
        return None;
    }
    let view = imageops::crop_imm(frame, x0, y0, x1 - x0, y1 - y0).to_image();
    let short = face.short().max(1);
    let (pixels, map) = if short > PATCH_FACE_PX {
        let long = view.width().max(view.height());
        let target = (u64::from(long) * u64::from(PATCH_FACE_PX)).div_ceil(u64::from(short)) as u32;
        geom::resize_long_side_smooth(&view, target.max(1))
    } else {
        (view, FrameMap::identity())
    };
    let (kx, ky) = (1.0 / map.det_to_orig_x, 1.0 / map.det_to_orig_y);
    let rect = Rect {
        x: ((face.x - x0) as f32 * kx).round() as u32,
        y: ((face.y - y0) as f32 * ky).round() as u32,
        w: ((face.w as f32 * kx).round() as u32).max(1),
        h: ((face.h as f32 * ky).round() as u32).max(1),
    };
    let points = points.map(|(x, y)| ((x - x0 as f32) * kx, (y - y0 as f32) * ky));
    Some(Aligned::Patch { pixels, rect, points, reread })
}

fn to_tensor(image: &RgbImage, layout: Layout) -> Array4<f32> {
    to_tensor_padded(image, image.width(), image.height(), layout)
}

/// The picture as a `pw` x `ph` NCHW tensor, black to the right and below.
/// Rows are written plane by plane straight from the picture's bytes.
fn to_tensor_padded(image: &RgbImage, pw: u32, ph: u32, layout: Layout) -> Array4<f32> {
    let (w, h) = image.dimensions();
    let (w, h, pw, ph) = (w.min(pw) as usize, h.min(ph) as usize, pw as usize, ph as usize);
    let plane = pw * ph;
    let (scale, offset, bgr) = match layout {
        Layout::RgbScrfd => (1.0 / 128.0, -127.5 / 128.0, false),
        Layout::RgbArcFace => (1.0 / 127.5, -1.0, false),
        Layout::RgbRaw => (1.0, 0.0, false),
        Layout::BgrRaw => (1.0, 0.0, true),
    };
    // Padding is a black pixel, which is `offset` after scaling.
    let mut data = vec![offset; 3 * plane];
    let (first, rest) = data.split_at_mut(plane);
    let (second, third) = rest.split_at_mut(plane);
    let (red, green, blue) = if bgr { (third, second, first) } else { (first, second, third) };
    let stride = image.width() as usize * 3;
    for (y, line) in image.as_raw().chunks_exact(stride.max(1)).take(h).enumerate() {
        let at = y * pw;
        let (r, g, b) = (&mut red[at..at + w], &mut green[at..at + w], &mut blue[at..at + w]);
        for (x, px) in line.chunks_exact(3).take(w).enumerate() {
            r[x] = f32::from(px[0]) * scale + offset;
            g[x] = f32::from(px[1]) * scale + offset;
            b[x] = f32::from(px[2]) * scale + offset;
        }
    }
    Array4::from_shape_vec((1, 3, ph, pw), data).expect("tensor shape matches its data")
}

/// The picture on a black square of side `dst`, shrunk by `fit.scale` with an
/// area filter and centered on `fit`'s pad. Every network pixel inside the
/// picture is a picture pixel.
fn letterbox_image(image: &RgbImage, fit: &Letterbox, dst: u32) -> RgbImage {
    let mut out = RgbImage::from_pixel(dst, dst, image::Rgb([0, 0, 0]));
    let (w, h) = image.dimensions();
    if w == 0 || h == 0 {
        return out;
    }
    let cw = ((w as f32 * fit.scale).round() as u32).clamp(1, dst);
    let ch = ((h as f32 * fit.scale).round() as u32).clamp(1, dst);
    let content = if (cw, ch) == (w, h) { image.clone() } else { imageops::resize(image, cw, ch, FilterType::Triangle) };
    let ox = (fit.pad_x.round().max(0.0) as u32).min(dst - cw);
    let oy = (fit.pad_y.round().max(0.0) as u32).min(dst - ch);
    imageops::replace(&mut out, &content, i64::from(ox), i64::from(oy));
    out
}

impl FrameMap {
    /// A detection-image point on the original frame. Landmarks are continuous
    /// coordinates from the image corner, so they scale with the image.
    pub fn point_to_original(self, (x, y): (f32, f32)) -> (f32, f32) {
        (x * self.det_to_orig_x, y * self.det_to_orig_y)
    }

    pub fn points_to_original(self, points: [(f32, f32); 5]) -> [(f32, f32); 5] {
        points.map(|p| self.point_to_original(p))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_load_time_check_holds_only_within_the_core_tolerances() {
        let recorded = PathCheck { detector: vec![0.0, 2.0, -1.5], embedder: vec![vec![1.0, 0.0], vec![0.6, 0.8]] };
        assert!(check_holds(&recorded, &recorded));
        // Within 1e-3 x (1 + |value|) on each output, and a cosine of 0.99 on each vector.
        let close = PathCheck { detector: vec![0.0009, 2.0029, -1.5024], embedder: vec![vec![0.99, 0.1], vec![0.6, 0.8]] };
        assert!(check_holds(&recorded, &close));
        let drifted = PathCheck { detector: vec![0.0, 2.0031, -1.5], ..recorded.clone() };
        assert!(!check_holds(&recorded, &drifted));
        let turned = PathCheck { embedder: vec![vec![0.9, 0.44], vec![0.6, 0.8]], ..recorded.clone() };
        assert!(!check_holds(&recorded, &turned));
        // Another shape, or nothing recorded, is never a match.
        assert!(!check_holds(&recorded, &PathCheck { detector: vec![0.0, 2.0], ..recorded.clone() }));
        assert!(!check_holds(&PathCheck::default(), &PathCheck::default()));
    }
    use image::Rgb;

    #[test]
    fn a_small_detection_image_reaches_the_network_without_holes() {
        // A 320 px detection image used to be spread over the 640 px input one
        // source pixel at a time, so every other row and column stayed black.
        let image = RgbImage::from_pixel(320, 240, Rgb([200, 180, 160]));
        let fit = Letterbox::fit(320, 240, 640);
        let square = letterbox_image(&image, &fit, 640);
        let (x0, y0) = (fit.pad_x.ceil() as u32, fit.pad_y.ceil() as u32);
        let (x1, y1) = ((640.0 - fit.pad_x).floor() as u32, (640.0 - fit.pad_y).floor() as u32);
        let holes = (y0..y1).flat_map(|y| (x0..x1).map(move |x| (x, y))).filter(|&(x, y)| square.get_pixel(x, y).0 == [0, 0, 0]).count();
        assert_eq!(holes, 0);
    }

    #[test]
    fn tensors_are_planar_in_the_model_channel_order() {
        let image = RgbImage::from_pixel(2, 1, Rgb([10, 20, 30]));
        let bgr = to_tensor(&image, Layout::BgrRaw);
        assert_eq!(bgr[[0, 0, 0, 1]], 30.0);
        assert_eq!(bgr[[0, 2, 0, 0]], 10.0);
        let arc = to_tensor(&image, Layout::RgbArcFace);
        assert!((arc[[0, 0, 0, 0]] - (10.0 - 127.5) / 127.5).abs() < 1e-6);
    }

    #[test]
    fn a_large_picture_is_read_in_equal_overlapping_parts() {
        // A 12-megapixel photo at half size is one pass.
        assert_eq!(parts(2016, 1512, OWN_SHAPE_SIDE, part_overlap(2016, 1512)).len(), 1);
        for (w, h) in [(4032u32, 3024u32), (6325, 4743), (2049, 100), (9000, 2048), (2304, 1728)] {
            let overlap = part_overlap(w, h);
            let all = parts(w, h, OWN_SHAPE_SIDE, overlap);
            assert!(all.len() > 1);
            let xs: Vec<(u32, u32)> = all.iter().map(|r| (r.x, r.w)).collect();
            let ys: Vec<(u32, u32)> = all.iter().map(|r| (r.y, r.h)).collect();
            for (mut spans, length) in [(xs, w), (ys, h)] {
                spans.sort_unstable();
                spans.dedup();
                // One shape, inside the picture, from edge to edge.
                assert!(spans.iter().all(|(_, size)| *size == spans[0].1 && *size <= OWN_SHAPE_SIDE));
                assert_eq!(spans[0].0, 0);
                assert_eq!(spans.last().map(|(start, size)| start + size), Some(length));
                // Neighbours share at least the overlap, so a face that wide is whole in one of them.
                assert!(spans.windows(2).all(|pair| pair[0].0 + pair[0].1 >= pair[1].0 + overlap));
            }
        }
    }

    #[test]
    fn a_point_scales_with_the_image() {
        let map = FrameMap::uniform(4.0);
        assert_eq!(map.point_to_original((2.5, 1.0)), (10.0, 4.0));
        assert_eq!(FrameMap::identity().point_to_original((3.0, 7.0)), (3.0, 7.0));
    }
}

#[cfg(test)]
mod session_tests {
    use super::*;
    #[cfg_attr(feature = "coreml", allow(unused_imports))]
    use crate::bundle::{load_bundle, tests::dev_bundle};
    use std::path::PathBuf;

    // Core ML reads packages, not these ONNX stubs.
    #[cfg(not(feature = "coreml"))]
    #[test]
    fn pinned_stub_models_load_from_their_verified_bytes() {
        let models = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("tests/models");
        let root = tempfile::tempdir().unwrap();
        let det = std::fs::read(models.join("detector.onnx")).unwrap();
        let emb = std::fs::read(models.join("embedder.onnx")).unwrap();
        let dir = dev_bundle(root.path(), "dev", 0.5, &[("detector", "det.onnx", &det), ("embedder", "emb.onnx", &emb)]);
        let bundle = load_bundle(&dir).unwrap();
        #[cfg(not(any(feature = "opencv", feature = "coreml")))]
        assert!(crate::runtime::linked(), "candidates: {:?}", crate::runtime::library_candidates());
        let result = load(&bundle, false, false);
        match result {
            Ok(mut face) => {
                assert_eq!(face.provider(), CPU_PROVIDER);
                assert!(face.detect(&RgbImage::from_pixel(48, 36, image::Rgb([12, 24, 36])), 640).unwrap().is_empty());
                assert!(face.dim() >= 128);
            }
            Err(message) => panic!("{message}"),
        }
    }

    /// The shipped Fast bundle keeps the fast path on this machine: its outputs match the check
    /// recorded with that path's curve (workflow coreml on the Macs, directml on Windows).
    #[cfg(any(feature = "coreml", feature = "directml"))]
    #[test]
    #[ignore = "needs the Fast bundle's weights (and on Apple its Core ML packages)"]
    fn the_fast_paths_check_holds_here() {
        let bundle = load_bundle(&PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../bundles/fast")).unwrap();
        let models = load_path(&bundle, true).unwrap();
        let provider = models.provider();
        assert_ne!(execution_from_provider(provider), Execution::Cpu, "{provider}");
        assert!(bundle.curve_for(provider).is_some(), "{provider}");
    }

    /// Where detection time goes on each path (workflow directml): `detect_on` for the
    /// detection pictures of 1080p, 4K and 12 MP frames, and its parts, the median of five;
    /// then the devices ONNX Runtime offers and the chip family they make.
    #[cfg(feature = "directml")]
    #[test]
    #[ignore = "needs the Fast bundle's weights and a DirectML device"]
    fn where_detection_time_goes() {
        let bundle = load_bundle(&PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../bundles/fast")).unwrap();
        let median = |stage: &mut dyn FnMut()| {
            stage();
            let mut ms: Vec<f64> = (0..5)
                .map(|_| {
                    let start = Instant::now();
                    stage();
                    start.elapsed().as_secs_f64() * 1000.0
                })
                .collect();
            ms.sort_by(f64::total_cmp);
            ms[2]
        };
        for accelerate in [true, false] {
            let mut models = load(&bundle, accelerate, accelerate).unwrap();
            let (side, layout) = (models.side.unwrap(), models.layout());
            println!("{} own_shape {}", models.provider(), models.own_shape.is_some());
            let square = Array4::<f32>::zeros((1, 3, side as usize, side as usize));
            println!("  model {side}x{side} {:.2} ms", median(&mut || drop(run(&mut models.detector, &square).unwrap())));
            for (w, h) in [(640, 360), (960, 540), (1008, 756)] {
                let picture = RgbImage::from_pixel(w, h, image::Rgb([96, 96, 96]));
                let (pw, ph) = (w.div_ceil(32) * 32, h.div_ceil(32) * 32);
                println!("  {w}x{h} detect_on {:.2} ms", median(&mut || drop(models.detect_on(&picture).unwrap())));
                let tensor = to_tensor_padded(&picture, pw, ph, layout);
                println!("    tensor {pw}x{ph} {:.2} ms", median(&mut || drop(to_tensor_padded(&picture, pw, ph, layout))));
                if let Some(session) = models.own_shape.as_mut().and_then(|own| own.session(pw, ph)) {
                    let outputs = run(session, &tensor).unwrap();
                    println!("    model {pw}x{ph} {:.2} ms", median(&mut || drop(run(session, &tensor).unwrap())));
                    println!("    decode {:.2} ms", median(&mut || drop(models.decode(&outputs, pw, ph).unwrap())));
                }
                if w.max(h) > side {
                    println!("    shrink to {side} {:.2} ms", median(&mut || drop(geom::resize_long_side_smooth(&picture, side))));
                }
            }
        }
        for device in ort::environment::Environment::current().unwrap().devices() {
            let hardware = device.hardware_device();
            println!("device {:?} {:?} {:?} {}", device.ep(), hardware.ty(), hardware.vendor(), hardware.id());
        }
        println!("family {}", family("DmlExecutionProvider"));
    }

    fn put_varint(out: &mut Vec<u8>, mut value: u64) {
        while value >= 0x80 {
            out.push(value as u8 | 0x80);
            value >>= 7;
        }
        out.push(value as u8);
    }

    /// A length-delimited field.
    fn field(number: u64, body: &[u8]) -> Vec<u8> {
        let mut out = Vec::new();
        put_varint(&mut out, number << 3 | 2);
        put_varint(&mut out, body.len() as u64);
        out.extend_from_slice(body);
        out
    }

    /// A varint field.
    fn number(number: u64, value: u64) -> Vec<u8> {
        let mut out = Vec::new();
        put_varint(&mut out, number << 3);
        put_varint(&mut out, value);
        out
    }

    /// A tensor whose data is in `w.bin`, the way `onnx.save_model` writes it.
    fn external_tensor() -> Vec<u8> {
        let entry = [field(1, b"location"), field(2, b"w.bin")].concat();
        [field(8, b"w"), field(13, &entry), number(14, 1)].concat()
    }

    fn external(model: &[u8]) -> Option<bool> {
        walk_proto(model, Proto::Model, 0)
    }

    #[test]
    fn external_data_is_found_wherever_a_tensor_can_be() {
        let models = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("tests/models");
        for file in ["detector.onnx", "embedder.onnx", "plate.onnx"] {
            assert_eq!(external(&std::fs::read(models.join(file)).unwrap()), Some(false), "{file}");
        }
        let tensor = external_tensor();
        let inline = [field(8, b"w"), number(2, 1), field(9, &[0u8; 8])].concat();
        // A graph initializer, and one that names only its location.
        let graph = |tensor: &[u8]| field(7, &field(5, tensor));
        assert_eq!(external(&[number(1, 8), graph(&tensor)].concat()), Some(true));
        assert_eq!(external(&graph(&[field(8, b"w"), number(14, 1)].concat())), Some(true));
        assert_eq!(external(&[number(1, 8), graph(&inline)].concat()), Some(false));
        // A sparse initializer's values.
        assert_eq!(external(&field(7, &field(15, &field(1, &tensor)))), Some(true));
        // An If node's branch is a graph inside a node attribute.
        let branch = field(6, &field(5, &tensor));
        assert_eq!(external(&field(7, &field(1, &field(5, &branch)))), Some(true));
        // A node attribute's tensor inside a model-local function.
        assert_eq!(external(&field(25, &field(7, &field(5, &field(5, &tensor))))), Some(true));
        // A function's own attribute default.
        assert_eq!(external(&field(25, &field(11, &field(5, &tensor)))), Some(true));
        // A training algorithm's graph.
        assert_eq!(external(&field(20, &field(2, &field(5, &tensor)))), Some(true));
        // External-looking bytes in a field that holds no tensor are not read as one.
        assert_eq!(external(&field(14, &field(13, b"x"))), Some(false));
        assert_eq!(external(b"this is not an onnx model"), None);
        assert_eq!(external(&[0x3a, 0x10, 0x00]), None, "a length past the end");
    }

    // Core ML reads packages, not these ONNX stubs.
    #[cfg(not(feature = "coreml"))]
    #[test]
    fn a_weight_with_external_data_is_refused_before_it_loads() {
        let models = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("tests/models");
        let root = tempfile::tempdir().unwrap();
        let det = std::fs::read(models.join("detector.onnx")).unwrap();
        let emb = [number(1, 8), field(7, &field(5, &external_tensor()))].concat();
        let dir = dev_bundle(root.path(), "dev", 0.5, &[("detector", "det.onnx", &det), ("embedder", "emb.onnx", &emb)]);
        std::fs::write(dir.join("weights/w.bin"), [0u8; 16]).unwrap();
        let bundle = load_bundle(&dir).unwrap();
        assert!(bundle.weights_ready);
        assert_eq!(load(&bundle, false, false).err().unwrap(), "The embedder keeps weights outside its file. Refusing.");
    }
}
