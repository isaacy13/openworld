# SPDX-License-Identifier: Apache-2.0
"""eval/forget.py and eval/seal.py on made-up files. No template of a person."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import forget  # noqa: E402

try:
    import seal
except ImportError:
    seal = None


class Forget(unittest.TestCase):
    def test_only_old_vectors_are_deleted(self):
        with tempfile.TemporaryDirectory() as tmp:
            data, now = Path(tmp), 1_800_000_000
            self.assertEqual(forget.forget(data, now), 0)
            (data / "cache").mkdir()
            for name, days in (("vectors-old.jsonl", 22), ("vectors-new.jsonl", 20), ("other.json", 99)):
                path = data / "cache" / name
                path.write_text("{}")
                os.utime(path, (now - days * 86400,) * 2)
            self.assertEqual(forget.forget(data, now), 1)
            self.assertEqual(sorted(p.name for p in (data / "cache").iterdir()), ["other.json", "vectors-new.jsonl"])


@unittest.skipUnless(seal, "cryptography is not installed")
class Seal(unittest.TestCase):
    def test_a_sealed_folder_opens_only_with_its_key_and_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            made, sealed, back = Path(tmp) / "made", Path(tmp) / "sealed", Path(tmp) / "back"
            made.mkdir()
            (made / "vectors-1.jsonl").write_text('{"embedding": [0.5]}\n')
            with mock.patch.dict(os.environ, VECTORS_KEY=seal.Fernet.generate_key().decode()):
                seal.seal(made, sealed)
                self.assertNotIn(b"embedding", sealed.read_bytes())
                seal.unseal(sealed, back)
                self.assertEqual((back / "vectors-1.jsonl").read_text(), '{"embedding": [0.5]}\n')
                body = bytearray(sealed.read_bytes())
                body[len(body) // 2] ^= 1
                (Path(tmp) / "changed").write_bytes(body)
                with self.assertRaises(SystemExit):
                    seal.unseal(Path(tmp) / "changed", back)
            for key in ("", "not a key", seal.Fernet.generate_key().decode()):
                with mock.patch.dict(os.environ, VECTORS_KEY=key), self.assertRaises(SystemExit):
                    seal.unseal(sealed, back)


if __name__ == "__main__":
    unittest.main()
