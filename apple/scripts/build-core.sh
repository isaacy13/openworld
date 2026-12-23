#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
#
# Builds the Rust core for Apple platforms and packages it for Xcode (macOS only):
#
#   apple/build/OpenWorldCore.xcframework  libopenworld_core.a for iOS, the iOS simulator, and
#                                          macOS, with include/openworld.h and a module map
#                                          (module OpenWorldCore) so Swift calls ow_call directly.
#
# The core is built with `--no-default-features --features fixture,coreml,network`: its engine is
# Core ML (decisions §22), through the shim in core/openworld-core/cpp/coreml.mm, so there is no
# ONNX Runtime to build or link. Only the staticlib is built (cargo rustc --crate-type staticlib),
# so nothing is linked here. Xcode links libopenworld_core.a, libc++, CoreML and Foundation into
# OpenWorldKit. The Fast bundle's Core ML packages come from eval/coreml/convert.py and are
# checked against their pins in bundles/fast/manifest.toml when the core loads them.
#
# Rust targets: aarch64-apple-ios aarch64-apple-ios-sim aarch64-apple-darwin (added here).
# OPENWORLD_X86=1 adds x86_64-apple-darwin and x86_64-apple-ios. Then remove EXCLUDED_ARCHS
# from project.yml.
set -euo pipefail

apple="$(cd "$(dirname "$0")/.." && pwd)"
repo="$(cd "$apple/.." && pwd)"
build="$apple/build"
export IPHONEOS_DEPLOYMENT_TARGET=17.0
export MACOSX_DEPLOYMENT_TARGET=14.0

mkdir -p "$build"

# The Rust core, one static library per target.
targets=(aarch64-apple-ios aarch64-apple-ios-sim aarch64-apple-darwin)
if [ "${OPENWORLD_X86:-0}" = "1" ]; then
  targets+=(x86_64-apple-ios x86_64-apple-darwin)
fi
if command -v rustup >/dev/null; then
  (cd "$repo" && rustup target add "${targets[@]}")
fi

build_core() {
  local target="$1"
  echo "== openworld-core for $target"
  (cd "$repo" && cargo rustc \
    --manifest-path core/Cargo.toml -p openworld-core --lib --release \
    --target "$target" --no-default-features --features fixture,coreml,network \
    --crate-type staticlib -- --print native-static-libs) 2> >(tee "$build/cargo-$target.log" >&2)
}

for target in "${targets[@]}"; do
  build_core "$target"
done

lib() {
  echo "$repo/core/target/$1/release/libopenworld_core.a"
}
ios_lib="$(lib aarch64-apple-ios)"
sim_lib="$(lib aarch64-apple-ios-sim)"
mac_lib="$(lib aarch64-apple-darwin)"
if [ "${OPENWORLD_X86:-0}" = "1" ]; then
  mkdir -p "$build/fat"
  lipo -create "$sim_lib" "$(lib x86_64-apple-ios)" -output "$build/fat/libopenworld_core-sim.a"
  lipo -create "$mac_lib" "$(lib x86_64-apple-darwin)" -output "$build/fat/libopenworld_core-mac.a"
  sim_lib="$build/fat/libopenworld_core-sim.a"
  mac_lib="$build/fat/libopenworld_core-mac.a"
fi

# The C header and the module map, the same for every slice.
headers="$build/headers"
rm -rf "$headers" "$build/OpenWorldCore.xcframework"
mkdir -p "$headers"
cp "$repo/include/openworld.h" "$headers/"
cp "$apple/Core/module.modulemap" "$headers/"

xcodebuild -create-xcframework \
  -library "$ios_lib" -headers "$headers" \
  -library "$sim_lib" -headers "$headers" \
  -library "$mac_lib" -headers "$headers" \
  -output "$build/OpenWorldCore.xcframework"

echo "Built $build/OpenWorldCore.xcframework"
grep -h "native-static-libs" "$build"/cargo-*.log | sort -u || true
