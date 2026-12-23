"""Tests for the FairFace false-match counts. Synthetic vectors and labels, no faces.

    python3 -m unittest discover -s eval -p 'test_*.py'
"""

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import demographics  # noqa: E402


def face(vector, rect=(0, 0, 10, 10)):
    v = np.asarray(vector, dtype=np.float32)
    return {"embedding": (v / np.linalg.norm(v)).tolist(), "rect": rect}


def never_same(*_):
    return {"same": False}


class MeasureTests(unittest.TestCase):
    def setUp(self):
        # Two Black women whose vectors match, a White woman and a White man who do not,
        # and a Black man whose face was not compared.
        self.items = [(Path("1.jpg"), "Black", "Female", "20 to 39"), (Path("2.jpg"), "Black", "Female", "20 to 39"),
                      (Path("3.jpg"), "White", "Female", "20 to 39"), (Path("4.jpg"), "White", "Male", "40 to 59"),
                      (Path("5.jpg"), "Black", "Male", "40 to 59")]
        self.faces = [face([1, 0, 0]), face([1, 0.1, 0]), face([0, 1, 0]), face([0, 0, 1]), None]

    def test_counts_pairs_within_each_group(self):
        section = demographics.measure(self.items, self.faces, 0.6, compare=never_same)
        self.assertEqual(section["all_pairs"]["pairs"], 6)
        self.assertEqual(section["all_pairs"]["false_match"]["count"], 1)
        black_women = section["by"]["race_and_sex"]["Black Female"]
        self.assertEqual((black_women["pairs"], black_women["false_match"]["count"]), (1, 1))
        self.assertEqual(section["by"]["sex"]["Female"]["pairs"], 3)
        self.assertEqual(section["by"]["race"]["White"]["false_match"]["count"], 0)

    def test_a_group_counts_photos_not_compared(self):
        black_men = demographics.measure(self.items, self.faces, 0.6, compare=never_same)["by"]["race_and_sex"]["Black Male"]
        self.assertEqual((black_men["photos"], black_men["compared"]["count"], black_men["pairs"]), (1, 0, 0))
        self.assertIsNone(black_men["false_match"]["rate"])

    def test_one_photograph_twice_is_not_a_false_match(self):
        section = demographics.measure(self.items, self.faces, 0.6, compare=lambda *_: {"same": True})
        black_women = section["by"]["race_and_sex"]["Black Female"]
        self.assertEqual(black_women["one_photograph"], 1)
        self.assertEqual((black_women["false_match"]["count"], black_women["false_match"]["trials"]), (0, 0))

    def test_only_pairs_at_the_threshold_are_checked_for_one_photograph(self):
        checked = []
        demographics.measure(self.items, self.faces, 0.6, compare=lambda *a: checked.append(a) or {"same": False})
        self.assertEqual([(a, c) for a, _, c, _ in checked], [("1.jpg", "2.jpg")])

    def test_the_highest_group_is_the_one_with_the_highest_upper_bound(self):
        section = demographics.measure(self.items, self.faces, 0.6, compare=never_same)
        self.assertEqual(section["highest"]["race_and_sex"]["group"], "Black Female")

    def test_no_compared_face_is_refused(self):
        with self.assertRaises(SystemExit):
            demographics.measure(self.items, [None] * len(self.items), 0.6, compare=never_same)

    def test_pair_counts_match_a_direct_count(self):
        rng = np.random.default_rng(7)
        races = rng.choice(["Black", "White", "Indian"], 60)
        items = [(Path(f"{k}.jpg"), r, "Male", "20 to 39") for k, r in enumerate(races)]
        faces = [face(rng.normal(size=8)) for _ in items]
        section = demographics.measure(items, faces, 0.6, compare=never_same)
        vectors = np.array([f["embedding"] for f in faces], dtype=np.float32)
        for race in ("Black", "White", "Indian"):
            k = np.nonzero(races == race)[0]
            scores = (vectors[k] @ vectors[k].T)[np.triu_indices(len(k), 1)]
            entry = section["by"]["race"][race]
            self.assertEqual(entry["pairs"], len(scores))
            self.assertEqual(entry["false_match"]["count"], int((scores >= np.float32(0.6)).sum()))


class ScoreAtTests(unittest.TestCase):
    def test_too_few_pairs_give_no_score(self):
        tail = np.array([0.9, 0.5], dtype=np.float32)
        self.assertIsNone(demographics.score_at(tail, 99_999, 1e-5))
        self.assertIsNotNone(demographics.score_at(tail, 100_000, 1e-5))


