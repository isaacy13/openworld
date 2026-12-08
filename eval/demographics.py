"""False matches by race, sex, and age, on FairFace (Karkkainen and Joo, 2021).

FairFace labels each photo with one of 7 races, a sex, and one of 9 age bands. People
annotated the labels from the photo; they are not self-description. The set is balanced by
race, its photos are Flickr photos (YFCC-100M), and it is released under CC BY 4.0
(github.com/joojs/fairface). The validation set at padding 1.25 is used: the authors cut it
for measuring systems that find the face themselves, and it leaves the detector the context
a scan has.

FairFace has no identities, so every pair of photos counts as two different people. A pair
that is one person twice can only make a group's rate look worse, never better. A pair that
is one photograph twice (eval/same_photo.py, a check on pixels) is not two people and is
counted apart. Misses cannot be measured here.

Pairs are counted within one group: a different person of the same race, sex, and age is
where face recognition false matches run highest (NIST IR 8280). The photo's face is the
detected face nearest the middle, as for LFW.
"""

import csv
import io
import json
import math
from collections import Counter
from pathlib import Path

import numpy as np

import stats
from stats import rate

FAIRFACE = {
    "repo": "HuggingFaceM4/FairFace",
    "commit": "54d573cdb8b5af490ba8da9da2799628f6e5c496",
    "file": "1.25/validation-00000-of-00001-09e3e67bb00ab4ec.parquet",
    "sha256": "ce47863c011f355ef7ab63d70420d9d4b36fce03cf1621a26597955da21968bb",
}
# The file's own label names, in its order. A file that names them otherwise is refused.
LABELS = {
    "age": ["0-2", "3-9", "10-19", "20-29", "30-39", "40-49", "50-59", "60-69", "more than 70"],
    "gender": ["Male", "Female"],
    "race": ["East Asian", "Indian", "Black", "White", "Middle Eastern", "Latino_Hispanic", "Southeast Asian"],
}
AGE_BANDS = {"0-2": "under 20", "3-9": "under 20", "10-19": "under 20", "20-29": "20 to 39", "30-39": "20 to 39",
             "40-49": "40 to 59", "50-59": "40 to 59", "60-69": "60 and over", "more than 70": "60 and over"}
GROUPINGS = {"race": ("race",), "sex": ("sex",), "age": ("age",), "race_and_sex": ("race", "sex")}
# 1e-2 and 1e-3 are tens of thousands of a group's pairs, which a few photos of one person
# cannot move; a shift there is the group's own. 1e-4 and 1e-5 are the tail near the threshold.
FMR_POINTS = (1e-2, 1e-3, 1e-4, 1e-5)
# Scores under this are counted, not kept: the tails above it reach past FMR_POINTS.
FLOOR = 0.15

WHAT = ("Different-person pairs within one group of FairFace's labels, at the manifest threshold. FairFace has no "
        "identities: every pair counts as two people, so one person twice can only raise a rate. One photograph twice "
        "is counted apart. The labels are what annotators judged from each photo.")


def url():
    return f"https://huggingface.co/datasets/{FAIRFACE['repo']}/resolve/{FAIRFACE['commit']}/{FAIRFACE['file']}"


def source():
    return f"huggingface.co/datasets/{FAIRFACE['repo']} at {FAIRFACE['commit']}, {FAIRFACE['file']}"


def photos(data: Path, download, sha256_file):
    """Every validation photo, written out once, with its labels: (path, race, sex, age band).

    The file is downloaded with `download(url, target)` and kept only when its SHA-256 is pinned."""
    import pyarrow.parquet as pq

    root = data / "fairface"
    parquet = root / Path(FAIRFACE["file"]).name
    if not parquet.is_file() or sha256_file(parquet) != FAIRFACE["sha256"]:
        download(url(), parquet)
        if sha256_file(parquet) != FAIRFACE["sha256"]:
            parquet.unlink()
            raise SystemExit("FairFace is not the pinned file. Deleted it. Refusing.")
    features = json.loads(pq.read_schema(parquet).metadata[b"huggingface"])["info"]["features"]
    for field, names in LABELS.items():
        if features[field].get("names") != names:
            raise SystemExit(f"FairFace names its {field} labels {features[field].get('names')}. Refusing.")
    folder = root / "val"
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for row in pq.read_table(parquet, columns=["image", "age", "gender", "race"]).to_pylist():
        path = folder / Path(row["image"]["path"]).name
        if not path.is_file():
            path.write_bytes(row["image"]["bytes"])
        out.append((path, LABELS["race"][row["race"]], LABELS["gender"][row["gender"]], AGE_BANDS[LABELS["age"][row["age"]]]))
    return sorted(out, key=lambda item: int(item[0].stem) if item[0].stem.isdigit() else math.inf)


