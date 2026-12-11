// SPDX-License-Identifier: Apache-2.0

//! A bundle is a folder: manifest, ONNX weights, a locked threshold, and a
//! one-line best-for. Add or remove a model by adding or removing a folder.
//!
//! Trust does not come from the folder vouching for itself:
//! - `official = true` holds only for a manifest whose bytes, and whose curves,
//!   are the ones this library was built with. Anything else must say it is
//!   unofficial.
//! - Each folder is named after its id, and an id appears once.
//! - Weight paths stay inside the folder. Each weight is pinned by SHA-256
//!   and license, and the bytes that were hashed are the bytes loaded.
//! - The threshold is a number between 0 and 1.

use crate::copy::{self, Line};
use crate::posters::sha256_hex;
use crate::quality::{FACE_COMPARE_PX, SMALLEST_COMPARE_PX};
use serde::{Deserialize, Serialize};
use std::fs;
use std::path::{Component, Path, PathBuf};

include!(concat!(env!("OUT_DIR"), "/official_bundles.rs"));

pub const FAST_ID: &str = "fast";

#[derive(Clone, Debug)]
pub struct WeightPin {
    pub role: String,
    pub name: String,
    pub version: String,
    pub sha256: String,
    pub license: String,
    pub path: String,
    pub present: bool,
}

/// A Core ML package made from a weight (`eval/coreml/convert.py`), pinned like the weight.
#[derive(Clone, Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PackagePin {
    pub role: String,
    /// The input sizes the package reads: `fixed`, `any`, or `enum` (a list).
    pub sizes: String,
    /// SHA-256 of the package's files' paths and SHA-256s, in path order (`package_digest`).
    pub sha256: String,
    pub path: String,
}

/// A checked copy of a Core ML package, in a private folder that lives as long as this.
#[derive(Debug)]
pub struct VerifiedPackage {
    _dir: tempfile::TempDir,
    path: PathBuf,
}

impl VerifiedPackage {
    pub fn path(&self) -> &Path {
        &self.path
    }
}

/// A path's outputs on fixed inputs, recorded on the device with its curve (decisions §22:
/// the load-time check). `onnx_exec::FaceModels::path_check` makes one.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PathCheck {
    /// Every `CHECK_STRIDE`-th detector output on a fixed picture of noise, outputs in order.
    pub detector: Vec<f32>,
    /// The embedder's vector of each fixed synthetic crop.
    pub embedder: Vec<Vec<f32>>,
}

/// What a bundle's measured curve says, when it has one.
#[derive(Clone, Debug, Default)]
pub struct Curve {
    pub picker_line: String,
    pub real_posters_allowed: bool,
    /// False match rate at the locked cutoff, and what it was measured on.
    pub fmr: Option<f64>,
    pub fmr_source: String,
    /// The smallest face, in original-frame pixels, the cutoff was measured
    /// on and held for. Absent when the curve did not measure small faces.
    pub compare_face_px: Option<u32>,
    /// The path's outputs on fixed inputs, when the curve recorded them.
    pub check: Option<PathCheck>,
}

#[derive(Clone, Debug)]
pub struct Bundle {
    pub id: String,
    pub name: String,
    pub version: String,
    pub official: bool,
    pub unofficial_notice: String,
    pub best_for: String,
    pub threshold: f32,
    /// The smallest face the manifest asks to compare. `compare_px` is what a scan uses.
    pub compare_face_px: u32,
    pub estimate_factor: f64,
    pub detector: String,
    pub detector_version: String,
    pub embedder: String,
    pub embedder_version: String,
    pub weights: Vec<WeightPin>,
    pub weights_ready: bool,
    /// The Core ML packages made from the weights, for Apple's engine.
    pub packages: Vec<PackagePin>,
    /// The curve of the path this build runs first (`on_path` gives a scan's).
    pub curve: Option<Curve>,
    /// Each curve with the provider of the path it was measured on; empty: any path.
    pub curves: Vec<(String, Curve)>,
    pub dir: PathBuf,
}

impl Bundle {
    pub fn preselected(&self) -> bool {
        self.id == FAST_ID
    }

    pub fn curve_exists(&self) -> bool {
        self.curve.is_some()
    }

    /// The curve measured on `provider`'s path (decisions §22). A curve describes only its path.
    pub fn curve_for(&self, provider: &str) -> Option<&Curve> {
        self.curves.iter().find(|(on, _)| on == provider || on.is_empty()).map(|(_, curve)| curve)
    }

