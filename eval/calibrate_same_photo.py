"""Reproduce the numbers behind eval/same_photo.py's thresholds, on LFW.

    python3 eval/calibrate_same_photo.py --eval-bin eval/real/target/release/openworld-eval \
        --lfw ~/.cache/openworld-eval/lfw --out /tmp/same-photo.json

Four sets, each a pair of pictures and the face found in each:

- copies: an LFW photo against a copy of itself, resized (0.5x to 2x), recompressed
  (JPEG quality 35 to 85), cropped around the face, re-toned or turned gray, or pasted
  into a montage. Every one should be judged the same photograph.
- alike: the most alike different photographs of one person (the highest embedding
  scores within each LFW person). LFW holds some true duplicates among them, so a few
  are expected to be judged the same; the README lists the count.
- other_people: random pairs of different people. None should be judged the same.
- face_swapped: an LFW photo against itself with another person's face pasted into the
  face box. Everything but the face is one photograph. None should be judged the same.

Nothing is committed but this script; the photos stay in --lfw and a temporary folder.
"""

import argparse
import json
import random
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import same_photo  # noqa: E402

ROOT = HERE.parent


def rows_for(eval_bin, paths, bundles):
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as handle:
        handle.write("\n".join(map(str, paths)))
    done = subprocess.run([eval_bin, "vectors", "--bundles", bundles, "--bundle", "fast", "--list", handle.name,
                           "--enlarge", "1"], capture_output=True, text=True, check=True)
    Path(handle.name).unlink()
    return {row["path"]: row for row in map(json.loads, done.stdout.splitlines())}


def center(row):
    faces = [f for f in row.get("faces") or [] if f.get("embedding") is not None]
    if not faces:
        return None
    return min(faces, key=lambda f: (f["rect"][0] + f["rect"][2] / 2 - row["width"] / 2) ** 2
               + (f["rect"][1] + f["rect"][3] / 2 - row["height"] / 2) ** 2)


