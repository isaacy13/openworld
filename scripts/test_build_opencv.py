# SPDX-License-Identifier: Apache-2.0
"""The Flatpak builds the same pinned OpenCV source as scripts/build_opencv.py. No network."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_opencv  # noqa: E402
import opencv_sbom  # noqa: E402


class Flatpak(unittest.TestCase):
    def test_the_flatpak_takes_the_pinned_source_and_no_onnx_runtime(self):
        # flatpak-builder needs the digest in its own manifest. It must be the same pin.
        manifest = build_opencv.ROOT / "desktop" / "packaging" / "app.openworld.OpenWorld.json"
        modules = json.loads(manifest.read_text())["modules"]
        self.assertNotIn("onnxruntime", [m.get("name") for m in modules if isinstance(m, dict)])
        app = next(m for m in modules if isinstance(m, dict) and m.get("name") == "openworld-desktop")
        source = next(s for s in app["sources"] if isinstance(s, dict) and s.get("type") == "file")
        self.assertEqual(source["url"], build_opencv.SOURCE_URL)
        self.assertEqual(source["sha256"], build_opencv.SOURCE_SHA256)
        self.assertTrue(any("scripts/build_opencv.py" in c for c in app["build-commands"]))


class Sbom(unittest.TestCase):
    def test_the_sbom_names_the_pinned_source_and_mlas(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "bom.json"
            sys.argv = ["opencv_sbom.py", "--version", "v0", "--out", str(out)]
            opencv_sbom.main()
            opencv = json.loads(out.read_text())["components"][0]
        self.assertEqual(opencv["hashes"][0]["content"], build_opencv.SOURCE_SHA256)
        mlas = next(c for c in opencv["components"] if c["name"] == "mlas")
        self.assertEqual(mlas["pedigree"]["ancestors"][0]["version"], build_opencv.MLAS_COMMIT)


if __name__ == "__main__":
    unittest.main()