    /// This bundle as a scan on `provider`'s path sees it: that path's curve, or none.
    pub fn on_path(&self, provider: &str) -> Bundle {
        Bundle { curve: self.curve_for(provider).cloned(), ..self.clone() }
    }

    /// The smallest face, in original-frame pixels, a scan compares. Under
    /// 112 px only as far down as this bundle's own curve measured the locked
    /// cutoff: a manifest cannot claim a size its curve does not hold.
    pub fn compare_px(&self) -> u32 {
        let measured = self.curve.as_ref().and_then(|c| c.compare_face_px).unwrap_or(FACE_COMPARE_PX);
        self.compare_face_px.max(measured).clamp(SMALLEST_COMPARE_PX, FACE_COMPARE_PX)
    }

    pub fn real_posters_allowed(&self) -> bool {
        self.official && self.curve.as_ref().is_some_and(|c| c.real_posters_allowed)
    }

    pub fn curve_line(&self) -> Line {
        match &self.curve {
            Some(curve) => Line::with("curve_measured", curve.picker_line.clone(), &[]),
            None => Line::of(copy::NOT_MEASURED),
        }
    }

    pub fn weight(&self, role: &str) -> Option<&WeightPin> {
        self.weights.iter().find(|w| w.role == role)
    }

    /// The weight's bytes, read once and checked against its pin. These are the
    /// bytes ONNX Runtime loads, so a file swapped after the check is not used.
    pub fn verified_bytes(&self, role: &str) -> Result<Vec<u8>, Line> {
        let pin = self.weights.iter().find(|w| w.role == role && w.present).ok_or_else(|| Line::of(copy::R_NO_WEIGHTS))?;
        let bytes = fs::read(self.dir.join(&pin.path)).map_err(|_| Line::of(copy::R_NO_WEIGHTS))?;
        if sha256_hex(&bytes) != pin.sha256.trim() {
            return Err(bundle_line("weight_hash", &self.id, "The bundle {id} weight hash does not match. Refusing."));
        }
        Ok(bytes)
    }

    /// The Core ML package for `role` that reads `sizes`: its files read once, checked against
    /// its pin, and written as read into a private folder, so the files Core ML compiles are
    /// the files that were hashed.
    pub fn verified_package(&self, role: &str, sizes: &str) -> Result<VerifiedPackage, Line> {
        let pin = self.packages.iter().find(|p| p.role == role && p.sizes == sizes).ok_or_else(|| Line::of(copy::R_NO_WEIGHTS))?;
        let files = package_files(&self.dir.join(&pin.path)).ok_or_else(|| Line::of(copy::R_NO_WEIGHTS))?;
        if package_digest(&files) != pin.sha256.trim() {
            return Err(bundle_line("weight_hash", &self.id, "The bundle {id} weight hash does not match. Refusing."));
        }
        let leaf = Path::new(&pin.path).file_name().ok_or_else(|| Line::of(copy::R_NO_WEIGHTS))?;
        let copy_failed = || Line::of(copy::R_NO_WEIGHTS);
        let dir = tempfile::tempdir().map_err(|_| copy_failed())?;
        let path = dir.path().join(leaf);
        for (name, bytes) in &files {
            let target = path.join(name);
            fs::create_dir_all(target.parent().ok_or_else(copy_failed)?).map_err(|_| copy_failed())?;
            fs::write(&target, bytes).map_err(|_| copy_failed())?;
        }
        Ok(VerifiedPackage { _dir: dir, path })
    }
}

/// Every file of a package folder as (path inside it with `/`, bytes), in path order. `None` when
/// the folder holds anything but folders and files, or a name that is not plain.
fn package_files(root: &Path) -> Option<Vec<(String, Vec<u8>)>> {
    fn walk(dir: &Path, prefix: &[String], out: &mut Vec<(Vec<String>, Vec<u8>)>) -> Option<()> {
        for entry in fs::read_dir(dir).ok()? {
            let entry = entry.ok()?;
            let name = entry.file_name().into_string().ok()?;
            let mut parts = prefix.to_vec();
            parts.push(name);
            let kind = entry.file_type().ok()?;
            if kind.is_dir() {
                walk(&entry.path(), &parts, out)?;
            } else if kind.is_file() {
                out.push((parts, fs::read(entry.path()).ok()?));
            } else {
                return None;
            }
        }
        Some(())
    }
    let mut files = Vec::new();
    walk(root, &[], &mut files)?;
    if files.is_empty() || files.iter().any(|(parts, _)| !inside(&parts.join("/"))) {
        return None;
    }
    // Part by part, as Python orders paths in `eval/coreml/convert.py`.
    files.sort_by(|a, b| a.0.cmp(&b.0));
    Some(files.into_iter().map(|(parts, bytes)| (parts.join("/"), bytes)).collect())
}