def score_at(tail, total, target):
    """The group's cutoff at `target`, or None when it has fewer than 1 / target pairs: its one
    highest score is not a rate."""
    return stats.cutoff_from_tail(tail, total, target) if total * target >= 1 else None


def high_pairs(embeddings, floor, block=1024):
    """Every pair i < j: the total, and the pairs scoring `floor` or more as (i, j, score)."""
    n = len(embeddings)
    found = ([], [], [])
    for start in range(0, n, block):
        part = embeddings[start : start + block] @ embeddings.T
        upper = np.arange(n)[None, :] > np.arange(start, start + len(part))[:, None]
        rows, cols = np.nonzero(upper & (part >= np.float32(floor)))
        found[0].append(rows + start)
        found[1].append(cols)
        found[2].append(part[rows, cols])
    i, j, s = (np.concatenate(x) if x else np.zeros(0) for x in found)
    return i.astype(np.int64), j.astype(np.int64), s.astype(np.float32)


def group_entry(members, total_photos, i, j, s, same, threshold):
    """One group's counts. `members` is a bool mask over compared photos; `same` marks pairs that
    are one photograph."""
    m = int(members.sum())
    pairs = m * (m - 1) // 2
    inside = members[i] & members[j]
    one_photo = int((inside & same).sum())
    kept = np.sort(s[inside & ~same])[::-1]
    t = np.float32(threshold)
    return {
        "photos": total_photos,
        "compared": rate(m, total_photos),
        "pairs": pairs,
        "one_photograph": one_photo,
        "false_match": rate(int((kept >= t).sum()), pairs - one_photo),
        # The lowest score at or under each rate, when the group has enough pairs to tell.
        "score_at_fmr": {f"{p:g}": score_at(kept, pairs - one_photo, p) for p in FMR_POINTS},
    }


def measure(items, faces, threshold, compare=None):
    """`items` is (path, race, sex, age band) a photo; `faces` the compared face of each, or None.

    A pair at or over the threshold is checked with `compare` (eval/same_photo.py's) for one
    photograph."""
    if compare is None:
        import same_photo

        compare = same_photo.compare
    kept = [k for k, face in enumerate(faces) if face is not None]
    if not kept:
        raise SystemExit("No FairFace photo has a compared face. Refusing.")
    labels = {"race": np.array([items[k][1] for k in kept], dtype=object),
              "sex": np.array([items[k][2] for k in kept], dtype=object),
              "age": np.array([items[k][3] for k in kept], dtype=object)}
    every = {"race": np.array([x[1] for x in items], dtype=object), "sex": np.array([x[2] for x in items], dtype=object),
             "age": np.array([x[3] for x in items], dtype=object)}
    embeddings = np.asarray([faces[k]["embedding"] for k in kept], dtype=np.float32)
    i, j, s = high_pairs(embeddings, min(FLOOR, threshold))
    same = np.zeros(len(s), dtype=bool)
    for n in np.nonzero(s >= np.float32(threshold))[0]:
        a, b = kept[i[n]], kept[j[n]]
        same[n] = bool(compare(str(items[a][0]), faces[a]["rect"], str(items[b][0]), faces[b]["rect"])["same"])
    section = {
        "what": WHAT,
        "source": source(),
        "threshold": threshold,
        "all_pairs": group_entry(np.ones(len(kept), dtype=bool), len(items), i, j, s, same, threshold),
        "by": {},
    }
    for name, fields in GROUPINGS.items():
        section["by"][name] = {}
        for value in sorted({tuple(every[f][k] for f in fields) for k in range(len(items))}):
            members = np.all([labels[f] == v for f, v in zip(fields, value)], axis=0)
            total = int(np.all([every[f] == v for f, v in zip(fields, value)], axis=0).sum())
            section["by"][name][" ".join(value)] = group_entry(members, total, i, j, s, same, threshold)
    section["highest"] = highest(section["by"])
    return section


# A set with identities and group labels (decisions §25), which the owner licenses and converts
# to a CSV: `path` (relative to the CSV's folder), `person`, and one column per group field.
LABELED_FMR_POINTS = (1e-3, 1e-4, 1e-5, 1e-6)
LABELED_WHAT = ("A licensed set with identities and group labels. Different-person pairs and same-person pairs "
                "within each group, at the manifest threshold. Nothing is counted twice: a pair of one person's "
                "photos is a same-person pair, never a false match.")


