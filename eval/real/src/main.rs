// SPDX-License-Identifier: Apache-2.0

//! Measurement helper for `eval/real_faces.py`. It is not shipped.
//!
//! `vectors` prints, for each picture, every face the scan would see: its box,
//! what the quality gates said, and the vector it would compare. It goes
//! through the library's own decode, detection size, gates, alignment, and
//! embedder (`perception::face_vectors`), on the CPU, or with `--unit fast` on
//! the engine's fast unit for both models (decisions §22: a curve per path).
//!
//! A line of the list may end with a tab and a factor of its own. With
//! `--canvas WxH` the resized picture is laid in the middle of a gray frame of
//! that size, so a small face is detected the way a scan of a frame that big
//! would detect it: on the frame shrunk by the scan's own rule.
//!
//! `pack` turns a list of photos into a network poster pack bound to the
//! bundle's embedder. The shipping `openworld` command has no way to do that,
//! so a person cannot enroll a stranger's photo with it.

use image::RgbImage;
use openworld_core::bundle::{load_bundles, Bundle};
use openworld_core::decode::for_each_frame;
use openworld_core::geom::shrink_area;
use openworld_core::hardware::{execution_from_provider, Execution};
use openworld_core::onnx_exec::{self, FaceModels};
use openworld_core::perception::{detection_long_side, face_vectors, FaceVector, Perception};
use openworld_core::posters::{write_network_pack, MadeBy, Poster, PosterClass};
use openworld_core::quality::FACE_COMPARE_PX;
use serde_json::json;
use std::io::{BufRead, Write};
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime};

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let result = match args.first().map(String::as_str) {
        Some("vectors") => vectors(&args[1..]),
        Some("pack") => pack(&args[1..]),
        Some("check") => check(&args[1..]),
        _ => Err(
            "usage: openworld-eval vectors|pack|check --bundles DIR --bundle ID --list FILE [--enlarge F] [--canvas WxH] [--unit cpu|fast] ..."
                .into(),
        ),
    };
    if let Err(message) = result {
        eprintln!("{message}");
        std::process::exit(2);
    }
}

fn flag<'a>(args: &'a [String], name: &str) -> Option<&'a str> {
    args.iter().position(|a| a == name).and_then(|i| args.get(i + 1)).map(String::as_str)
}

fn bundle(args: &[String]) -> Result<Bundle, String> {
    let dir = flag(args, "--bundles").ok_or("--bundles is required")?;
    let id = flag(args, "--bundle").ok_or("--bundle is required")?;
    let all = load_bundles(Path::new(dir)).map_err(|line| line.text)?;
    all.into_iter().find(|b| b.id == id).ok_or_else(|| format!("{id} is not in the catalog"))
}

/// The bundle's networks on the CPU, or both on the engine's fast unit. A fast unit the
/// engine does not offer is refused, so a CPU run is never measured as the fast path.
fn models(bundle: &Bundle, args: &[String]) -> Result<FaceModels, String> {
    let fast = match flag(args, "--unit").unwrap_or("cpu") {
        "cpu" => false,
        "fast" => true,
        _ => return Err("--unit is cpu or fast".into()),
    };
    let models = onnx_exec::load(bundle, fast, fast)?;
    if fast && execution_from_provider(models.provider()) == Execution::Cpu {
        return Err(format!("The fast unit did not load: {} runs on the CPU.", models.provider()));
    }
    Ok(models)
}

fn enlarge_factor(args: &[String]) -> Result<f32, String> {
    let factor: f32 = flag(args, "--enlarge").unwrap_or("1").parse().map_err(|_| "bad --enlarge")?;
    if !(factor > 0.0 && factor <= 8.0) {
        return Err("--enlarge must be above 0 and at most 8".into());
    }
    Ok(factor)
}

/// The first picture of a file, the way the scan decodes it (turned upright).
fn first_frame(path: &Path) -> Option<RgbImage> {
    let mut first = None;
    for_each_frame(path, |_, frame| {
        first = Some(frame.clone());
        false
    })
    .ok()?;
    first
}

