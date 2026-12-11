// SPDX-License-Identifier: Apache-2.0

//! Pins the official bundle manifests into the library, builds in the one
//! ONNX Runtime library digest this target may load and those of the libraries
//! it loads itself (from `onnxruntime.pins`),
//! names the copy `scripts/fetch_ort.py` placed for development, with the
//! `opencv` feature links the OpenCV `scripts/build_opencv.py` built, and with the
//! `coreml` feature compiles the Core ML shim.

use sha2::{Digest, Sha256};
use std::fs;
use std::path::{Path, PathBuf};

fn main() {
    let manifest_dir = PathBuf::from(std::env::var("CARGO_MANIFEST_DIR").unwrap());
    let repo = manifest_dir.join("../..");
    pin_official_bundles(&repo.join("bundles"));
    pin_runtime(&manifest_dir.join("onnxruntime.pins"), &repo.join("third_party/onnxruntime"));
    if std::env::var_os("CARGO_FEATURE_OPENCV").is_some() {
        link_opencv(&manifest_dir, &repo.join("third_party/opencv"));
    }
    if std::env::var_os("CARGO_FEATURE_COREML").is_some() {
        link_coreml(&manifest_dir);
    }
}

/// Compile the Core ML shim (`cpp/coreml.mm`) and link Apple's frameworks it calls.
fn link_coreml(manifest_dir: &Path) {
    let shim = manifest_dir.join("cpp/coreml.mm");
    println!("cargo:rerun-if-changed={}", shim.display());
    cc::Build::new().cpp(true).std("c++17").flag("-fobjc-arc").file(shim).compile("openworld_coreml");
    for framework in ["CoreML", "Foundation"] {
        println!("cargo:rustc-link-lib=framework={framework}");
    }
}

/// Compile the C shim (`cpp/opencv_dnn.cpp`) and link the static OpenCV that
/// `scripts/build_opencv.py` installed under `third_party/opencv/<platform>`.
fn link_opencv(manifest_dir: &Path, root: &Path) {
    let os = std::env::var("CARGO_CFG_TARGET_OS").unwrap_or_default();
    let arch = std::env::var("CARGO_CFG_TARGET_ARCH").unwrap_or_default();
    let os = if os == "macos" { "macos".to_string() } else { os };
    let prefix = root.join(format!("{os}-{arch}"));
    let stamp = prefix.join("openworld-stamp");
    println!("cargo:rerun-if-changed={}", stamp.display());
    assert!(stamp.is_file(), "No OpenCV at {}. Run scripts/build_opencv.py first.", prefix.display());
    let include = ["include/opencv5", "include/opencv4", "include"]
        .iter()
        .map(|dir| prefix.join(dir))
        .find(|dir| dir.join("opencv2/dnn.hpp").is_file())
        .expect("OpenCV headers are missing");
    let shim = manifest_dir.join("cpp/opencv_dnn.cpp");
    println!("cargo:rerun-if-changed={}", shim.display());
    cc::Build::new().cpp(true).std("c++17").include(include).file(shim).compile("openworld_opencv_dnn");
    // Static libraries link in dependency order: the modules, then what they use.
    let mut libs: Vec<PathBuf> = Vec::new();
    collect_archives(&prefix, &mut libs);
    let name = |p: &PathBuf| {
        let stem = p.file_stem().unwrap().to_string_lossy().to_string();
        stem.strip_prefix("lib").map(str::to_string).unwrap_or(stem)
    };
    for module in ["opencv_dnn", "opencv_geometry", "opencv_flann", "opencv_imgproc", "opencv_core"] {
        if let Some(lib) = libs.iter().find(|p| name(p) == module) {
            println!("cargo:rustc-link-search=native={}", lib.parent().unwrap().display());
            println!("cargo:rustc-link-lib=static={module}");
        }
    }
    for lib in libs.iter().filter(|p| !name(p).starts_with("opencv_")) {
        println!("cargo:rustc-link-search=native={}", lib.parent().unwrap().display());
        println!("cargo:rustc-link-lib=static={}", name(lib));
    }
}

fn collect_archives(dir: &Path, out: &mut Vec<PathBuf>) {
    let Ok(entries) = fs::read_dir(dir) else { return };
    let mut entries: Vec<PathBuf> = entries.flatten().map(|e| e.path()).collect();
    entries.sort();
    for path in entries {
        if path.is_dir() {
            collect_archives(&path, out);
        } else if path.extension().is_some_and(|ext| ext == "a") {
            out.push(path);
        }
    }
}

fn sha256_hex(bytes: &[u8]) -> String {
    Sha256::digest(bytes).iter().map(|b| format!("{b:02x}")).collect()
}