/// SHA-256 of `path sha256` lines, one a file in path order, joined by newlines (`convert.py`).
fn package_digest(files: &[(String, Vec<u8>)]) -> String {
    let lines: Vec<String> = files.iter().map(|(name, bytes)| format!("{name} {}", sha256_hex(bytes))).collect();
    sha256_hex(lines.join("\n").as_bytes())
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Manifest {
    schema: String,
    id: String,
    name: String,
    version: String,
    official: bool,
    #[serde(default)]
    unofficial: bool,
    #[serde(default)]
    unofficial_notice: String,
    best_for: String,
    threshold: f32,
    /// The smallest face to compare, in pixels across in the original file.
    #[serde(default = "full_compare_px")]
    compare_face_px: u32,
    estimate_factor: f64,
    #[serde(default)]
    curve: String,
    /// The provider of the path `curve` was measured on; empty: any path.
    #[serde(default)]
    curve_provider: String,
    /// The chip family `curve` was measured on (`onnx_exec::family`); empty: any family.
    #[serde(default)]
    curve_family: String,
    /// Each other path's curve (decisions §22).
    #[serde(default)]
    path_curve: Vec<PathCurve>,
    models: Models,
    #[serde(default)]
    files: Vec<WeightFile>,
    #[serde(default)]
    coreml: Vec<PackagePin>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct PathCurve {
    provider: String,
    #[serde(default)]
    family: String,
    curve: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Models {
    detector: String,
    detector_version: String,
    embedder: String,
    embedder_version: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct WeightFile {
    role: String,
    name: String,
    version: String,
    #[serde(default)]
    sha256: String,
    license: String,
    /// Where `scripts/fetch_weights.py` downloads the file. The library never fetches it.
    #[serde(default)]
    #[allow(dead_code)]
    url: String,
    path: String,
}

fn full_compare_px() -> u32 {
    FACE_COMPARE_PX
}

fn bundle_line(code: &str, id: &str, template: &str) -> Line {
    Line::with(code, template.replace("{id}", id), &[("bundle", id.into())])
}

/// Every bundle folder under `dir`, Fast first, then by id.
pub fn load_bundles(dir: &Path) -> Result<Vec<Bundle>, Line> {
    let mut dirs = Vec::new();
    for entry in fs::read_dir(dir).map_err(|_| Line::of(copy::R_CATALOG))? {
        let path = entry.map_err(|_| Line::of(copy::R_CATALOG))?.path();
        if path.join("manifest.toml").is_file() {
            dirs.push(path);
        }
    }
    dirs.sort();
    let mut bundles: Vec<Bundle> = Vec::new();
    for path in dirs {
        let bundle = load_bundle(&path)?;
        if bundles.iter().any(|b| b.id == bundle.id) {
            return Err(bundle_line("duplicate_bundle", &bundle.id, "Two bundle folders say they are {id}. Refusing."));
        }
        bundles.push(bundle);
    }
    // The bundle that will run is the first row. The rest stay in id order.
    bundles.sort_by_key(|bundle| !bundle.preselected());
    Ok(bundles)
}

pub fn load_bundle(dir: &Path) -> Result<Bundle, Line> {
    let manifest_path = dir.join("manifest.toml");
    let bytes = fs::read(&manifest_path).map_err(|_| Line::of(copy::R_CATALOG))?;
    let text = String::from_utf8(bytes.clone()).map_err(|_| Line::of(copy::R_CATALOG))?;
    let manifest: Manifest = toml::from_str(&text).map_err(|_| Line::of(copy::R_CATALOG))?;
    let id = manifest.id.clone();
    if manifest.schema != "openworld.bundle.v1" {
        return Err(Line::of(copy::R_CATALOG));
    }
    let folder = dir.file_name().map(|n| n.to_string_lossy().to_string()).unwrap_or_default();
    if folder != id || id.is_empty() || !id.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '-') {
        return Err(bundle_line("bundle_folder", &id, "The bundle {id} is not in a folder of that name. Refusing."));
    }
    if !(manifest.threshold > 0.0 && manifest.threshold < 1.0) || !(manifest.estimate_factor > 0.0) {
        return Err(bundle_line("bundle_threshold", &id, "The bundle {id} threshold is not between 0 and 1. Refusing."));
    }
    if !(SMALLEST_COMPARE_PX..=FACE_COMPARE_PX).contains(&manifest.compare_face_px) {
        return Err(bundle_line("bundle_compare_size", &id, "The bundle {id} compare size is not between 32 and 112 pixels. Refusing."));
    }
    let named = std::iter::once((manifest.curve_provider.as_str(), manifest.curve_family.as_str(), manifest.curve.as_str()))
        .chain(manifest.path_curve.iter().map(|c| (c.provider.as_str(), c.family.as_str(), c.curve.as_str())))
        .filter(|(_, _, file)| !file.is_empty());
    let curve_files: Vec<NamedCurve> =
        named.map(|(provider, family, file)| NamedCurve { provider, family, file, bytes: curve_bytes(dir, file) }).collect();
    if manifest.official && !pinned_official(&id, &bytes, &curve_files) {
        return Err(bundle_line(
            "not_official",
            &id,
            "The bundle {id} says it is official, but it is not the manifest this build trusts. Refusing.",
        ));
    }
    // A replaced official folder must not pass as the bundle the shells pre-select.
    if !manifest.official && OFFICIAL_BUNDLES.iter().any(|(pin_id, _, _)| *pin_id == id) {
        return Err(bundle_line("reserved_id", &id, "The bundle {id} is not official, but uses an official bundle's name. Refusing."));
    }
    if !manifest.official && (!manifest.unofficial || !manifest.unofficial_notice.to_ascii_lowercase().contains("unofficial")) {
        return Err(bundle_line("unofficial_unstated", &id, "Bundle {id} is unofficial and the manifest does not say so. Refusing."));
    }
    let mut weights = Vec::new();
    for file in &manifest.files {
        if !inside(&file.path) {
            return Err(bundle_line("weight_path", &id, "A bundle {id} weight is outside its folder. Refusing."));
        }
        let path = dir.join(&file.path);
        let present = path.is_file();
        if present {
            if license_forbids_shipping(&file.license) {
                return Err(bundle_line("research_only", &id, "The bundle {id} weight license does not allow shipping it. Refusing."));
            }
            if file.sha256.trim().len() != 64 {
                return Err(bundle_line("unpinned_weight", &id, "Bundle {id} has a weight file with no pinned SHA-256. Refusing."));
            }
        }
        weights.push(WeightPin {
            role: file.role.clone(),
            name: file.name.clone(),
            version: file.version.clone(),
            sha256: file.sha256.trim().to_string(),
            license: file.license.clone(),
            path: file.path.clone(),
            present,
        });
    }
    for package in &manifest.coreml {
        if !inside(&package.path) {
            return Err(bundle_line("weight_path", &id, "A bundle {id} weight is outside its folder. Refusing."));
        }
        if package.sha256.trim().len() != 64 {
            return Err(bundle_line("unpinned_weight", &id, "Bundle {id} has a weight file with no pinned SHA-256. Refusing."));
        }
    }
    let has = |role: &str| weights.iter().any(|w| w.role == role && w.present);
    let weights_ready = has("detector") && has("embedder");
    // A curve covers only the chip family it was measured on (decisions §22): on another, its
    // path reads Not measured yet.
    let curves: Vec<(String, Curve)> = curve_files
        .iter()
        .filter(|named| named.family.is_empty() || named.family == crate::onnx_exec::family(named.provider))
        .filter_map(|named| Some((named.provider.to_string(), read_curve(named.bytes.as_deref()?)?)))
        .collect();
    // The listing shows the curve of the first path this build can run that has one.
    let curve = crate::onnx_exec::available_providers()
        .into_iter()
        .find_map(|provider| curves.iter().find(|(on, _)| on == provider || on.is_empty()))
        .map(|(_, curve)| curve.clone());
    Ok(Bundle {
        id,
        name: manifest.name,
        version: manifest.version,
        official: manifest.official,
        unofficial_notice: manifest.unofficial_notice,
        best_for: manifest.best_for,
        threshold: manifest.threshold,
        compare_face_px: manifest.compare_face_px,
        estimate_factor: manifest.estimate_factor,
        detector: manifest.models.detector,
        detector_version: manifest.models.detector_version,
        embedder: manifest.models.embedder,
        embedder_version: manifest.models.embedder_version,
        weights,
        weights_ready,
        packages: manifest.coreml,
        curve,
        curves,
        dir: dir.to_path_buf(),
    })
}

/// A relative path made only of names: no `..`, no root, no drive.
fn inside(path: &str) -> bool {
    !path.is_empty() && Path::new(path).components().all(|c| matches!(c, Component::Normal(_)))
}

/// The manifest is the one this build pinned, and each curve it names is the pinned file, or
/// is missing as it was at build time.
/// A curve the manifest names: the path and chip family it describes, and its bytes.
struct NamedCurve<'a> {
    provider: &'a str,
    family: &'a str,
    file: &'a str,
    bytes: Option<Vec<u8>>,
}

fn pinned_official(id: &str, manifest: &[u8], curves: &[NamedCurve]) -> bool {
    OFFICIAL_BUNDLES.iter().any(|(pin_id, manifest_sha, curve_shas)| {
        *pin_id == id
            && *manifest_sha == sha256_hex(manifest)
            && curves.iter().all(|named| {
                let pinned = curve_shas.iter().find(|(name, _)| *name == named.file).map(|(_, sha)| *sha);
                named.bytes.as_deref().map(sha256_hex).as_deref() == pinned
            })
    })
}

/// The curve travels with its bundle folder. A path outside it is not read.
fn curve_bytes(dir: &Path, curve: &str) -> Option<Vec<u8>> {
    if !inside(curve) {
        return None;
    }
    fs::read(dir.join(curve)).ok()
}

fn read_curve(bytes: &[u8]) -> Option<Curve> {
    let value: serde_json::Value = serde_json::from_slice(bytes).ok()?;
    if value.get("schema").and_then(|v| v.as_str()) != Some("openworld.curve.v1") {
        return None;
    }
    let chance = value.get("chance");
    Some(Curve {
        picker_line: value.get("picker_line").and_then(|v| v.as_str()).unwrap_or("Curve file present.").to_string(),
        real_posters_allowed: value.get("real_posters_allowed").and_then(|v| v.as_bool()).unwrap_or(false),
        fmr: chance.and_then(|c| c.get("fmr_at_cutoff")).and_then(|v| v.as_f64()).filter(|f| f.is_finite() && *f >= 0.0),
        fmr_source: chance.and_then(|c| c.get("source")).and_then(|v| v.as_str()).unwrap_or("").to_string(),
        compare_face_px: value
            .get("small_faces")
            .and_then(|s| s.get("compare_face_px"))
            .and_then(|v| v.as_u64())
            .and_then(|px| u32::try_from(px).ok()),
        check: value.pointer("/hardware/vectors_made_on/check").and_then(|check| serde_json::from_value(check.clone()).ok()),
    })
}

pub fn row_json(bundle: &Bundle) -> serde_json::Value {
    serde_json::json!({
        "id": bundle.id,
        "name": bundle.name,
        "version": bundle.version,
        "best_for": bundle.best_for,
        "preselected": bundle.preselected(),
        "curve_exists": bundle.curve_exists(),
        "curve_line": bundle.curve_line(),
        "real_posters_allowed": bundle.real_posters_allowed(),
        "weights_ready": bundle.weights_ready,
        "official": bundle.official,
        "unofficial_notice": (!bundle.official).then_some(&bundle.unofficial_notice),
        "detector": bundle.detector,
        "embedder": bundle.embedder,
    })
}

/// InsightFace zoo files say non-commercial research only. Those bytes are not an official bundle.
pub fn license_forbids_shipping(license: &str) -> bool {
    let text = license.to_ascii_lowercase();
    text.contains("non-commercial") || text.contains("noncommercial") || text.contains("research only") || text.contains("research-only")
}

#[cfg(test)]
pub(crate) mod tests {
    use super::*;

    /// A developer bundle in `root/<id>`, labeled unofficial, with these weight files.
    /// A copy of a folder tree, for catalogs built from the shipped bundles.
    pub fn copy_dir(from: &Path, to: &Path) {
        fs::create_dir_all(to).unwrap();
        for entry in fs::read_dir(from).unwrap().flatten() {
            if entry.file_type().unwrap().is_dir() {
                copy_dir(&entry.path(), &to.join(entry.file_name()));
            } else {
                fs::copy(entry.path(), to.join(entry.file_name())).unwrap();
            }
        }
    }

    pub fn dev_bundle(root: &Path, id: &str, threshold: f32, files: &[(&str, &str, &[u8])]) -> PathBuf {
        let dir = root.join(id);
        fs::create_dir_all(dir.join("weights")).unwrap();
        let mut manifest = format!(
            "schema = \"openworld.bundle.v1\"\nid = \"{id}\"\nname = \"Dev\"\nversion = \"0\"\nofficial = false\nunofficial = true\nunofficial_notice = \"Unofficial developer bundle.\"\nbest_for = \"Tests.\"\nthreshold = {threshold}\nestimate_factor = 1.0\n\n[models]\ndetector = \"YuNet\"\ndetector_version = \"t\"\nembedder = \"SFace\"\nembedder_version = \"t\"\n"
        );
        for (role, file, bytes) in files {
            fs::write(dir.join("weights").join(file), bytes).unwrap();
            manifest.push_str(&format!(
                "\n[[files]]\nrole = \"{role}\"\nname = \"{file}\"\nversion = \"t\"\nsha256 = \"{}\"\nlicense = \"Apache-2.0\"\npath = \"weights/{file}\"\n",
                sha256_hex(bytes)
            ));
        }
        fs::write(dir.join("manifest.toml"), manifest).unwrap();
        dir
    }

    fn edit(dir: &Path, from: &str, to: &str) {
        let path = dir.join("manifest.toml");
        let text = fs::read_to_string(&path).unwrap().replace(from, to);
        fs::write(path, text).unwrap();
    }

    /// The paths and chip families Fast's shipped curves cover (decisions §22).
    pub(crate) const FAST_MEASURED: &[(&str, &str)] = &[
        ("OpenCvCpu", "linux-x86_64"),
        ("CoreMlGpu", "macos-aarch64"),
        ("CoreMlCpu", "macos-aarch64"),
        ("DmlExecutionProvider", "windows-x86_64-nvidia"),
        ("CPUExecutionProvider", "windows-x86_64"),
    ];

    /// Whether this build runs a path Fast has a curve for, on its chip family.
    pub(crate) fn fast_measured_here() -> bool {
        crate::onnx_exec::available_providers()
            .into_iter()
            .any(|provider| FAST_MEASURED.contains(&(provider, crate::onnx_exec::family(provider).as_str())))
    }

    #[test]
    fn each_shipped_curve_is_named_with_the_family_it_records() {
        let dir = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../bundles/fast");
        let manifest: Manifest = toml::from_str(&fs::read_to_string(dir.join("manifest.toml")).unwrap()).unwrap();
        for path in &manifest.path_curve {
            let curve: serde_json::Value = serde_json::from_slice(&fs::read(dir.join(&path.curve)).unwrap()).unwrap();
            assert!(!path.family.is_empty(), "{}", path.curve);
            if let Some(family) = curve.pointer("/hardware/vectors_made_on/family") {
                assert_eq!(family.as_str(), Some(path.family.as_str()), "{}", path.curve);
            }
        }
    }

    #[test]
    fn the_published_catalog_loads_with_fast_first() {
        let root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../bundles");
        let all = load_bundles(&root).unwrap();
        assert_eq!(all[0].id, FAST_ID);
        assert!(all.iter().all(|b| b.official));
        // Fast follows its published curve's own answer where this build runs a path it has a
        // curve for (decisions §22); Accurate has no curve.
        let curve: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(root.join("fast/curve.json")).unwrap()).unwrap();
        let here = fast_measured_here();
        assert_eq!(all[0].curve_exists(), here);
        assert_eq!(all[0].real_posters_allowed(), here && curve["real_posters_allowed"] == serde_json::Value::Bool(true));
        assert!(all.iter().filter(|b| b.id != FAST_ID).all(|b| !b.real_posters_allowed()));
    }

    #[test]
    fn a_curve_describes_only_the_path_it_was_measured_on() {
        let root = tempfile::tempdir().unwrap();
        let dir = dev_bundle(root.path(), "dev", 0.5, &[]);
        let curve = |line: &str| format!(r#"{{"schema": "openworld.curve.v1", "picker_line": "{line}"}}"#);
        fs::write(dir.join("curve.json"), curve("Reference.")).unwrap();
        fs::write(dir.join("curve-fast.json"), curve("Fast unit.")).unwrap();
        // The fast unit's curve was measured on this machine's chip family; TestNpu's on another.
        let paths = format!(
            "curve = \"curve.json\"\ncurve_provider = \"TestCpu\"\n\
             [[path_curve]]\nprovider = \"TestGpu\"\nfamily = \"{}\"\ncurve = \"curve-fast.json\"\n\
             [[path_curve]]\nprovider = \"TestNpu\"\nfamily = \"elsewhere-arm\"\ncurve = \"curve-fast.json\"",
            crate::onnx_exec::family("TestGpu")
        );
        edit(&dir, "estimate_factor = 1.0", &format!("estimate_factor = 1.0\n{paths}"));
        let bundle = load_bundle(&dir).unwrap();
        assert_eq!(bundle.curve_for("TestCpu").unwrap().picker_line, "Reference.");
        assert_eq!(bundle.curve_for("TestGpu").unwrap().picker_line, "Fast unit.");
        assert!(bundle.curve_for("OtherGpu").is_none());
        // A chip family not measured reads Not measured yet.
        assert!(bundle.curve_for("TestNpu").is_none());
        assert!(bundle.on_path("OtherGpu").curve.is_none());
        assert_eq!(bundle.on_path("TestGpu").curve.unwrap().picker_line, "Fast unit.");
        // No path this build runs has a curve here: Not measured yet.
        assert!(!bundle.curve_exists());
    }

    /// A small package, as `eval/coreml/convert.py` would lay one out.
    fn write_package(dir: &Path) {
        let package = dir.join("coreml/m.mlpackage");
        fs::create_dir_all(package.join("Data/com.apple.CoreML/weights")).unwrap();
        fs::write(package.join("Manifest.json"), "{}").unwrap();
        fs::write(package.join("Data/com.apple.CoreML/model.mlmodel"), "spec").unwrap();
        fs::write(package.join("Data/com.apple.CoreML/weights/weight.bin"), "weights").unwrap();
    }

    #[test]
    fn a_core_ml_package_is_checked_and_copied_as_read() {
        let root = tempfile::tempdir().unwrap();
        let dir = dev_bundle(root.path(), "dev", 0.5, &[]);
        write_package(&dir);
        // convert.py's package_digest of the same three files.
        let digest = "6e1c876b49d8a80cb47307eda64066381b5948405dd0a8068b35aed2eb373f02";
        let pin = format!("\n[[coreml]]\nrole = \"detector\"\nsizes = \"fixed\"\nsha256 = \"{digest}\"\npath = \"coreml/m.mlpackage\"\n");
        fs::write(dir.join("manifest.toml"), fs::read_to_string(dir.join("manifest.toml")).unwrap() + &pin).unwrap();
        let bundle = load_bundle(&dir).unwrap();
        let copy = bundle.verified_package("detector", "fixed").unwrap();
        assert_eq!(copy.path().file_name().unwrap(), "m.mlpackage");
        assert_eq!(fs::read(copy.path().join("Data/com.apple.CoreML/weights/weight.bin")).unwrap(), b"weights");
        assert!(bundle.verified_package("detector", "any").is_err());
        // One changed byte is a hash refusal.
        fs::write(dir.join("coreml/m.mlpackage/Manifest.json"), "{ }").unwrap();
        assert_eq!(bundle.verified_package("detector", "fixed").unwrap_err().code, "weight_hash");
        // A package path outside the folder is refused at load.
        edit(&dir, "path = \"coreml/m.mlpackage\"", "path = \"../m.mlpackage\"");
        assert_eq!(load_bundle(&dir).unwrap_err().code, "weight_path");
    }

    #[test]
    fn a_folder_cannot_claim_to_be_official() {
        let root = tempfile::tempdir().unwrap();
        let dir = dev_bundle(root.path(), "fast", 0.5, &[]);
        edit(&dir, "official = false", "official = true");
        assert_eq!(load_bundle(&dir).unwrap_err().code, "not_official");
        // Honestly unofficial, it still cannot take the official name.
        edit(&dir, "official = true", "official = false");
        assert_eq!(load_bundle(&dir).unwrap_err().code, "reserved_id");
    }

    #[test]
    fn a_misnamed_duplicate_or_out_of_range_bundle_is_refused() {
        let root = tempfile::tempdir().unwrap();
        let dir = dev_bundle(root.path(), "aaa", 0.5, &[]);
        edit(&dir, "id = \"aaa\"", "id = \"fast\"");
        assert_eq!(load_bundle(&dir).unwrap_err().code, "bundle_folder");
        for bad in ["-1", "1.5", "nan"] {
            let dir = dev_bundle(root.path(), "dev", 0.5, &[]);
            edit(&dir, "threshold = 0.5", &format!("threshold = {bad}"));
            assert_eq!(load_bundle(&dir).unwrap_err().code, "bundle_threshold", "{bad}");
        }
        let two = tempfile::tempdir().unwrap();
        dev_bundle(two.path(), "dev", 0.5, &[]);
        let copy = two.path().join("dev2");
        fs::create_dir_all(&copy).unwrap();
        fs::copy(two.path().join("dev/manifest.toml"), copy.join("manifest.toml")).unwrap();
        assert_eq!(load_bundles(two.path()).unwrap_err().code, "bundle_folder");
    }

    #[test]
    fn weights_stay_inside_the_folder_and_load_the_bytes_that_were_hashed() {
        let root = tempfile::tempdir().unwrap();
        let dir = dev_bundle(root.path(), "dev", 0.5, &[("detector", "det.onnx", b"detector"), ("embedder", "emb.onnx", b"embedder")]);
        let bundle = load_bundle(&dir).unwrap();
        assert!(bundle.weights_ready);
        assert_eq!(bundle.verified_bytes("detector").unwrap(), b"detector");
        fs::write(dir.join("weights/det.onnx"), b"swapped").unwrap();
        assert_eq!(bundle.verified_bytes("detector").unwrap_err().code, "weight_hash");
        edit(&dir, "path = \"weights/det.onnx\"", "path = \"/etc/hostname\"");
        assert_eq!(load_bundle(&dir).unwrap_err().code, "weight_path");
        edit(&dir, "path = \"/etc/hostname\"", "path = \"../outside.onnx\"");
        assert_eq!(load_bundle(&dir).unwrap_err().code, "weight_path");
    }

    #[test]
    fn a_research_only_file_that_is_present_is_not_a_bundle() {
        let root = tempfile::tempdir().unwrap();
        let dir = dev_bundle(root.path(), "dev", 0.5, &[("detector", "det.onnx", b"x")]);
        edit(&dir, "license = \"Apache-2.0\"", "license = \"InsightFace pretrained models are non-commercial research only.\"");
        assert_eq!(load_bundle(&dir).unwrap_err().code, "research_only");
    }

    #[test]
    fn a_curve_outside_the_bundle_folder_is_not_read() {
        let root = tempfile::tempdir().unwrap();
        let dir = dev_bundle(root.path(), "dev", 0.5, &[]);
        let curve = r#"{"schema": "openworld.curve.v1", "picker_line": "Measured.", "real_posters_allowed": true, "chance": {"fmr_at_cutoff": 1e-6, "source": "LFW"}}"#;
        fs::write(root.path().join("outside.json"), curve).unwrap();
        fs::write(dir.join("curve.json"), curve).unwrap();
        fs::write(dir.join("manifest.toml"), fs::read_to_string(dir.join("manifest.toml")).unwrap() + "").unwrap();
        edit(&dir, "estimate_factor = 1.0", "estimate_factor = 1.0\ncurve = \"../outside.json\"");
        assert!(load_bundle(&dir).unwrap().curve.is_none());
        edit(&dir, "curve = \"../outside.json\"", "curve = \"curve.json\"");
        let bundle = load_bundle(&dir).unwrap();
        let curve = bundle.curve.as_ref().unwrap();
        assert_eq!(curve.fmr, Some(1e-6));
        // An unofficial bundle's curve never turns real posters on.
        assert!(curve.real_posters_allowed && !bundle.real_posters_allowed());
    }

    #[test]
    fn small_faces_are_compared_only_as_far_as_the_curve_measured() {
        let root = tempfile::tempdir().unwrap();
        let dir = dev_bundle(root.path(), "dev", 0.5, &[]);
        // No word in the manifest, no curve: the full size.
        assert_eq!(load_bundle(&dir).unwrap().compare_px(), 112);
        // The manifest asks for 48 px, and nothing measured it.
        edit(&dir, "estimate_factor = 1.0", "estimate_factor = 1.0\ncompare_face_px = 48\ncurve = \"curve.json\"");
        assert_eq!(load_bundle(&dir).unwrap().compare_px(), 112);
        let curve = |px: u32| format!(r#"{{"schema": "openworld.curve.v1", "small_faces": {{"compare_face_px": {px}}}}}"#);
        // The curve measured down to 64 px only.
        fs::write(dir.join("curve.json"), curve(64)).unwrap();
        assert_eq!(load_bundle(&dir).unwrap().compare_px(), 64);
        fs::write(dir.join("curve.json"), curve(48)).unwrap();
        assert_eq!(load_bundle(&dir).unwrap().compare_px(), 48);
        // A curve that measured smaller faces than the manifest asks for does not lower it.
        fs::write(dir.join("curve.json"), curve(40)).unwrap();
        assert_eq!(load_bundle(&dir).unwrap().compare_px(), 48);
        for bad in ["8", "200"] {
            let dir = dev_bundle(root.path(), "bad", 0.5, &[]);
            edit(&dir, "estimate_factor = 1.0", &format!("estimate_factor = 1.0\ncompare_face_px = {bad}"));
            assert_eq!(load_bundle(&dir).unwrap_err().code, "bundle_compare_size", "{bad}");
        }
    }

    #[test]
    fn an_unreadable_catalog_names_the_refusal() {
        let dir = tempfile::tempdir().unwrap();
        assert_eq!(load_bundles(&dir.path().join("none")).unwrap_err(), Line::of(copy::R_CATALOG));
    }
}
