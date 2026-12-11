"""Tests for the same-photograph check. Synthetic pictures only, no faces.

    python3 -m unittest discover -s eval -p 'test_*.py'
"""

import io
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

try:
    import cv2  # noqa: F401
    from PIL import Image
except ImportError:  # pragma: no cover - the CI eval job installs both
    Image = None

import same_photo  # noqa: E402


def texture(seed, size=320):
    """A smooth random picture with detail at several scales, like a photo's background."""
    rng = np.random.default_rng(seed)
    out = np.zeros((size, size), np.float32)
    for cells in (5, 11, 23, 47):
        small = rng.random((cells, cells)).astype(np.float32)
        out += np.asarray(Image.fromarray((small * 255).astype(np.uint8)).resize((size, size), Image.BICUBIC), np.float32)
    out -= out.min()
    return Image.fromarray((255 * out / out.max()).astype(np.uint8)).convert("RGB")


@unittest.skipIf(Image is None, "needs Pillow and OpenCV")
class SamePhotograph(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.rect = [110, 100, 100, 110]

    def save(self, img, name, quality=90):
        path = Path(self.tmp.name) / name
        img.save(path, quality=quality)
        return str(path)

    def test_a_resized_recompressed_crop_is_the_same_photograph(self):
        a = texture(1)
        copy = a.crop((40, 30, 300, 290)).resize((390, 390), Image.LANCZOS)
        f = 390 / 260
        rect = [(self.rect[0] - 40) * f, (self.rect[1] - 30) * f, self.rect[2] * f, self.rect[3] * f]
        found = same_photo.compare(self.save(a, "a.jpg"), self.rect, self.save(copy, "b.jpg", quality=45), rect)
        self.assertTrue(found["same"], found)
        self.assertGreaterEqual(found["face_ncc"], same_photo.FACE_NCC)

    def test_two_different_pictures_are_not(self):
        found = same_photo.compare(self.save(texture(1), "a.jpg"), self.rect, self.save(texture(2), "b.jpg"), self.rect)
        self.assertFalse(found["same"], found)

    def test_the_same_surroundings_with_another_face_box_are_not(self):
        # Everything but the face box is one photograph: a background shared by two different people.
        a, other = texture(1), texture(3)
        b = a.copy()
        x, y, w, h = self.rect
        b.paste(other.crop((x, y, x + w, y + h)), (x, y))
        found = same_photo.compare(self.save(a, "a.jpg"), self.rect, self.save(b, "b.jpg"), self.rect)
        self.assertGreaterEqual(found["inliers"], same_photo.MIN_INLIERS)
        self.assertFalse(found["same"], found)

    def test_a_box_somewhere_else_in_the_same_picture_is_not(self):
        # Two faces of one group photo: the same file, but not the same face.
        a = texture(1)
        path = self.save(a, "a.jpg")
        found = same_photo.compare(path, self.rect, path, [10, 10, 100, 110])
        self.assertFalse(found["same"], found)


if __name__ == "__main__":
    unittest.main()
