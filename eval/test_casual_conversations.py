"""Tests for the Casual Conversations v2 frames and labels. Synthetic clips, no faces.

    python3 -m unittest discover -s eval -p 'test_*.py'
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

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
        self.assertEqual({cc.age_band(a) for a in (18, 19, 20, 39, 40, 59, 60, 90)}, set(demographics.AGE_BANDS.values()))


class FrameTests(unittest.TestCase):
    def test_saves_a_frame_and_reads_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "part_1").mkdir()
            real_faces.ffmpeg("-f", "lavfi", "-i", "testsrc=size=320x240:rate=10:duration=2", tmp / "part_1" / "0001_a_1.mp4")
            (tmp / "part_1" / "0002_a_1.mp4").write_bytes(b"not a video")
            rows = [row("0001_a_1.mp4", "0001", 22, "scale 5"), row("0002_a_1.mp4", "0002", 30, "scale 6"), row("0003_a_1.mp4", "0003", 30, "scale 6")]
            (tmp / "a.json").write_text(json.dumps(rows))
            args = SimpleNamespace(videos=tmp, annotations=tmp / "a.json", out=tmp / "out", jobs=2)
            cc.frames(args)
            self.assertEqual(json.loads((tmp / "out" / "coverage.json").read_text()),
                             {"videos_annotated": 3, "frames_saved": 1, "videos_unreadable": 1, "videos_not_found": 1})
            fields, items = demographics.read_labeled(tmp / "out" / "set.csv")
            self.assertEqual(fields, list(cc.FIELDS))
            self.assertEqual([(p.name, person) for p, person, _ in items], [("0001_a_1.jpg", "0001")])
            self.assertTrue(items[0][0].is_file())
            # A later part is added; a frame already saved does not need its video again.
            (tmp / "part_1" / "0001_a_1.mp4").rename(tmp / "part_1" / "0003_a_1.mp4")
            cc.frames(args)
            self.assertEqual(len(demographics.read_labeled(tmp / "out" / "set.csv")[1]), 2)

    def test_measures_the_saved_set(self):
        # The evaluation's own counting, on a stand-in for openworld-eval that reads no photo.
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            # Person 1's b does not match their a: a miss. Person 2's c matches b: a false match.
            people = {"a.jpg": "1", "b.jpg": "1", "c.jpg": "2"}
            (tmp / "coverage.json").write_text('{"frames_saved": 3}')
            (tmp / "set.csv").write_text("path,person,age,skin_tone\n" + "".join(f"{p},{who},20 to 39,scale 5\n" for p, who in people.items()))
            tool = tmp / "tool"
            tool.write_text(f"#!{sys.executable}\n" + """import json, sys
for path in open(sys.argv[sys.argv.index("--list") + 1]).read().split():
    v = [1, 0] if path.endswith("a.jpg") else [0, 1]
    print(json.dumps({"path": path, "width": 10, "height": 10, "provider": "test", "faces": [{"rect": [0, 0, 10, 10], "embedding": v}]}))
""")
            tool.chmod(0o755)
            cc.measure(SimpleNamespace(out=tmp, bundles=real_faces.ROOT / "bundles", bundle="fast", eval_bin=tool, jobs=1, unit="cpu"))
            group = json.loads((tmp / "result-cpu.json").read_text())["groups_with_identities"]["by"]["skin_tone"]["scale 5"]
            self.assertEqual((group["people"], group["different_person_pairs"], group["same_person_pairs"]), (2, 2, 1))
            self.assertEqual((group["false_match"]["count"], group["false_non_match"]["count"]), (1, 1))

    def test_refuses_a_run_that_saves_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "a.json").write_text(json.dumps([row("0001_a_1.mp4", "0001", 22, "scale 5")]))
            args = SimpleNamespace(videos=tmp, annotations=tmp / "a.json", out=tmp / "out", jobs=1)
            with self.assertRaises(SystemExit):
                cc.frames(args)
            with mock.patch.object(cc.shutil, "which", return_value=None), self.assertRaisesRegex(SystemExit, "ffmpeg"):
                cc.frames(args)

    def test_refuses_the_repository(self):
        with self.assertRaises(SystemExit):
            cc.outside_repository(real_faces.ROOT / "eval" / "frames")


if __name__ == "__main__":
    unittest.main()
