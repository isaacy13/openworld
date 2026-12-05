# SPDX-License-Identifier: Apache-2.0
"""scripts/gradle_verify.py compares Gradle verification files. The digests are placeholders."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import gradle_verify  # noqa: E402

HEAD = '<?xml version="1.0" encoding="UTF-8"?>\n<verification-metadata xmlns="https://schema.gradle.org/dependency-verification">\n<configuration><verify-metadata>true</verify-metadata></configuration><components>'
TAIL = "</components></verification-metadata>\n"


def doc(*artifacts: str) -> str:
    return HEAD + "".join(artifacts) + TAIL


def marker(sha: str, also: str = "") -> str:
    inner = f'<also-trust value="{also}"/>' if also else ""
    return f'<component group="k" name="k.gradle.plugin" version="2"><artifact name="k.gradle.plugin-2.pom"><sha256 value="{sha}">{inner}</sha256></artifact></component>'


A, B, C = "a" * 64, "b" * 64, "c" * 64


class GradleVerify(unittest.TestCase):
    def check(self, committed: str, generated: str) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            c, g = Path(tmp, "c.xml"), Path(tmp, "g.xml")
            c.write_text(committed)
            g.write_text(generated)
            return gradle_verify.problems(str(c), str(g))

    def test_the_same_file_agrees(self):
        self.assertEqual(self.check(doc(marker(A)), doc(marker(A))), [])

    def test_either_trusted_copy_of_a_marker_agrees(self):
        self.assertEqual(self.check(doc(marker(A, B)), doc(marker(A))), [])
        self.assertEqual(self.check(doc(marker(A, B)), doc(marker(B))), [])

    def test_a_hash_nobody_trusted_fails(self):
        self.assertEqual(len(self.check(doc(marker(A, B)), doc(marker(C)))), 1)

    def test_a_new_artifact_fails(self):
        self.assertEqual(len(self.check(doc(), doc(marker(A)))), 1)

    def test_a_pin_the_build_did_not_report_is_only_a_note(self):
        self.assertEqual(self.check(doc(marker(A)), doc()), [])
        with tempfile.TemporaryDirectory() as tmp:
            c, g = Path(tmp, "c.xml"), Path(tmp, "g.xml")
            c.write_text(doc(marker(A)))
            g.write_text(doc())
            self.assertEqual(gradle_verify.unused(str(c), str(g)), ["k:k.gradle.plugin:2:k.gradle.plugin-2.pom"])

    def test_a_changed_configuration_fails(self):
        self.assertEqual(len(self.check(doc(marker(A)), doc(marker(A)).replace("true", "false"))), 1)


if __name__ == "__main__":
    unittest.main()
