# SPDX-License-Identifier: Apache-2.0
"""scripts/snapshot_posters.py on a scripted list, read back as the evaluation reads it. No photo of a person."""

import datetime
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import snapshot_posters as snap  # noqa: E402
from test_save_posters import CHALLENGE, JPEG, Fetch, poster  # noqa: E402


def take(items, photos):
    out = Path(tempfile.mkdtemp())
    now = datetime.datetime(2026, 12, 6, tzinfo=datetime.timezone.utc)
    return out, snap.snapshot(out, pause=0, fetch=Fetch(items, photos), sleep=lambda _: None, now=now)


class Snapshot(unittest.TestCase):
    def test_the_whole_list_and_the_kept_posters_photos_read_back(self):
        items = [poster("a"), poster("b", status="located"), poster("c", cls="ECAP"), poster("e", cls="Wanted")]
        photos = {f"https://www.fbi.gov/wanted/{u}/@@images/image": JPEG + u.encode() for u in "abce"}
        out, (kept, saved, planned) = take(items, photos)
        self.assertEqual((kept, saved, planned), (2, 2, 2))
        listed, total, fetched_at, get = snap.posters.read_snapshot(out)
        self.assertEqual((len(listed), total, fetched_at), (4, 4, "2026-12-06T00:00:00Z"))
        self.assertEqual(get("https://www.fbi.gov/wanted/e/@@images/image"), JPEG + b"e")
        with self.assertRaises(OSError):
            get("https://www.fbi.gov/wanted/b/@@images/image")
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["README.md", "images", "list.json", "photos.json"])

    def test_a_challenge_page_is_not_saved_and_a_thin_run_is_refused(self):
        items = [poster(u) for u in "abcdefghij"]
        photos = {f"https://www.fbi.gov/wanted/{u}/@@images/image": JPEG + u.encode() for u in "abcdefghi"}
        photos["https://www.fbi.gov/wanted/j/@@images/image"] = CHALLENGE
        _, (_, saved, planned) = take(items, photos)
        self.assertEqual((saved, planned), (9, 10))
        with self.assertRaises(SystemExit):
            take(items, {"https://www.fbi.gov/wanted/a/@@images/image": JPEG})

    def test_a_photo_credited_to_someone_else_is_named_but_not_saved(self):
        items = [poster(u) for u in "abc"]
        items[0]["images"][0]["caption"] = "Photograph courtesy of a family"
        items[2]["images"].append({"original": items[0]["images"][0]["original"]})  # The same photo, with no caption.
        photos = {f"https://www.fbi.gov/wanted/{u}/@@images/image": JPEG + u.encode() for u in "abc"}
        out, (kept, saved, planned) = take(items, photos)
        self.assertEqual((kept, saved, planned), (3, 2, 2))
        entry = json.loads((out / "photos.json").read_text())["photos"]["https://www.fbi.gov/wanted/a/@@images/image"]
        self.assertEqual(entry, {"outcome": "credited"})
        listed, total, _, get = snap.posters.read_snapshot(out)
        read, _ = snap.posters.summarize_list(listed, total)
        snap.posters.download_photos(read, out / "read", get, pause=0, sleep=lambda _: None)
        self.assertEqual([image.get("outcome") for image in read[0]["images"]], ["credited"])
        self.assertEqual(len(list((out / "images").iterdir())), 2)


if __name__ == "__main__":
    unittest.main()
