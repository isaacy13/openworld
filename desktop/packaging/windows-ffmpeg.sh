#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Build the FFmpeg the Windows folder ships: LGPL-only and decode-only (legal-review §9), from
# FFmpeg 7.1.1's release archive, the version the Flatpak builds, with the Flatpak's options
# plus a static build and only the rawvideo output the core reads. Run from the repository
# root in a UCRT64 shell with gcc, make, and nasm; installs to third_party/ffmpeg/windows-x86_64.
# Usage: desktop/packaging/windows-ffmpeg.sh
set -euo pipefail

version=7.1.1
url=https://ffmpeg.org/releases/ffmpeg-$version.tar.xz
# Hashed from the archive, whose signature checked against FFmpeg's release key
# (https://ffmpeg.org/ffmpeg-devel.asc, FCF986EA15E6E293A5644F10B4322F04D67658D8).
sha256=733984395e0dbbe5c046abda2dc49a5544e7e0e1e2366bba849222ae9e3a03b1
options=(
  --disable-debug --disable-doc --disable-network --disable-ffplay --disable-autodetect
  --disable-shared --enable-static --extra-ldflags=-static
  --disable-devices --disable-encoders --enable-encoder=rawvideo --disable-muxers --enable-muxer=rawvideo
)

root=$PWD
out=$root/third_party/ffmpeg/windows-x86_64
work=$root/third_party/ffmpeg/work
stamp="$version $sha256 ${options[*]}"
if [ -f "$out/build.txt" ] && [ "$(cat "$out/build.txt")" = "$stamp" ]; then
  echo "FFmpeg $version already built in $out"
  exit 0
fi

rm -rf "$work" "$out"
mkdir -p "$work"
curl --proto '=https' --tlsv1.2 -sSfL -o "$work/ffmpeg.tar.xz" "$url"
echo "$sha256  $work/ffmpeg.tar.xz" | sha256sum -c -
tar -xJf "$work/ffmpeg.tar.xz" -C "$work"
cd "$work/ffmpeg-$version"
./configure --prefix="$out" "${options[@]}"
make -j"$(nproc)"
make install

# LGPL, never GPL or nonfree: FFmpeg reports the license it was configured under.
"$out/bin/ffmpeg.exe" -hide_banner -L | tr -s "\r\n " "   " | grep -q "GNU Lesser General Public License" || { echo "FFmpeg is not LGPL. Refusing." >&2; exit 1; }
licenses=$out/share/licenses/ffmpeg
mkdir -p "$licenses"
cp COPYING.LGPLv2.1 LICENSE.md "$licenses/"
{
  echo "FFmpeg $version, LGPL-2.1-or-later, built by desktop/packaging/windows-ffmpeg.sh."
  echo "Source: $url (SHA-256 $sha256)"
  echo "Configured with: ${options[*]}"
} > "$licenses/SOURCE.txt"
rm -rf "$out/include" "$out/lib" "$out/share/ffmpeg"
echo "$stamp" > "$out/build.txt"
rm -rf "$work"
echo "FFmpeg $version built into $out"
