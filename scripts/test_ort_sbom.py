# SPDX-License-Identifier: Apache-2.0
"""scripts/ort_sbom.py lists the Windows runtime files with their pins."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import fetch_ort  # noqa: E402
import ort_sbom  # noqa: E402


class OrtSbom(unittest.TestCase):
    def test_each_packed_dll_carries_its_pin_and_license(self):
        runtime = ort_sbom.bom("v0")["components"][0]
        pinned = {leaf: sha for _, sha, leaf, _ in fetch_ort.read_pins()[ort_sbom.PLATFORM]["files"] if leaf.endswith(".dll")}
        listed = {f["name"]: f for f in runtime["components"]}
        self.assertEqual(set(listed), set(pinned))
        self.assertIn("DirectML.dll", listed)
        for name, entry in listed.items():
            self.assertEqual(entry["hashes"], [{"alg": "SHA-256", "content": pinned[name]}])
        self.assertNotEqual(listed["DirectML.dll"]["licenses"], [{"license": {"id": "MIT"}}])
        self.assertEqual(runtime["hashes"][0]["content"], fetch_ort.read_pins()[ort_sbom.PLATFORM]["wheel"][0])

    def test_the_same_pins_give_the_same_serial(self):
        self.assertEqual(ort_sbom.bom("v0")["serialNumber"], ort_sbom.bom("v0")["serialNumber"])


if __name__ == "__main__":
    unittest.main()