/// A manifest that says `official = true` is official only when its bytes are
/// the ones in this tree when the library was built. Its curves are pinned too.
fn pin_official_bundles(root: &Path) {
    println!("cargo:rerun-if-changed={}", root.display());
    let mut rows = Vec::new();
    if let Ok(entries) = fs::read_dir(root) {
        let mut dirs: Vec<PathBuf> = entries.flatten().map(|e| e.path()).filter(|p| p.join("manifest.toml").is_file()).collect();
        dirs.sort();
        for dir in dirs {
            let manifest = dir.join("manifest.toml");
            println!("cargo:rerun-if-changed={}", manifest.display());
            let bytes = fs::read(&manifest).unwrap();
            let text = String::from_utf8_lossy(&bytes);
            if !text.lines().any(|line| line.trim().replace(' ', "") == "official=true") {
                continue;
            }
            let id = dir.file_name().unwrap().to_string_lossy().to_string();
            // Every curve file beside the manifest: the reference path's and each other path's.
            let mut curves: Vec<String> = fs::read_dir(&dir)
                .unwrap()
                .flatten()
                .map(|e| e.file_name().to_string_lossy().to_string())
                .filter(|name| name.starts_with("curve") && name.ends_with(".json"))
                .collect();
            curves.sort();
            let pins: Vec<String> = curves
                .iter()
                .map(|name| {
                    let curve = dir.join(name);
                    println!("cargo:rerun-if-changed={}", curve.display());
                    format!("(\"{name}\", \"{}\")", sha256_hex(&fs::read(&curve).unwrap()))
                })
                .collect();
            rows.push(format!("    (\"{id}\", \"{}\", &[{}]),\n", sha256_hex(&bytes), pins.join(", ")));
        }
    }
    let out = PathBuf::from(std::env::var("OUT_DIR").unwrap()).join("official_bundles.rs");
    let body = format!(
        "/// Each curve file and its SHA-256.\npub type CurvePins = &'static [(&'static str, &'static str)];\n/// (folder id, manifest SHA-256, curve pins) for each official bundle in this build.\npub const OFFICIAL_BUNDLES: &[(&str, &str, CurvePins)] = &[\n{}];\n",
        rows.concat()
    );
    fs::write(out, body).unwrap();
}

/// The ONNX Runtime pin for the target, from `onnxruntime.pins` (the file
/// `scripts/fetch_ort.py` reads too), and the copy that script placed for development.
fn pin_runtime(pins: &Path, root: &Path) {
    println!("cargo:rerun-if-changed={}", pins.display());
    println!("cargo:rerun-if-env-changed=CARGO_FEATURE_DIRECTML");
    let os = std::env::var("CARGO_CFG_TARGET_OS").unwrap_or_default();
    let arch = std::env::var("CARGO_CFG_TARGET_ARCH").unwrap_or_default();
    let directml = std::env::var_os("CARGO_FEATURE_DIRECTML").is_some();
    let platform = match (os.as_str(), arch.as_str()) {
        ("linux", "x86_64") => Some("linux-x86_64"),
        ("linux", "aarch64") => Some("linux-aarch64"),
        ("windows", "x86_64") if directml => Some("windows-x86_64-directml"),
        ("windows", "x86_64") => Some("windows-x86_64"),
        ("macos", "aarch64") => Some("macos-arm64"),
        // Android loads the library from its signed APK; iOS links it statically.
        _ => None,
    };
    let text = fs::read_to_string(pins).unwrap_or_else(|err| panic!("{}: {err}", pins.display()));
    let library = platform
        .map(|platform| library_pin(&text, platform).unwrap_or_else(|| panic!("onnxruntime.pins has no library line for {platform}")));
    // The libraries ONNX Runtime loads itself from its own folder; not the license texts.
    let companions: Vec<String> = platform
        .map(|platform| kind_pins(&text, platform, "companion"))
        .unwrap_or_default()
        .into_iter()
        .filter(|(_, leaf)| leaf.ends_with(".dll") || leaf.ends_with(".so"))
        .map(|(sha, leaf)| format!("(\"{leaf}\", \"{sha}\")"))
        .collect();
    let quote = |v: Option<&str>| v.map(|v| format!("Some(\"{v}\")")).unwrap_or_else(|| "None".into());
    let out = PathBuf::from(std::env::var("OUT_DIR").unwrap()).join("ort_pin.rs");
    let body = format!(
        "/// The `onnxruntime.pins` platform this build loads ONNX Runtime for, if any.\npub const ORT_PLATFORM: Option<&str> = {};\n/// The only SHA-256 of the ONNX Runtime library this build loads.\npub const ORT_LIBRARY_SHA256: Option<&str> = {};\n/// (file name, SHA-256) of each library ONNX Runtime loads itself from beside the library.\npub const ORT_COMPANION_SHA256: &[(&str, &str)] = &[{}];\n",
        quote(platform),
        quote(library.as_ref().map(|(sha, _)| sha.as_str())),
        companions.join(", "),
    );
    fs::write(out, body).unwrap();
    if let (Some(platform), Some((_, leaf))) = (platform, library) {
        let path = root.join(platform).join(leaf);
        println!("cargo:rerun-if-changed={}", path.display());
        if let Ok(path) = path.canonicalize() {
            println!("cargo:rustc-env=OPENWORLD_ORT_DEV={}", path.display());
        }
    }
}

/// (sha256, installed file name) of the `library` line for `platform`.
fn library_pin(text: &str, platform: &str) -> Option<(String, String)> {
    let found = kind_pins(text, platform, "library");
    assert!(found.len() <= 1, "onnxruntime.pins has two library lines for {platform}");
    found.into_iter().next()
}

/// (sha256, installed file name) of each `kind` line for `platform`.
fn kind_pins(text: &str, platform: &str, kind: &str) -> Vec<(String, String)> {
    let mut found = Vec::new();
    for line in text.lines() {
        let line = line.split('#').next().unwrap_or("").trim();
        let fields: Vec<&str> = line.split_whitespace().collect();
        if fields.len() == 5 && fields[0] == platform && fields[1] == kind {
            let sha = fields[2];
            assert!(
                sha.len() == 64 && sha.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)),
                "onnxruntime.pins: {sha} is not a lowercase SHA-256"
            );
            found.push((sha.to_string(), fields[3].to_string()));
        }
    }
    found
}