class LabeledTests(unittest.TestCase):
    def setUp(self):
        # Ann has two photos that match; Bea matches Ann but is someone else; Cal's two photos do not match.
        self.items = [(Path("a1.jpg"), "ann", {"sex": "F", "tone": "V"}), (Path("a2.jpg"), "ann", {"sex": "F", "tone": "V"}),
                      (Path("b1.jpg"), "bea", {"sex": "F", "tone": "V"}), (Path("c1.jpg"), "cal", {"sex": "M", "tone": "II"}),
                      (Path("c2.jpg"), "cal", {"sex": "M", "tone": "II"})]
        self.faces = [face([1, 0, 0]), face([1, 0.05, 0]), face([1, 0.1, 0]), face([0, 1, 0]), face([0, 0, 1])]

    def measure(self):
        return demographics.measure_labeled(["sex", "tone"], self.items, self.faces, 0.6, "test set")

    def test_same_person_pairs_are_never_false_matches(self):
        women = self.measure()["by"]["sex"]["F"]
        self.assertEqual((women["different_person_pairs"], women["false_match"]["count"]), (2, 2))
        self.assertEqual((women["same_person_pairs"], women["false_non_match"]["count"]), (1, 0))

    def test_misses_are_counted_per_group(self):
        men = self.measure()["by"]["sex"]["M"]
        self.assertEqual((men["different_person_pairs"], men["false_match"]["trials"]), (0, 0))
        self.assertEqual(men["false_non_match_one_pair_per_person"]["count"], 1)

    def test_fields_are_also_grouped_together(self):
        self.assertEqual(self.measure()["by"]["sex_and_tone"]["F V"]["people"], 2)

    def test_reads_a_csv_and_refuses_mixed_labels(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "set.csv"
            path.write_text("path,person,sex\nx/1.jpg,ann,F\nx/2.jpg,ann,F\n")
            fields, items = demographics.read_labeled(path)
            self.assertEqual((fields, items[1]), (["sex"], (Path(tmp) / "x/2.jpg", "ann", {"sex": "F"})))
            path.write_text("path,person,sex\nx/1.jpg,ann,F\nx/2.jpg,ann,M\n")
            with self.assertRaises(SystemExit):
                demographics.read_labeled(path)
            path.write_text("path,sex\nx/1.jpg,F\n")
            with self.assertRaises(SystemExit):
                demographics.read_labeled(path)


@unittest.skipUnless(__import__("importlib.util").util.find_spec("pyarrow"), "pyarrow is not installed")
class PhotosTests(unittest.TestCase):
    def write(self, folder, names=None):
        import pyarrow as pa
        import pyarrow.parquet as pq

        features = {f: {"names": n, "_type": "ClassLabel"} for f, n in (names or demographics.LABELS).items()}
        table = pa.table({"image": [{"bytes": b"x", "path": "2.jpg"}, {"bytes": b"y", "path": "10.jpg"}],
                          "age": [0, 8], "gender": [1, 0], "race": [2, 3]})
        table = table.replace_schema_metadata({"huggingface": json.dumps({"info": {"features": features}})})
        path = folder / "fairface" / Path(demographics.FAIRFACE["file"]).name
        path.parent.mkdir(parents=True)
        pq.write_table(table, path)
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def sha(self, path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def test_reads_labels_by_their_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            pin = self.write(data)
            with mock.patch.dict(demographics.FAIRFACE, {"sha256": pin}):
                out = demographics.photos(data, download=None, sha256_file=self.sha)
            self.assertEqual([(p.name, r, s, a) for p, r, s, a in out],
                             [("2.jpg", "Black", "Female", "under 20"), ("10.jpg", "White", "Male", "60 and over")])
            self.assertEqual(out[0][0].read_bytes(), b"x")

    def test_other_label_names_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            pin = self.write(data, {**demographics.LABELS, "race": list(reversed(demographics.LABELS["race"]))})
            with mock.patch.dict(demographics.FAIRFACE, {"sha256": pin}), self.assertRaises(SystemExit):
                demographics.photos(data, download=None, sha256_file=self.sha)

    def test_a_file_that_is_not_pinned_is_deleted(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            self.write(data)
            path = data / "fairface" / Path(demographics.FAIRFACE["file"]).name
            with self.assertRaises(SystemExit):
                demographics.photos(data, download=lambda url, target: None, sha256_file=self.sha)
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
