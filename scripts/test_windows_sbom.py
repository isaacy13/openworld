# SPDX-License-Identifier: Apache-2.0
"""scripts/windows_sbom.py lists every program and library in the Windows folder."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import windows_sbom  # noqa: E402


def folder(root: Path, extra: str = "") -> Path:
    for name in ["openworld-desktop.exe", "ffmpeg.exe", "ffprobe.exe", "onnxruntime.dll", "DirectML.dll",
                 "libgtk-4-1.dll", "lib/gdk-pixbuf-2.0/2.10.0/loaders/libpixbufloader-svg.dll", extra]:
        if name:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_bytes(name.encode())
    licenses = root / "share/licenses"
    (licenses / "ffmpeg").mkdir(parents=True)
    (licenses / "ffmpeg/SOURCE.txt").write_text("FFmpeg 7.1.1, LGPL-2.1-or-later, built by x.\nSource: u (SHA-256 s)\nConfigured with: o\n")
    (licenses / "files.tsv").write_text("libgtk-4-1.dll\tmingw-w64-ucrt-x86_64-gtk4\n"
                                        "lib/gdk-pixbuf-2.0/2.10.0/loaders/libpixbufloader-svg.dll\tmingw-w64-ucrt-x86_64-librsvg\n")
    (licenses / "packages.tsv").write_text("mingw-w64-ucrt-x86_64-gtk4\t4.16.0-1\tLGPL-2.1-or-later\n"
                                           "mingw-w64-ucrt-x86_64-librsvg\t2.58.0-1\tLGPL-2.1-or-later\n")
    return root


class WindowsSbom(unittest.TestCase):
    def test_each_file_is_under_its_component_with_its_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = windows_sbom.bom(folder(Path(tmp)), "v0")
        parts = {c["name"]: [f["name"] for f in c["components"]] for c in out["components"]}
        self.assertEqual(parts["ffmpeg"], ["ffmpeg.exe", "ffprobe.exe"])
        self.assertEqual(sorted(parts["onnxruntime_directml"]), ["DirectML.dll", "onnxruntime.dll"])
        self.assertEqual(parts["mingw-w64-ucrt-x86_64-librsvg"], ["lib/gdk-pixbuf-2.0/2.10.0/loaders/libpixbufloader-svg.dll"])
        self.assertEqual(parts["openworld-desktop"], ["openworld-desktop.exe"])
        ffmpeg = next(c for c in out["components"] if c["name"] == "ffmpeg")
        self.assertEqual((ffmpeg["version"], ffmpeg["licenses"]), ("7.1.1", [{"license": {"id": "LGPL-2.1-or-later"}}]))
        self.assertEqual(len(ffmpeg["components"][0]["hashes"][0]["content"]), 64)

    def test_a_file_of_no_known_component_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(SystemExit):
                windows_sbom.bom(folder(Path(tmp), "stray.dll"), "v0")


if __name__ == "__main__":
    unittest.main()
