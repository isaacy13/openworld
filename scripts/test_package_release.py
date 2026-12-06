# SPDX-License-Identifier: Apache-2.0
"""A Linux release packs no ONNX Runtime; a Windows one refuses without its pinned files. No network."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import package_release  # noqa: E402


class Stage(unittest.TestCase):
    def test_linux_packs_no_onnx_runtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            program = Path(tmp) / "openworld"
            program.write_bytes(b"program")
            top = package_release.stage("x", "linux-x86_64", [program], Path(tmp) / "no-ort", Path(tmp) / "out")
            names = {p.name for p in top.iterdir()}
            self.assertIn("openworld", names)
            self.assertFalse([n for n in names if "onnxruntime" in n], names)

    def test_windows_refuses_without_the_pinned_runtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            program = Path(tmp) / "openworld.exe"
            program.write_bytes(b"program")
            with self.assertRaises(SystemExit):
                package_release.stage("x", "windows-x86_64", [program], Path(tmp) / "no-ort", Path(tmp) / "out")


if __name__ == "__main__":
    unittest.main()
