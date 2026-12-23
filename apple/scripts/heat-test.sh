#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
#
# Builds the phone heat test and installs it on a connected iPhone (macOS only):
#
#   apple/scripts/heat-test.sh TEAM_ID "iPhone name"
#
# Needs Xcode signed in to the team, Rust, xcodegen, and Python 3.12.
#
# iPhones have no curve yet (decisions §22), so the Fast bundle runs neither the GPU path nor its
# 48 px compare size there. The test runs a copy named `heat`, unofficial, that reads the Mac's two
# curves as the iPhone's. That gives it the work a measured iPhone would do; it says nothing about
# accuracy on an iPhone, and the core keeps real posters off for an unofficial bundle.
set -euo pipefail

team="${1:?TEAM_ID}"
phone="${2:?iPhone name}"
apple="$(cd "$(dirname "$0")/.." && pwd)"
repo="$(cd "$apple/.." && pwd)"
build="$apple/build"
fast="$repo/bundles/fast"
heat="$build/heat-bundles/heat"

# Rust's release strip leaves serde_derive unloadable on the owner's Mac mini
# ("mis-aligned LINKEDIT string pool", 2026-12-23).
export CARGO_PROFILE_RELEASE_STRIP=none

# Every Core ML package is there with the bytes the manifest pins.
packages_match() {
  PYTHONPATH="$repo/eval/coreml" python3.12 - "$fast" <<'PY'
import sys, tomllib
from pathlib import Path
from convert import package_digest

fast = Path(sys.argv[1])
pins = tomllib.loads((fast / "manifest.toml").read_text())["coreml"]
sys.exit(any(not (fast / p["path"]).is_dir() or package_digest(fast / p["path"]) != p["sha256"] for p in pins))
PY
}

python3.12 "$repo/scripts/fetch_weights.py" fast
if ! packages_match; then
  # The versions and hash seed of workflow coreml: the manifest pins the bytes they make.
  python3.12 -m venv --clear "$build/venv"
  "$build/venv/bin/pip" install numpy==2.1.3 onnx==1.23.2 onnx2torch==1.5.15 torch==2.7.0 coremltools==9.0
  PYTHONHASHSEED=0 "$build/venv/bin/python" "$repo/eval/coreml/convert.py" --models "$fast/weights" --out "$build/coreml"
  rm -rf "$fast/coreml"
  mkdir "$fast/coreml"
  cp -R "$build"/coreml/*-fp32.mlpackage "$fast/coreml/"
  packages_match || { echo "The converted models are not the ones bundles/fast/manifest.toml pins." >&2; exit 1; }
fi

rm -rf "$heat"
mkdir -p "$(dirname "$heat")"
cp -R "$fast" "$heat"
sed -e 's/^id = "fast"/id = "heat"/' -e 's/"macos-aarch64"/"ios-aarch64"/' \
  -e 's/^official = true/official = false\
unofficial = true\
unofficial_notice = "Unofficial. The heat test only."/' "$fast/manifest.toml" > "$heat/manifest.toml"

git -C "$repo" describe --always --dirty --abbrev=40 --exclude '*' > "$build/heat-bundles/commit.txt"

"$apple/scripts/build-core.sh"
cd "$apple"
xcodegen generate --spec heat.yml
xcodebuild -project OpenWorldHeat.xcodeproj -scheme OpenWorldHeat -configuration Release \
  -destination "platform=iOS,name=$phone" -derivedDataPath "$build/heat" \
  -allowProvisioningUpdates -allowProvisioningDeviceRegistration DEVELOPMENT_TEAM="$team" build
xcrun devicectl device install app --device "$phone" "$build/heat/Build/Products/Release-iphoneos/OpenWorldHeat.app"
