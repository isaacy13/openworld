#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
#
# Makes apple/build/onnxruntime.xcframework: ONNX Runtime 1.24.2 as static libraries for
# iOS, the iOS simulator, and macOS (macOS only). Called by build-core.sh.
#
# Microsoft's usual Apple download (download.onnxruntime.ai, the CocoaPods and Swift package
# archive) served another host's certificate and a file with the wrong SHA-256 in December
# 2026, and it is the only place that archive is published. So:
#
#   iOS and the simulator  From Microsoft's NuGet package Microsoft.ML.OnnxRuntime 1.24.2 on
#                          nuget.org, which carries the same static iOS xcframework. The package
#                          is kept only when its SHA-512 is the packageHash nuget.org publishes
#                          for it (catalog entry of 2026-02-19), pinned below.
#   macOS                  Built here from Microsoft's source, at the commit that NuGet package
#                          names as its source (nuspec <repository commit>), with ONNX Runtime's
#                          own Apple framework script. The build is cached by commit and settings.
#
# The three slices are joined into one xcframework with the layout build-core.sh expects
# (ios-arm64, ios-arm64*-simulator, macos-arm64*). Both inputs come from Microsoft; nothing is
# downloaded from a source that is not pinned.
set -euo pipefail

apple="$(cd "$(dirname "$0")/.." && pwd)"
build="$apple/build"
cache="$build/cache"
version=1.24.2
nuget_url="https://api.nuget.org/v3-flatcontainer/microsoft.ml.onnxruntime/$version/microsoft.ml.onnxruntime.$version.nupkg"
# packageHash (SHA512, base64) from https://api.nuget.org/v3/catalog0/data/2026.02.19.17.22.21/microsoft.ml.onnxruntime.1.24.2.json
nuget_sha512="drZ8ja/CPE8grQljcFfCAh9KhzcBgmzsnidKBKIBetEUM4eSdaCR+aHVmXqa6n+7dYm0nQNgKLGTthaPmdn0YA=="
source_url="https://github.com/microsoft/onnxruntime.git"
# The <repository commit> in that package's nuspec. The tag v1.24.2 must point at it too.
source_commit="058787ceead760166e3c50a0a4cba8a833a6f53f"
mac_target="${MACOSX_DEPLOYMENT_TARGET:-14.0}"

mkdir -p "$cache"

sha512_b64() {
  openssl dgst -sha512 -binary "$1" | openssl base64 -A
}

# iOS and the simulator, from NuGet.
nupkg="$cache/microsoft.ml.onnxruntime.$version.nupkg"
if [ ! -f "$nupkg" ] || [ "$(sha512_b64 "$nupkg")" != "$nuget_sha512" ]; then
  rm -f "$nupkg" "$nupkg.part"
  curl -fL --retry 4 --retry-delay 10 --retry-all-errors -o "$nupkg.part" "$nuget_url"
  got="$(sha512_b64 "$nupkg.part")"
  if [ "$got" != "$nuget_sha512" ]; then
    rm -f "$nupkg.part"
    echo "The NuGet package has SHA-512 $got, not the published $nuget_sha512. Refusing." >&2
    exit 1
  fi
  mv "$nupkg.part" "$nupkg"
fi
work="$build/ort-work"
rm -rf "$work"
mkdir -p "$work/nuget"
unzip -q "$nupkg" 'runtimes/ios/native/onnxruntime.xcframework.zip' LICENSE ThirdPartyNotices.txt -d "$work/nuget"
unzip -q "$work/nuget/runtimes/ios/native/onnxruntime.xcframework.zip" -d "$work/nuget/ios"
ios_fw="$(find "$work/nuget/ios" -maxdepth 1 -type d -name onnxruntime.xcframework | head -n 1)"
pick() {
  find "$1" -maxdepth 1 -type d -name "$2" | head -n 1
}
ios_slice="$(pick "$ios_fw" 'ios-arm64')"
sim_slice="$(pick "$ios_fw" 'ios-arm64*-simulator')"
if [ -z "$ios_slice" ] || [ -z "$sim_slice" ]; then
  echo "The NuGet xcframework lacks an iOS or simulator slice:" >&2
  ls "$ios_fw" >&2
  exit 1