/// LFW faces are about 94 px. Enlarging the picture shows the embedder at its
/// best; shrinking it shows what a small face in a real frame gives.
fn resized(frame: RgbImage, factor: f32) -> RgbImage {
    if factor == 1.0 {
        return frame;
    }
    let w = (frame.width() as f32 * factor).round().max(1.0) as u32;
    let h = (frame.height() as f32 * factor).round().max(1.0) as u32;
    if factor < 1.0 {
        return shrink_area(&frame, w, h);
    }
    image::imageops::resize(&frame, w, h, image::imageops::FilterType::CatmullRom)
}

fn canvas_size(args: &[String]) -> Result<Option<(u32, u32)>, String> {
    let Some(text) = flag(args, "--canvas") else { return Ok(None) };
    let size = text.split_once('x').and_then(|(w, h)| Some((w.parse().ok()?, h.parse().ok()?)));
    match size {
        Some((w, h)) if (1..=8192).contains(&w) && (1..=8192).contains(&h) => Ok(Some((w, h))),
        _ => Err("--canvas is WIDTHxHEIGHT".into()),
    }
}

/// The picture in the middle of a gray frame. Returns the frame and where the picture went.
fn on_canvas(picture: RgbImage, canvas: Option<(u32, u32)>) -> (RgbImage, (u32, u32)) {
    let Some((w, h)) = canvas else { return (picture, (0, 0)) };
    if picture.width() > w || picture.height() > h {
        return (picture, (0, 0));
    }
    let mut frame = RgbImage::from_pixel(w, h, image::Rgb([118, 118, 118]));
    let at = ((w - picture.width()) / 2, (h - picture.height()) / 2);
    image::imageops::replace(&mut frame, &picture, at.0 as i64, at.1 as i64);
    (frame, at)
}

/// `reject` is the quality-gate code (`why_small`, `why_pose`, ...) or null when compared.
fn face_json(face: &FaceVector) -> serde_json::Value {
    json!({
        "rect": [face.rect.x, face.rect.y, face.rect.w, face.rect.h],
        "det_short": face.det_short,
        "score": face.score,
        "reject": face.reject,
        "embedding": face.embedding,
    })
}

fn vectors(args: &[String]) -> Result<(), String> {
    let bundle = bundle(args)?;
    let factor = enlarge_factor(args)?;
    let canvas = canvas_size(args)?;
    // The size the manifest asks for, not the size the published curve allows:
    // this is the tool that measures whether it holds.
    let compare_px = bundle.compare_face_px;
    let list = flag(args, "--list").ok_or("--list is required")?;
    let mut models = models(&bundle, args)?;
    let reader = std::io::BufReader::new(std::fs::File::open(list).map_err(|e| e.to_string())?);
    let stdout = std::io::stdout();
    let mut out = stdout.lock();
    for line in reader.lines() {
        let line = line.map_err(|e| e.to_string())?;
        let (name, own) = match line.trim().split_once('\t') {
            Some((name, factor)) => (name, Some(factor.parse::<f32>().map_err(|_| format!("bad factor: {line}"))?)),
            None => (line.trim(), None),
        };
        if name.is_empty() {
            continue;
        }
        let path = PathBuf::from(name);
        let row = match first_frame(&path) {
            None => json!({"path": path, "error": "decode"}),
            Some(picture) => {
                let (frame, at) = on_canvas(resized(picture, own.unwrap_or(factor)), canvas);
                let det_long = detection_long_side(&models, frame.width().max(frame.height()), compare_px);
                let faces = face_vectors(&mut models, &frame, compare_px)?;
                json!({
                    "path": path,
                    "width": frame.width(),
                    "height": frame.height(),
                    "picture_at": [at.0, at.1],
                    "compare_face_px": compare_px,
                    "detection_long_side": det_long,
                    "provider": models.provider(),
                    "faces": faces.iter().map(face_json).collect::<Vec<_>>(),
                })
            }
        };
        writeln!(out, "{row}").map_err(|e| e.to_string())?;
    }
    Ok(())
}

