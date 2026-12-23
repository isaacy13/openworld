# SPDX-License-Identifier: Apache-2.0
"""scripts/save_posters.py on a scripted list. No photo of a person."""

import datetime
import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import save_posters as sp  # noqa: E402

JPEG = b"\xff\xd8\xff\xe0" + b"x" * 20
CHALLENGE = b"<!DOCTYPE html><title>Just a moment</title>"


def poster(uid, cls="Missing Person", status="na", photo=True, title=None):
    item = {"uid": uid, "title": title or f"PERSON {uid}", "poster_classification": cls, "status": status,
            "url": f"https://www.fbi.gov/wanted/{uid}"}
    if photo:
        item["images"] = [{"original": f"https://www.fbi.gov/wanted/{uid}/@@images/image", "large": "https://evil.example/x.jpg"}]
    return item


class Fetch:
    def __init__(self, items, photos):
        self.items, self.photos, self.asked = items, photos, []

    def __call__(self, url, limit):
        self.asked.append(url)
        if url.startswith(sp.posters.FBI_LIST):
            page = int(url.split("page=")[1].split("&")[0])
            return json.dumps({"total": len(self.items), "items": self.items if page == 1 else []}).encode()
        body = self.photos.get(url)
        if body is None:
            raise urllib.error.HTTPError(url, 403, "Forbidden", {}, None)
        return body


def run(items, photos):
    fetch = Fetch(items, photos)
    out = Path(tempfile.mkdtemp())
    now = datetime.datetime(2026, 12, 5, tzinfo=datetime.timezone.utc)
    index, kept = sp.save(out, pause=0, fetch=fetch, sleep=lambda _: None, now=now)
    return out, index, kept, fetch


class SavePosters(unittest.TestCase):
    def test_only_kept_open_posters_lead_photos_are_saved_by_their_hash(self):
        items = [poster("a"), poster("b", status="located"), poster("c", cls="ECAP"), poster("d", photo=False), poster("e", cls="Wanted")]
        photos = {f"https://www.fbi.gov/wanted/{u}/@@images/image": JPEG + u.encode() for u in "abcde"}
        out, index, kept, fetch = run(items, photos)
        self.assertEqual(kept, 3)
        self.assertEqual([e["url"] for e in index["photos"]], [f"https://www.fbi.gov/wanted/{u}/@@images/image" for u in "ae"])
        for entry in index["photos"]:
            body = (out / entry["file"]).read_bytes()
            self.assertEqual(sp.hashlib.sha256(body).hexdigest(), entry["sha256"])
            self.assertEqual(entry["file"], f"images/{entry['sha256']}.jpg")
        # Nothing but the index, the note, and the photos; never a closed poster's photo or an off-FBI one.
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["README.md", "images", "index.json"])
        self.assertFalse(any("evil.example" in url or "/b/" in url or "/c/" in url for url in fetch.asked))
        self.assertEqual(index["fetched_at"], "2026-12-05T00:00:00Z")
        self.assertEqual(index["schema"], sp.SCHEMA)

    def test_a_challenge_page_is_not_a_photo_and_a_thin_run_is_not_published(self):
        items = [poster(u) for u in "abcdefghij"]
        photos = {f"https://www.fbi.gov/wanted/{u}/@@images/image": JPEG for u in "abcdefghi"}
        photos["https://www.fbi.gov/wanted/j/@@images/image"] = CHALLENGE
        _, index, _, _ = run(items, photos)
        self.assertEqual(len(index["photos"]), 9)
        with self.assertRaises(SystemExit):
            run(items, {"https://www.fbi.gov/wanted/a/@@images/image": JPEG})

    def test_a_photo_credited_to_someone_else_is_left_out(self):
        items = [poster(u) for u in "ab"]
        items[0]["images"][0]["caption"] = "Age-progressed to 25 years.  Courtesy of NCMEC"
        items[1]["images"][0]["caption"] = "Photograph taken in 2019"
        photos = {f"https://www.fbi.gov/wanted/{u}/@@images/image": JPEG + u.encode() for u in "ab"}
        _, index, kept, fetch = run(items, photos)
        self.assertEqual((kept, [e["url"] for e in index["photos"]]), (2, ["https://www.fbi.gov/wanted/b/@@images/image"]))
        self.assertFalse(any("/a/" in url for url in fetch.asked))

    def test_only_the_cores_fbi_hosts_count(self):
        self.assertTrue(sp.core_fbi_url("https://www.fbi.gov/wanted/x"))
        for url in ("http://www.fbi.gov/x", "https://cdn.fbi.gov/x", "https://www.fbi.gov.evil.example/x", "https://www.fbi.gov/a b"):
            self.assertFalse(sp.core_fbi_url(url), url)


if __name__ == "__main__":
    unittest.main()