def read_labeled(csv_path: Path):
    """(group fields, [(path, person, {field: value})]). Refused when a column is missing or a
    person's labels differ between their photos."""
    with csv_path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        fields = [c for c in reader.fieldnames or [] if c not in ("path", "person")]
        if not {"path", "person"} <= set(reader.fieldnames or []) or not fields:
            raise SystemExit(f"{csv_path} needs the columns path, person, and at least one group field. Refusing.")
        items, seen = [], {}
        for row in reader:
            labels = {f: row[f] for f in fields}
            if seen.setdefault(row["person"], labels) != labels:
                raise SystemExit(f"{csv_path}: person {row['person']} has different group labels on two photos. Refusing.")
            items.append((csv_path.parent / row["path"], row["person"], labels))
    return fields, items


def labeled_entry(members, photos, persons, genuine, i, j, s, threshold):
    """One group's counts. `members` is a bool mask over compared photos; `genuine` maps a person to
    the scores of their own pairs, the first of them their first two compared photos."""
    t = np.float32(threshold)
    m = int(members.sum())
    counts = Counter(persons[members])
    people = sorted(counts)
    same_pairs = sum(c * (c - 1) // 2 for c in counts.values())
    different = m * (m - 1) // 2 - same_pairs
    tail = np.sort(s[members[i] & members[j] & (persons[i] != persons[j])])[::-1]
    scores = np.concatenate([genuine[p] for p in people if len(genuine[p])] or [np.zeros(0, np.float32)])
    first = [genuine[p][0] for p in people if len(genuine[p])]
    return {
        "photos": photos,
        "compared": rate(m, photos),
        "people": len(people),
        "different_person_pairs": different,
        "false_match": rate(int((tail >= t).sum()), different),
        "score_at_fmr": {f"{p:g}": score_at(tail, different, p) for p in LABELED_FMR_POINTS},
        "same_person_pairs": len(scores),
        "false_non_match": rate(int((scores < t).sum()), len(scores)),
        # One pair a person, as one poster against one photo sees it.
        "false_non_match_one_pair_per_person": rate(sum(1 for x in first if x < t), len(first)),
    }


def measure_labeled(fields, items, faces, threshold, source_name):
    """`items` is (path, person, labels) a photo, from read_labeled; `faces` the compared face of each, or None."""
    kept = [k for k, face in enumerate(faces) if face is not None]
    if not kept:
        raise SystemExit("No photo of the labeled set has a compared face. Refusing.")
    persons = np.array([items[k][1] for k in kept], dtype=object)
    embeddings = np.asarray([faces[k]["embedding"] for k in kept], dtype=np.float32)
    genuine = {}
    for person in sorted(set(persons)):
        own = np.nonzero(persons == person)[0]
        block = embeddings[own] @ embeddings[own].T
        genuine[person] = block[np.triu_indices(len(own), 1)].astype(np.float32)
    i, j, s = high_pairs(embeddings, min(FLOOR, threshold))
    labels = {f: np.array([items[k][2][f] for k in kept], dtype=object) for f in fields}
    every = {f: np.array([x[2][f] for x in items], dtype=object) for f in fields}
    groupings = {f: (f,) for f in fields}
    if len(fields) > 1:
        groupings["_and_".join(fields)] = tuple(fields)
    section = {
        "what": LABELED_WHAT,
        "source": source_name,
        "threshold": threshold,
        "all_pairs": labeled_entry(np.ones(len(kept), dtype=bool), len(items), persons, genuine, i, j, s, threshold),
        "by": {},
    }
    for name, group in groupings.items():
        section["by"][name] = {}
        for value in sorted({tuple(every[f][k] for f in group) for k in range(len(items))}):
            members = np.all([labels[f] == v for f, v in zip(group, value)], axis=0)
            photos = int(np.all([every[f] == v for f, v in zip(group, value)], axis=0).sum())
            section["by"][name][" ".join(value)] = labeled_entry(members, photos, persons, genuine, i, j, s, threshold)
    section["highest"] = highest(section["by"])
    return section


def highest(by):
    """The group whose false match rate could be highest (its 95% upper bound), in each grouping."""
    out = {}
    for name, groups in by.items():
        measured = {g: e for g, e in groups.items() if e["false_match"]["trials"]}
        if measured:
            group = max(measured, key=lambda g: (stats.upper95(measured[g]["false_match"]), g))
            out[name] = {"group": group, "false_match": measured[group]["false_match"]}
    return out