def main():
    from PIL import Image, ImageEnhance

    parser = argparse.ArgumentParser()
    parser.add_argument("--eval-bin", required=True)
    parser.add_argument("--lfw", required=True, help="the unpacked LFW folder, one folder per person")
    parser.add_argument("--bundles", default=str(ROOT / "bundles"))
    parser.add_argument("--copies", type=int, default=400)
    parser.add_argument("--alike", type=int, default=3000)
    parser.add_argument("--others", type=int, default=1000)
    parser.add_argument("--swaps", type=int, default=300)
    parser.add_argument("--seed", type=int, default=20261205)
    parser.add_argument("--out")
    args = parser.parse_args()
    rnd = random.Random(args.seed)

    paths = sorted(str(p.resolve()) for p in Path(args.lfw).glob("*/*.jpg"))
    rows = rows_for(args.eval_bin, paths, args.bundles)
    face = {p: center(rows[p]) for p in paths}
    face = {p: f for p, f in face.items() if f is not None}
    people = defaultdict(list)
    for p in face:
        people[Path(p).parent.name].append(p)
    usable = sorted(face)
    tmp = tempfile.TemporaryDirectory()
    out_dir = Path(tmp.name)

    # Copies of one photograph.
    made = []
    for i, src in enumerate(rnd.sample(usable, args.copies)):
        img = Image.open(src).convert("RGB")
        x, y, w, h = face[src]["rect"]
        cx, cy, s = x + w / 2, y + h / 2, max(w, h)
        kind = rnd.choice(["resize", "crop", "montage", "tone"])
        if kind in ("crop", "montage"):
            m = rnd.uniform(1.2, 2.4)
            img = img.crop((max(0, int(cx - m * s * rnd.uniform(0.8, 1.2))), max(0, int(cy - m * s * rnd.uniform(0.8, 1.2))),
                            min(img.width, int(cx + m * s * rnd.uniform(0.8, 1.2))),
                            min(img.height, int(cy + m * s * rnd.uniform(0.8, 1.2)))))
        if kind == "tone" or rnd.random() < 0.3:
            img = ImageEnhance.Contrast(img).enhance(rnd.uniform(0.7, 1.3))
            img = ImageEnhance.Brightness(img).enhance(rnd.uniform(0.8, 1.2))
            if rnd.random() < 0.5:
                img = img.convert("L").convert("RGB")
        f = rnd.uniform(0.5, 2.0)
        img = img.resize((max(8, int(img.width * f)), max(8, int(img.height * f))), Image.LANCZOS)
        if kind == "montage":
            canvas = Image.new("RGB", (img.width * 3, img.height * 2), tuple(rnd.randrange(256) for _ in range(3)))
            canvas.paste(img, (img.width * rnd.randrange(3), img.height * rnd.randrange(2)))
            img = canvas
        path = out_dir / f"copy-{i:04d}.jpg"
        img.save(path, quality=rnd.randint(35, 85))
        made.append((src, str(path), kind))
    copy_rows = rows_for(args.eval_bin, [m[1] for m in made], args.bundles)
    copies = []
    for src, path, kind in made:
        found = center(copy_rows[path])
        # A copy whose centre face is someone else in the picture is not this face's copy.
        if found is None or float(np.dot(face[src]["embedding"], found["embedding"])) < 0.6:
            continue
        copies.append({"kind": kind, **same_photo.compare(src, face[src]["rect"], path, found["rect"])})

    # The most alike different photographs of one person.
    alike_pairs = []
    for ps in people.values():
        if len(ps) < 2:
            continue
        e = np.array([face[p]["embedding"] for p in ps], dtype=np.float32)
        sim = e @ e.T
        i, j = np.triu_indices(len(ps), 1)
        alike_pairs += [(float(sim[a, b]), ps[a], ps[b]) for a, b in zip(i, j)]
    alike_pairs.sort(reverse=True)
    alike = [same_photo.compare(a, face[a]["rect"], b, face[b]["rect"]) for _, a, b in alike_pairs[: args.alike]]

    # Different people.
    others = []
    while len(others) < args.others:
        a, b = rnd.sample(usable, 2)
        if Path(a).parent != Path(b).parent:
            others.append(same_photo.compare(a, face[a]["rect"], b, face[b]["rect"]))

    # Another face in the same photograph's face box.
    swapped = []
    while len(swapped) < args.swaps:
        a, b = rnd.sample(usable, 2)
        if Path(a).parent == Path(b).parent:
            continue
        ia, ib = Image.open(a).convert("RGB"), Image.open(b).convert("RGB")
        (x, y, w, h), (x2, y2, w2, h2) = face[a]["rect"], face[b]["rect"]
        m = 0.15
        box_a = (int(x - m * w), int(y - m * h), int(x + w + m * w), int(y + h + m * h))
        box_b = (int(x2 - m * w2), int(y2 - m * h2), int(x2 + w2 + m * w2), int(y2 + h2 + m * h2))
        ia.paste(ib.crop(box_b).resize((box_a[2] - box_a[0], box_a[3] - box_a[1])), box_a[:2])
        path = out_dir / f"swap-{len(swapped):04d}.jpg"
        ia.save(path, quality=90)
        swapped.append(same_photo.compare(a, face[a]["rect"], str(path), face[a]["rect"]))

    def summary(results):
        ncc = [r["face_ncc"] for r in results if r["face_ncc"] is not None]
        return {"pairs": len(results), "judged_same": sum(r["same"] for r in results),
                "inliers_min": min(r["inliers"] for r in results), "inliers_max": max(r["inliers"] for r in results),
                "face_ncc_min": min(ncc) if ncc else None, "face_ncc_max": max(ncc) if ncc else None}

    report = {"thresholds": {k: getattr(same_photo, k) for k in ("WINDOW_PX", "WINDOW_FACES", "MIN_INLIERS", "MIN_FRACTION",
                                                                "SCALE_SLACK", "TURN_SLACK", "CENTRE_SLACK", "FACE_NCC")},
              "seed": args.seed,
              "copies": summary(copies), "alike": summary(alike), "other_people": summary(others),
              "face_swapped": summary(swapped)}
    text = json.dumps(report, indent=2)
    print(text)
    if args.out:
        Path(args.out).write_text(text + "\n")
    tmp.cleanup()


if __name__ == "__main__":
    main()