fi

# macOS, from source.
settings="$work/macos-settings.json"
cat > "$settings" <<EOF
{
  "build_osx_archs": {"macosx": ["arm64"]},
  "build_params": {
    "base": ["--parallel", "--use_xcode", "--build_apple_framework", "--use_coreml", "--skip_tests",
             "--compile_no_warning_as_error", "--cmake_extra_defines=onnxruntime_BUILD_UNIT_TESTS=OFF"],
    "macosx": ["--apple_deploy_target=$mac_target"]
  }
}
EOF
key="$(printf '%s\n' "$source_commit" "$(cat "$settings")" | shasum -a 256 | cut -c1-16)"
mac_out="$cache/ort-macos-$key"
if [ ! -d "$mac_out/onnxruntime.xcframework" ]; then
  src="$cache/onnxruntime-src"
  rm -rf "$src"
  # A plain anonymous clone of the release tag; never a credential prompt.
  if ! GIT_TERMINAL_PROMPT=0 git -c credential.helper= clone -q --depth 1 --branch "v$version" \
    --config advice.detachedHead=false "$source_url" "$src"; then
    echo "Could not clone $source_url at v$version. What GitHub says about the repository:" >&2
    curl -sS -o /dev/stderr -w "HTTP %{http_code} %{redirect_url}\n" https://api.github.com/repos/microsoft/onnxruntime >&2 || true
    curl -sSI https://github.com/microsoft/onnxruntime >&2 || true
    exit 1
  fi
  tagged="$(git -C "$src" rev-parse HEAD)"
  if [ "$tagged" != "$source_commit" ]; then
    echo "Tag v$version is $tagged, not the commit the NuGet package names ($source_commit). Refusing." >&2
    exit 1
  fi
  GIT_TERMINAL_PROMPT=0 git -C "$src" -c credential.helper= submodule update -q --init --recursive --depth 1
  rm -rf "$work/mac-build"
  python3 "$src/tools/ci_build/github/apple/build_apple_framework.py" \
    --build_dir "$work/mac-build" --config Release "$settings"
  built="$(find "$work/mac-build" -type d -name onnxruntime.xcframework -path '*framework_out*' | head -n 1)"
  if [ -z "$built" ]; then
    echo "ONNX Runtime's framework script left no onnxruntime.xcframework under $work/mac-build." >&2
    find "$work/mac-build" -maxdepth 3 -type d >&2
    exit 1
  fi
  rm -rf "$mac_out"
  mkdir -p "$mac_out"
  cp -R "$built" "$mac_out/"
  rm -rf "$work/mac-build"
fi
mac_slice="$(pick "$mac_out/onnxruntime.xcframework" 'macos-arm64*')"
if [ -z "$mac_slice" ]; then
  echo "The built xcframework lacks a macOS slice:" >&2
  ls "$mac_out/onnxruntime.xcframework" >&2
  exit 1
fi

# One xcframework with all three.
rm -rf "$build/onnxruntime.xcframework"
xcodebuild -create-xcframework \
  -framework "$ios_slice/onnxruntime.framework" \
  -framework "$sim_slice/onnxruntime.framework" \
  -framework "$mac_slice/onnxruntime.framework" \
  -output "$build/onnxruntime.xcframework"
mkdir -p "$build/onnxruntime-notices"
cp "$work/nuget/LICENSE" "$build/onnxruntime-notices/onnxruntime-LICENSE.txt"
cp "$work/nuget/ThirdPartyNotices.txt" "$build/onnxruntime-notices/onnxruntime-ThirdPartyNotices.txt"
rm -rf "$work"
echo "Built $build/onnxruntime.xcframework (iOS and simulator from NuGet $version, macOS from $source_commit)"
