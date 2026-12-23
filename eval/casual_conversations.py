#!/usr/bin/env python3
"""False matches and misses by age and skin tone, on Casual Conversations v2 (Meta, 2023).

    python3 eval/casual_conversations.py frames --videos DIR --annotations CasualConversationV2.json --out DIR
    python3 eval/casual_conversations.py measure --eval-bin eval/real/target/release/openworld-eval --out DIR

The set is licensed (decisions §25): 26,467 videos of 5,567 paid adults, who gave their own
age; annotators labeled apparent skin tone on the Monk scale. It has no race labels. The
license allows measuring fairness and bans sharing the videos or anything made from them, so
the frames and vectors stay in --out, outside this repository, on the machine that holds the
videos. Delete --out when the measurement is done. Only result.json, counts and rates, may leave.

`frames` saves the middle frame of each video: one photo a recording, so no same-person pair
is two frames of one clip. It can run again as more parts of the set arrive. `measure` runs
the evaluation's own detection, gates, embedder, and counting (demographics.measure_labeled).
"""

import argparse
import csv
import json
import os
import subprocess
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import real_faces  # noqa: E402

NAME = "Casual Conversations v2, Casual Conversations V2 Dataset License Agreement, 2023"
FIELDS = ("age", "skin_tone")
UNKNOWN = "unknown"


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
    if out.resolve().is_relative_to(real_faces.ROOT):
        raise SystemExit(f"{out} is inside the repository. The license bans sharing the set. Refusing.")


def middle_frame(video: Path, frame: Path):
    """The frame halfway through, at full size and turned upright. False when it cannot be read."""
    if frame.is_file():
        return True
    part = frame.with_suffix(".part.jpg")
    try:
        seconds = float(subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)],
            check=True, capture_output=True, text=True).stdout)
        real_faces.ffmpeg("-ss", f"{seconds / 2:.3f}", "-i", video, "-frames:v", "1", "-q:v", "2", part)
        part.replace(frame)
    except (subprocess.CalledProcessError, ValueError, FileNotFoundError):
        part.unlink(missing_ok=True)
        return False
    return True


def frames(args):
    rows = json.loads(Path(args.annotations).read_text(encoding="utf-8"))
    labels = person_labels(rows)
    folder = Path(args.out) / "frames"
    folder.mkdir(parents=True, exist_ok=True)
    videos = {p.name: p for p in Path(args.videos).rglob("*.mp4")}

    def save(row):
        name = row["video_name"]
        frame = folder / f"{Path(name).stem}.jpg"
        return frame.is_file() or (name in videos and middle_frame(videos[name], frame))

    with ThreadPoolExecutor(args.jobs) as pool:
        saved = [row for row, ok in zip(rows, pool.map(save, rows)) if ok]
    with (Path(args.out) / "set.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(("path", "person", *FIELDS))
        for row in saved:
            person = row["subject_id"]
            writer.writerow((f"frames/{Path(row['video_name']).stem}.jpg", person, *(labels[person][f] for f in FIELDS)))
    unread = sum(1 for row in rows if row["video_name"] in videos) - sum(1 for row in saved if row["video_name"] in videos)
    print(f"{len(saved)} of {len(rows)} videos have a frame; {unread} could not be read", file=sys.stderr)


def measure(args):
    out = Path(args.out)
    threshold, _ = real_faces.manifest_threshold(args.bundles, args.bundle)
    vectors = real_faces.Vectors(args.eval_bin, args.bundles, args.bundle, out / "cache", args.jobs, out, args.unit)
    named = SimpleNamespace(group_set=out / "set.csv", group_set_name=NAME)
    section, quality = real_faces.measure_group_set(named, vectors, threshold)
    result = {"bundle": args.bundle, "providers": sorted(vectors.providers), "groups_with_identities": section, "quality": quality}
    (out / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(out / "result.json", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("frames", help="save a frame of each video, and set.csv")
    one.add_argument("--videos", required=True, help="the unpacked videos, in any folders")
    one.add_argument("--annotations", required=True, help="CasualConversationV2.json")
    one.set_defaults(run=frames)
    two = commands.add_parser("measure", help="measure the saved frames")
    two.add_argument("--eval-bin", required=True, help="openworld-eval from eval/real")
    two.add_argument("--bundles", default=str(real_faces.ROOT / "bundles"))
    two.add_argument("--bundle", default="fast")
    two.add_argument("--unit", choices=["cpu", "fast"], default="cpu")
    two.set_defaults(run=measure)
    for command in (one, two):
        command.add_argument("--out", required=True, help="a folder outside the repository")
        command.add_argument("--jobs", type=int, default=os.cpu_count() or 2)
    args = parser.parse_args()
    outside_repository(Path(args.out))
    args.run(args)


if __name__ == "__main__":
    main()
