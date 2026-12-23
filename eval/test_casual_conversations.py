"""Tests for the Casual Conversations v2 frames and labels. Synthetic files, no faces.

    python3 -m unittest discover -s eval -p 'test_*.py'
"""

import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import casual_conversations as cc  # noqa: E402
import demographics  # noqa: E402
import real_faces  # noqa: E402


def row(video, person, age, tone):
    return {"video_name": video, "subject_id": person, "age": age, "monk_skin_tone": {"scale": tone, "confidence": "high"}}


class LabelTests(unittest.TestCase):
    def test_one_label_a_person(self):
        labels = cc.person_labels([row("a", "0001", 40, "scale 5"), row("b", "0001", 39, "scale 4"), row("c", "0001", 40, "scale 5"),
                                   row("d", "0002", None, None), row("e", "0003", 71, "scale 9")])
        self.assertEqual(labels["0001"], {"age": "20 to 39", "skin_tone": "scale 5"})
        self.assertEqual(labels["0002"], {"age": "unknown", "skin_tone": "unknown"})
        self.assertEqual(labels["0003"]["age"], "60 and over")

    def test_bands_are_fairfaces(self):
        bands = {19: "under 20", 20: "20 to 39", 39: "20 to 39", 40: "40 to 59", 59: "40 to 59", 60: "60 and over"}
        self.assertEqual({a: cc.age_band(a) for a in bands}, bands)
        self.assertEqual(set(bands.values()), set(demographics.AGE_BANDS.values()))


def part(path, names):
    """A frames zip as Meta lays it out; each frame's bytes are its own number."""
    with zipfile.ZipFile(path, "w") as out:
        for video, numbers in names.items():
            for n in numbers:
                out.writestr(f"{video[:4]}/{video}_raw_frame{n:08d}.jpg", str(n))


class FrameTests(unittest.TestCase):
    def test_saves_the_middle_frame_and_reads_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            part(tmp / "CCv2_frames_part_1.zip", {"0001_a_1": [900, 30, 400, 1200, 77, 5, 2000, 950, 60, 1500]})
            rows = [row("0001_a_1.mp4", "0001", 22, "scale 5"), row("0002_a_1.mp4", "0002", "prefer not to say", "scale 6")]
            (tmp / "a.json").write_text(json.dumps(rows))
            args = SimpleNamespace(frames=tmp, annotations=tmp / "a.json", out=tmp / "out")
            cc.frames(args)
            self.assertEqual(json.loads((tmp / "out" / "coverage.json").read_text()),
                             {"videos_annotated": 2, "frames_saved": 1, "videos_not_found": 1})
            fields, items = demographics.read_labeled(tmp / "out" / "set.csv")
            self.assertEqual(fields, list(cc.FIELDS))
            self.assertEqual([(p.name, person) for p, person, _ in items], [("0001_a_1.jpg", "0001")])
            self.assertEqual(items[0][0].read_text(), "900")  # the sixth of ten, as Meta publishes them
            # A later part arrives after the first is deleted; the frame already saved is kept.
            (tmp / "CCv2_frames_part_1.zip").unlink()
            part(tmp / "CCv2_frames_part_2.zip", {"0002_a_1": [5, 6]})
            cc.frames(args)
            self.assertEqual([labels for _, _, labels in demographics.read_labeled(tmp / "out" / "set.csv")[1]],
                             [{"age": "20 to 39", "skin_tone": "scale 5"}, {"age": "unknown", "skin_tone": "scale 6"}])

    def test_measures_the_saved_set(self):
        # The evaluation's own counting, on a stand-in for openworld-eval that reads no photo.
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            # Person 1's b does not match their a: a miss. Person 2's c matches b: a false match.
            # Persons 3 and 4 match in every photo, as one person enrolled twice would.
            people = {"a.jpg": "1", "b.jpg": "1", "c.jpg": "2", "d.jpg": "3", "e.jpg": "3", "f.jpg": "4"}
            (tmp / "coverage.json").write_text('{"frames_saved": 3}')
            (tmp / "set.csv").write_text("path,person,age,skin_tone\n" + "".join(f"{p},{who},20 to 39,scale 5\n" for p, who in people.items()))
            tool = tmp / "tool"
            tool.write_text(f"#!{sys.executable}\n" + """import json, sys
for path in open(sys.argv[sys.argv.index("--list") + 1]).read().split():
    v = {"a": [1, 0, 0], "b": [0, 1, 0], "c": [0, 1, 0]}.get(path[-5], [0, 0, 1])
    print(json.dumps({"path": path, "width": 10, "height": 10, "provider": "test", "faces": [{"rect": [0, 0, 10, 10], "embedding": v}]}))
""")
            tool.chmod(0o755)
            cc.measure(SimpleNamespace(out=tmp, bundles=real_faces.ROOT / "bundles", bundle="fast", eval_bin=tool, jobs=1, unit="cpu"))
            result = json.loads((tmp / "result-cpu.json").read_text())
            group = result["groups_with_identities"]["by"]["skin_tone"]["scale 5"]
            self.assertEqual((group["people"], group["different_person_pairs"], group["same_person_pairs"]), (4, 13, 2))
            self.assertEqual((group["false_match"]["count"], group["false_non_match"]["count"]), (3, 1))
            # b and c match in one of person 1's two photos against person 2's one: half, so they count as twice too.
            twice = result["if_enrolled_twice"]
            self.assertEqual((twice["pairs_of_people"], twice["people"], twice["false_matches_between_them"]), (2, 4, 3))
            for without in (twice["false_match_without_them"], twice["by"]["skin_tone"]["scale 5"], twice["by"]["age"]["20 to 39"]):
                self.assertEqual((without["count"], without["trials"]), (0, 9))

    def test_refuses_a_run_that_saves_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "a.json").write_text(json.dumps([row("0001_a_1.mp4", "0001", 22, "scale 5")]))
            args = SimpleNamespace(frames=tmp, annotations=tmp / "a.json", out=tmp / "out")
            with self.assertRaises(SystemExit):
                cc.frames(args)
            (tmp / "CCv2_frames_part_1.zip").write_bytes(b"half a zip")
            with self.assertRaisesRegex(SystemExit, "whole zip"):
                cc.frames(args)

    def test_refuses_the_repository(self):
        with self.assertRaises(SystemExit):
            cc.outside_repository(real_faces.ROOT / "eval" / "frames")
        with tempfile.TemporaryDirectory() as tmp:
            cc.outside_repository(Path(tmp) / "out")


if __name__ == "__main__":
    unittest.main()