/// The path's outputs on fixed inputs, recorded with its curve for the load-time check
/// (decisions §22), and the provider they came from.
fn check(args: &[String]) -> Result<(), String> {
    let mut models = models(&bundle(args)?, args)?;
    let check = models.path_check()?;
    let family = openworld_core::onnx_exec::family(models.provider());
    println!("{}", json!({"provider": models.provider(), "family": family, "check": check}));
    Ok(())
}

/// The detected face nearest the middle of the picture. A poster photo, like
/// an LFW photo, centers its subject; a face beside it is someone else.
fn center_face(faces: Vec<FaceVector>, frame: &RgbImage) -> Option<FaceVector> {
    let (cx, cy) = (frame.width() as f64 / 2.0, frame.height() as f64 / 2.0);
    let distance = |f: &FaceVector| {
        let x = f.rect.x as f64 + f.rect.w as f64 / 2.0 - cx;
        let y = f.rect.y as f64 + f.rect.h as f64 / 2.0 - cy;
        x * x + y * y
    };
    faces.into_iter().min_by(|a, b| distance(a).total_cmp(&distance(b)))
}

/// Each line is `id <TAB> missing|wanted <TAB> title <TAB> photo`. The center
/// face of the photo is that poster's vector. A photo whose center face was
/// not compared is left out, and named in the output.
fn pack(args: &[String]) -> Result<(), String> {
    let bundle = bundle(args)?;
    let factor = enlarge_factor(args)?;
    let list = flag(args, "--list").ok_or("--list is required")?;
    let out = PathBuf::from(flag(args, "--out").ok_or("--out is required")?);
    let source = flag(args, "--source").unwrap_or("evaluation");
    let embedder = bundle
        .weights
        .iter()
        .find(|w| w.role == "embedder" && w.present)
        .map(|w| w.sha256.clone())
        .ok_or("the embedder weight is not installed")?;
    let mut models = models(&bundle, args)?;
    let mut posters = Vec::new();
    let mut left_out = Vec::new();
    let text = std::fs::read_to_string(list).map_err(|e| e.to_string())?;
    for line in text.lines().filter(|l| !l.trim().is_empty()) {
        let cols: Vec<&str> = line.split('\t').collect();
        let [id, class, title, photo] = cols[..] else {
            return Err(format!("bad line: {line}"));
        };
        let class = PosterClass::parse(class).ok_or_else(|| format!("bad class: {class}"))?;
        let Some(frame) = first_frame(Path::new(photo)) else {
            left_out.push(json!({"id": id, "reason": "decode"}));
            continue;
        };
        let frame = resized(frame, factor);
        // A poster photo keeps the full rule, as the update does.
        let faces = face_vectors(&mut models, &frame, FACE_COMPARE_PX)?;
        let face = center_face(faces, &frame);
        let Some(embedding) = face.as_ref().and_then(|f| f.embedding.clone()) else {
            let reason = face.and_then(|f| f.reject).unwrap_or_else(|| "no_face".into());
            left_out.push(json!({"id": id, "reason": reason}));
            continue;
        };
        posters.push(Poster {
            id: id.into(),
            class,
            title: title.into(),
            // An evaluation poster has no FBI page, so its card has no link.
            fbi_url: None,
            embedding: Some(embedding),
            image: None,
            image_sha256: None,
            photo_as_of: None,
            expires_at: None,
        });
    }
    let now = SystemTime::now();
    let made_by = MadeBy { embedder_sha256: &embedder, provider: models.provider() };
    let pack = write_network_pack(&out, "evaluation", source, made_by, posters, now, now + Duration::from_secs(30 * 86400))
        .map_err(|line| line.text)?;
    println!("{}", json!({"posters": pack.posters.len(), "left_out": left_out, "out": out}));
    Ok(())
}
