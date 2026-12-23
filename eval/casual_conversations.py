#!/usr/bin/env python3
"""False matches and misses by age and skin tone, on Casual Conversations v2 (Meta, 2023).

    python3 eval/casual_conversations.py frames --frames DIR --annotations CasualConversationsV2.json --out DIR
    python3 eval/casual_conversations.py measure --eval-bin eval/real/target/release/openworld-eval --out DIR

The set is licensed (decisions §25): 26,467 videos of 5,567 paid adults, who gave their own
age; annotators labeled apparent skin tone on the Monk scale. It has no race labels. The
license allows measuring fairness and bans sharing the set, so the frames and vectors stay in
--out, outside this repository, on the machine that holds the set. Delete --out when the
measurement is done. Only the result files, counts and rates, may leave; an error in the
terminal can name a video, so do not share the log.

Meta publishes ten frames of each video (CCv2_frames_part_*.zip, in --frames); the videos
themselves are 3.9 TB and are not read. `frames` copies the middle one of each video's ten:
one photo a recording, so no same-person pair is two frames of one clip. It can run again as
more parts arrive. `measure` runs the evaluation's own detection, gates, embedder, and
counting (demographics.measure_labeled) on one path, `--unit cpu` or `--unit fast`
(decisions §22), and writes result-UNIT.json. Its cache knows a frame by its path: to make a
frame again, delete --out's cache too.
"""

import argparse
import csv
import json
import os
import re
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import real_faces  # noqa: E402

NAME = "Casual Conversations v2, Casual Conversations V2 Dataset License Agreement, 2023"
FIELDS = ("age", "skin_tone")
UNKNOWN = "unknown"
# <person>/<the video's name>_raw_frame<its number in the video>.jpg
FRAME = re.compile(r"(?:.*/)?(.+)_raw_frame(\d+)\.jpg")
LIMITS = [
    "Groups pool genders. False matches run higher between people of one gender (NIST IR 8280).",
    "Videos of one person may be from one day, so misses against an old photo are likely higher.",
    "Intervals treat pairs as independent; with several videos a person they are too narrow.",
    "Everyone is 18 or older: 'under 20' is ages 18 and 19 and says nothing about children.",
]


def age_band(age):
    """demographics.AGE_BANDS' bands, from an age in years."""
    try:
        years = int(age)
    except (TypeError, ValueError):
        return UNKNOWN
    return "under 20" if years < 20 else "20 to 39" if years < 40 else "40 to 59" if years < 60 else "60 and over"


def person_labels(rows):
    """One label a field for each person, whose videos can be labeled differently: the lowest
    age given, and the most common skin tone (the first in name order when tied)."""
    ages, tones = defaultdict(list), defaultdict(Counter)
    for row in rows:
        person = row["subject_id"]
        if age_band(row.get("age")) != UNKNOWN:
            ages[person].append(int(row["age"]))
        tone = (row.get("monk_skin_tone") or {}).get("scale")
        if tone:
            tones[person][tone] += 1
    return {person: {"age": age_band(min(ages[person], default=None)),
                     "skin_tone": min(tones[person], key=lambda t: (-tones[person][t], t), default=UNKNOWN)}
            for person in {row["subject_id"] for row in rows}}


def outside_repository(out: Path):
    # samefile, because a Mac's disk ignores case and a compared path does not.
    if any(p.exists() and p.samefile(real_faces.ROOT) for p in (out.resolve(), *out.resolve().parents)):
        raise SystemExit(f"{out} is inside the repository. The license bans sharing the set. Refusing.")


def frames(args):
    rows = json.loads(Path(args.annotations).read_text(encoding="utf-8"))
    labels = person_labels(rows)
    folder = Path(args.out) / "frames"
    folder.mkdir(parents=True, exist_ok=True)
    wanted = {Path(row["video_name"]).stem for row in rows if not (folder / f"{Path(row['video_name']).stem}.jpg").is_file()}
    for archive in sorted(Path(args.frames).glob("*.zip")):
        try:
            parts = zipfile.ZipFile(archive)
        except zipfile.BadZipFile:
            raise SystemExit(f"{archive.name} is not a whole zip. Is it still downloading? Refusing.")
        with parts:
            videos = defaultdict(list)
            for name in parts.namelist():
                found = FRAME.fullmatch(name)
                if found and found[1] in wanted:
                    videos[found[1]].append((int(found[2]), name))
            for video, numbered in videos.items():
                # Whole or absent, so a run that is cut short leaves no half frame.
                part = folder / f"{video}.part"
                part.write_bytes(parts.read(sorted(numbered)[len(numbered) // 2][1]))
                part.replace(folder / f"{video}.jpg")
            wanted -= videos.keys()
    saved = [row for row in rows if (folder / f"{Path(row['video_name']).stem}.jpg").is_file()]
    with (Path(args.out) / "set.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(("path", "person", *FIELDS))
        for row in saved:
            person = row["subject_id"]
            writer.writerow((f"frames/{Path(row['video_name']).stem}.jpg", person, *(labels[person][f] for f in FIELDS)))
    coverage = {"videos_annotated": len(rows), "frames_saved": len(saved), "videos_not_found": len(rows) - len(saved)}
    (Path(args.out) / "coverage.json").write_text(json.dumps(coverage) + "\n")
    print(coverage, file=sys.stderr)
    if not saved:
        raise SystemExit("No frame was saved. Refusing.")


def measure(args):
    out = Path(args.out)
    threshold, _ = real_faces.manifest_threshold(args.bundles, args.bundle)
    vectors = real_faces.Vectors(args.eval_bin, args.bundles, args.bundle, out / "cache", args.jobs, out, args.unit)
    named = SimpleNamespace(group_set=out / "set.csv", group_set_name=NAME)
    section, quality = real_faces.measure_group_set(named, vectors, threshold)
    result = {"bundle": args.bundle, "unit": args.unit, "providers": sorted(vectors.providers), "limits": LIMITS,
              "coverage": json.loads((out / "coverage.json").read_text()), "groups_with_identities": section, "quality": quality}
    path = out / f"result-{args.unit}.json"
    path.write_text(json.dumps(result, indent=2) + "\n")
    print(path, file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("frames", help="save a frame of each video, and set.csv")
    one.add_argument("--frames", required=True, help="the folder of CCv2_frames_part_*.zip")
    one.add_argument("--annotations", required=True, help="CasualConversationsV2.json")
    one.set_defaults(run=frames)
    two = commands.add_parser("measure", help="measure the saved frames")
    two.add_argument("--eval-bin", required=True, help="openworld-eval from eval/real")
    two.add_argument("--bundles", default=str(real_faces.ROOT / "bundles"))
    two.add_argument("--bundle", default="fast")
    two.add_argument("--unit", choices=["cpu", "fast"], default="cpu")
    two.set_defaults(run=measure)
    two.add_argument("--jobs", type=int, default=os.cpu_count() or 2)
    for command in (one, two):
        command.add_argument("--out", required=True, help="a folder outside the repository")
    args = parser.parse_args()
    outside_repository(Path(args.out))
    args.run(args)


if __name__ == "__main__":
    main()
