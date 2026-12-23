"""The FBI poster list and the poster-photo measurement for eval/real_faces.py.

The list is classified with the same rules as the core's `classify_item`
(core/openworld-core/src/update.rs). Both are tested on the same items in
eval/fbi_classify_cases.json, so the two copies cannot drift apart.

The list and the photos come from one saved snapshot (`write_snapshot`, written by
scripts/snapshot_posters.py onto the `poster-snapshots` branch), so every run and every
platform measures the same posters. Nothing about one person reaches the curve: no
uid, name, URL, caption, or photo. Only counts, rates, intervals, and thresholds do.
"""

import hashlib
import json
import re
import time
import urllib.parse
from collections import Counter
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations

import numpy as np

import stats
from stats import rate

FBI_LIST = "https://api.fbi.gov/wanted/v1/list"
SNAPSHOT_SCHEMA = "openworld.poster-snapshot.v1"
PAGE_SIZE = 50
# A pause before every list page and every photo, per download worker.
PAUSE_SECONDS = 1.0
DOWNLOAD_WORKERS = 2
MAX_PAGES = 200
# A few thousand photos at most: every poster's first photo, then second photos, and so on.
PHOTOS_PER_POSTER = 5
PHOTO_LIMIT = 4000
PHOTO_MAX_BYTES = 30 << 20
# Two photos of one poster this close are one picture saved twice, not two photos.
NEAR_DUPLICATE = 0.99
# Photos on different posters scoring this or more are checked for being one photograph
# (eval/same_photo.py). Below the cutoff, so every pair the curve could count is checked.
SAME_PHOTOGRAPH_SCREEN = 0.5
# The poster's own words. They are what the FBI wrote, not how a person describes themselves.
DEMOGRAPHIC_FIELDS = ("sex", "race", "race_raw")
IMPOSTOR_SETS = ("poster_x_poster", "poster_x_lfw")
# A caption that credits someone else: the FBI's permission to copy does not cover that photo.
CREDITED = re.compile(r"\bcourtesy\b|photo credit|credit:|copyright|©", re.IGNORECASE)
AGE_PROGRESSED = re.compile(r"progress|enhanced", re.IGNORECASE)
# "AMINA AND BELEL KANDIL": one poster, two people. Its photos are not a same-person pair.
MORE_THAN_ONE_PERSON = re.compile(r"\bAND\b|&|/")


# The core's classify_item, rule for rule.

RESOLVED = ("captured", "located", "recovered", "deceased", "surrendered", "found", "resolved")
# Rust's `str::trim` removes Unicode White_Space, which is not Python's `str.strip()` set.
RUST_WHITESPACE = "".join(map(chr, [0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x20, 0x85, 0xA0, 0x1680, *range(0x2000, 0x200B),
                                    0x2028, 0x2029, 0x202F, 0x205F, 0x3000]))
# Rust's `to_ascii_uppercase` and `to_ascii_lowercase` change ASCII letters only.
ASCII_UPPER = {c: c - 32 for c in range(ord("a"), ord("z") + 1)}
ASCII_LOWER = {c: c + 32 for c in range(ord("A"), ord("Z") + 1)}


def text_field(item, key):
    """`item.get(key).and_then(|v| v.as_str())`: a JSON string, or None."""
    value = item.get(key) if isinstance(item, dict) else None
    return value if isinstance(value, str) else None


def unnamed(title_up):
    t = title_up.strip(RUST_WHITESPACE)
    return (not t or t == "SEEKING INFORMATION" or t == "UNKNOWN" or t.startswith("UNKNOWN ") or "JOHN DOE" in t
            or "JANE DOE" in t or "UNIDENTIFIED" in t or "REMAINS" in t)


# The list's own codes for wanted posters, and the subjects of warrant-style posters filed under `default`.
WANTED_CLASSES = ("TEN", "TERRORIST", "FRAUDSTER", "CRIMES-AGAINST-CHILDREN", "LAW-ENFORCEMENT-ASSISTANCE")
WANTED_SUBJECTS = ("MOST WANTED", "TERRORIS", "FUGITIVE", "CRIMINAL ENTERPRISE", "VIOLENT CRIME", "WHITE-COLLAR", "WHILE-COLLAR",
                   "COUNTERINTELLIGENCE", "CYBER", "CRIMES AGAINST CHILDREN", "HUMAN TRAFFICKING", "TRANSNATIONAL REPRESSION",
                   "LAW ENFORCEMENT ASSISTANCE", "FRAUDSTER")


def classify(item):
    """(poster, None) for a kept item, or (None, why it was skipped). The order of the rules is the core's."""
    status = (text_field(item, "status") or "").translate(ASCII_LOWER)
    if any(word in status for word in RESOLVED):
        return None, "resolved"
    classification = text_field(item, "poster_classification") or ""
    title = (text_field(item, "title") or "").strip(RUST_WHITESPACE)
    raw_subjects = item.get("subjects") if isinstance(item, dict) else None
    subjects = "\n".join(s for s in raw_subjects if isinstance(s, str)) if isinstance(raw_subjects, list) else ""
    page = (text_field(item, "url") or "").translate(ASCII_LOWER)
    class_up, subjects_up, title_up = classification.translate(ASCII_UPPER), subjects.translate(ASCII_UPPER), title.translate(ASCII_UPPER)
    if "ECAP" in class_up or "ECAP" in subjects_up or "ENDANGERED CHILD" in subjects_up or "/ecap/" in page:
        return None, "ecap"
    if ("UNIDENTIFIED" in class_up or "UNIDENTIFIED" in subjects_up or "UNIDENTIFIED" in title_up or "REMAINS" in title_up
            or "/unidentified-persons/" in page):
        return None, "unidentified"
    if "HOMICIDES AND SEXUAL ASSAULTS" in subjects_up or "/homicides-and-sexual-assaults/" in page:
        return None, "victim_or_series"
    seeking = "SEEKING" in class_up or class_up == "INFORMATION" or "SEEKING INFORMATION" in subjects_up
    if seeking and unnamed(title_up):
        return None, "unnamed_seeking_information"
    parental = "PARENTAL KIDNAPPING" in subjects_up or "/parental-kidnappings/" in page
    missing = not parental and ("MISSING" in class_up or "KIDNAP" in class_up or "MISSING PERSONS" in subjects_up
                                or "KIDNAPPINGS" in subjects_up or "/vicap/missing-persons/" in page or "/wanted/kidnap/" in page)
    if missing:
        poster_class = "missing"
    elif seeking:
        if "TERRORISM" not in subjects_up:
            return None, "seeking_information"
        poster_class = "wanted"
    elif parental or "WANTED" in class_up or class_up in WANTED_CLASSES or any(s in subjects_up for s in WANTED_SUBJECTS):
        poster_class = "wanted"
    else:
        return None, "not_missing_or_wanted"
    if unnamed(title_up):
        return None, "unnamed"
    uid = text_field(item, "uid")
    url = text_field(item, "url")
    url = url if url is not None else "https://www.fbi.gov/wanted"
    if not (url.startswith("https://www.fbi.gov/") or url.startswith("https://fbi.gov/")):
        return None, "not_an_fbi_page"
    return {"id": uid if uid is not None else title, "class": poster_class, "title": title, "fbi_url": url}, None


def classify_item(item):
    return classify(item)[0]


# The list and its photos.


def fbi_host(url):
    """An https URL on fbi.gov or one of its subdomains."""
    if not isinstance(url, str):
        return False
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and (host == "fbi.gov" or host.endswith(".fbi.gov"))


def fetch_list(get, pause=PAUSE_SECONDS, page_size=PAGE_SIZE, max_pages=MAX_PAGES, sleep=time.sleep):
    """Every item of the list, page by page, until the `total` the first page states.

    `get(url)` returns the body. An item already read (the same uid) on a later
    page is not counted twice; the list can shift while it is paged. Returns
    (items, total)."""
    items, seen, total = [], set(), None
    for page in range(1, max_pages + 1):
        if page > 1:
            sleep(pause)
        body = json.loads(get(f"{FBI_LIST}?page={page}&pageSize={page_size}"))
        if total is None:
            total = int(body.get("total") or 0)
        got = body.get("items") or []
        for item in got:
            key = text_field(item, "uid") or json.dumps(item, sort_keys=True)
            if key not in seen:
                seen.add(key)
                items.append(item)
        if not got or len(items) >= total:
            break
    return items, total or 0


def demographics(item):
    """The poster's raw sex and race fields. An empty or missing field is `unknown`."""
    out = {}
    for field in DEMOGRAPHIC_FIELDS:
        value = item.get(field) if isinstance(item, dict) else None
        if value is not None and not isinstance(value, str):
            value = json.dumps(value, sort_keys=True)
        value = (value or "").strip()
        out[field] = value or "unknown"
    return out


# The poster's own words that tell whether two posters are one person. Only for the
# false-match review (`false_match_review`); never read by the curve.
REVIEW_FIELDS = (
    "aliases", "dates_of_birth_used", "age_range", "place_of_birth", "nationality", "sex", "race_raw", "hair", "eyes",
    "height_min", "height_max", "weight", "scars_and_marks", "subjects", "poster_classification", "person_classification",
    "field_offices", "possible_countries", "possible_states", "publication", "modified",
)
REVIEW_DESCRIPTION_CHARS = 600


def review_text(item):
    """The REVIEW_FIELDS the item has, and the start of its description."""
    if not isinstance(item, dict):
        return {}
    out = {field: item[field] for field in REVIEW_FIELDS if item.get(field) not in (None, "", [])}
    description = text_field(item, "description")
    if description:
        out["description"] = description[:REVIEW_DESCRIPTION_CHARS]
    return out


def photo_refs(item, per_poster=PHOTOS_PER_POSTER):
    """The poster's photos, largest size first, up to `per_poster`. Returns (refs, photos past the limit)."""
    images = item.get("images") if isinstance(item, dict) else None
    refs = []
    for image in images if isinstance(images, list) else []:
        if not isinstance(image, dict):
            continue
        url = image.get("original") or image.get("large")
        caption = image.get("caption") if isinstance(image.get("caption"), str) else ""
        refs.append({"url": url if isinstance(url, str) else None, "age_progressed": bool(AGE_PROGRESSED.search(caption)),
                     "caption": caption.strip()[:200]})
    return refs[:per_poster], max(0, len(refs) - per_poster)


def credited_urls(items):
    """Photos a caption credits to someone else, on any poster of the list."""
    urls = set()
    for item in items:
        images = item.get("images") if isinstance(item, dict) else None
        for image in images if isinstance(images, list) else []:
            if CREDITED.search(text_field(image, "caption") or ""):
                urls.update(filter(None, (text_field(image, "original"), text_field(image, "large"))))
    return urls


def summarize_list(items, total):
    """The kept posters, and the counts the curve may carry about the list."""
    kept, skipped, class_kept, class_skipped = [], Counter(), Counter(), Counter()
    past_limit = 0
    for item in items:
        poster, why = classify(item)
        raw = (text_field(item, "poster_classification") or "").strip() or "none"
        if poster is None:
            skipped[why] += 1
            class_skipped[raw] += 1
            continue
        class_kept[raw] += 1
        poster["groups"] = demographics(item)
        poster["text"] = review_text(item)
        poster["images"], extra = photo_refs(item)
        past_limit += extra
        kept.append(poster)
    summary = {
        "total": int(total),
        "items_read": len(items),
        "complete": bool(total) and len(items) >= total,
        "kept": dict(sorted(Counter(p["class"] for p in kept).items())),
        "skipped": dict(sorted(skipped.items())),
        "poster_classification_kept": dict(sorted(class_kept.items())),
        "poster_classification_skipped": dict(sorted(class_skipped.items())),
        "photos_listed": sum(len(p["images"]) for p in kept) + past_limit,
        "photos_past_the_per_poster_limit": past_limit,
        "per_poster_limit": PHOTOS_PER_POSTER,
    }
    return kept, summary


def sample_posters(kept, n):
    """Every k-th poster by id, so a sample is the same on every machine for the same list."""
    ordered = sorted(kept, key=lambda p: p["id"])
    if n is None or n >= len(ordered):
        return ordered
    return ordered[:: max(1, len(ordered) // n)][:n]


def plan_downloads(kept, limit=PHOTO_LIMIT):
    """Every poster's first photo, then every second photo, and so on, up to `limit`.

    A photo off fbi.gov is never fetched. Each photo left out gets its `outcome` here."""
    depth = max((len(p["images"]) for p in kept), default=0)
    order = [p["images"][k] for k in range(depth) for p in kept if k < len(p["images"])]
    todo = []
    for image in order:
        if not image["url"]:
            image["outcome"] = "no_url"
        elif not fbi_host(image["url"]):
            image["outcome"] = "off_fbi_gov"
        elif len(todo) >= limit:
            image["outcome"] = "over_the_photo_limit"
        else:
            todo.append(image)
    return todo


def extension(body):
    if body[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if body[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if body[:4] == b"RIFF" and body[8:12] == b"WEBP":
        return ".webp"
    if body[:4] == b"GIF8":
        return ".gif"
    return ".bin"


def download_photos(kept, folder, get, pause=PAUSE_SECONDS, workers=DOWNLOAD_WORKERS, limit=PHOTO_LIMIT, sleep=time.sleep):
    """Each planned photo, saved under its own SHA-256 so a changed photo is a new file.

    Sets `path` and `sha256` on a downloaded photo, `outcome` on one that failed."""
    todo = plan_downloads(kept, limit)
    folder.mkdir(parents=True, exist_ok=True)

    def one(image):
        sleep(pause)
        try:
            body = get(image["url"])
        except OSError as error:
            image["outcome"] = getattr(error, "outcome", "download_failed")
            return
        digest = hashlib.sha256(body).hexdigest()
        path = folder / f"{digest}{extension(body)}"
        if not path.exists():
            part = path.with_suffix(path.suffix + ".part")
            part.write_bytes(body)
            part.replace(path)
        image["sha256"], image["path"] = digest, str(path)

    with ThreadPoolExecutor(max(1, workers)) as pool:
        list(pool.map(one, todo))
    return todo


# The saved snapshot.


def write_snapshot(out: Path, items, total, fetched_at, photos):
    """`list.json` (every list item as the API gave it) and `photos.json` (each planned photo
    by URL: its file and SHA-256, or why it is missing), beside the photos in `out/images`."""
    listing = {"schema": SNAPSHOT_SCHEMA, "source": FBI_LIST, "fetched_at": fetched_at, "total": int(total), "items": items}
    saved = {}
    for image in photos:
        if image.get("path"):
            saved[image["url"]] = {"file": f"images/{Path(image['path']).name}", "sha256": image["sha256"]}
        else:
            saved[image["url"]] = {"outcome": image.get("outcome", "download_failed")}
    (out / "list.json").write_text(json.dumps(listing, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
    (out / "photos.json").write_text(json.dumps({"schema": SNAPSHOT_SCHEMA, "photos": saved}, indent=1, sort_keys=True) + "\n")


def read_snapshot(folder: Path):
    """(items, total, fetched_at, get) from a saved snapshot. `get(url)` gives a saved photo's
    bytes once its SHA-256 matches, and raises OSError for a photo the snapshot lacks."""
    listing = json.loads((folder / "list.json").read_text())
    photos = json.loads((folder / "photos.json").read_text())
    if listing.get("schema") != SNAPSHOT_SCHEMA or photos.get("schema") != SNAPSHOT_SCHEMA:
        raise SystemExit(f"{folder} is not a poster snapshot ({SNAPSHOT_SCHEMA}). Refusing.")

    def get(url):
        entry = photos["photos"].get(url) or {}
        if "file" not in entry:
            error = OSError(f"the snapshot has no photo for {url}")
            error.outcome = entry.get("outcome", "download_failed")
            raise error
        body = (folder / entry["file"]).read_bytes()
        if hashlib.sha256(body).hexdigest() != entry["sha256"]:
            raise SystemExit(f"{entry['file']} is not the photo the snapshot names. Refusing.")
        return body

    return listing["items"], listing["total"], listing["fetched_at"], get


# The measurement.


def normalized_name(title):
    return " ".join(re.sub(r"[^A-Z0-9]+", " ", title.translate(ASCII_UPPER)).split())


def names_more_than_one(title):
    return bool(MORE_THAN_ONE_PERSON.search(title.translate(ASCII_UPPER)))


def person_clusters(posters):
    """One id per person: posters with the same name, the same photo file, or the same
    photograph (`same_photograph`, set by `link_same_photographs`) are one person.

    The same person can be on two posters (a wanted poster and a kidnapping
    poster, or a poster that was reissued), and a group poster carries its members'
    photos. Their pairs are left out, not counted as different people."""
    parent = list(range(len(posters)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    first = {}
    for i, poster in enumerate(posters):
        keys = [("photo", image["sha256"]) for image in poster["images"] if image.get("sha256")]
        if poster.get("same_photograph"):
            keys += [("poster", poster["id"])] + [("poster", other) for other in poster["same_photograph"]]
        name = normalized_name(poster["title"])
        if name:
            keys.append(("name", name))
        for key in keys:
            if key in first:
                parent[find(i)] = find(first[key])
            else:
                first[key] = i
    roots = [find(i) for i in range(len(posters))]
    if not roots:
        return np.zeros(0, dtype=np.int64)
    return np.unique(roots, return_inverse=True)[1].astype(np.int64)


def poster_reason(poster):
    """Why a poster has no compared face: `no_photo_listed`, or its photos' most common outcome."""
    outcomes = Counter(image.get("outcome", "not_measured") for image in poster["images"])
    if not outcomes:
        return "no_photo_listed"
    return max(sorted(outcomes), key=outcomes.get)


def pairs_at_or_above(embeddings, groups, threshold, block=1024):
    """Every pair i < j of different groups scoring at or above `threshold`."""
    n = len(embeddings)
    t = np.float32(threshold)
    found = ([], [], [])
    cols = np.arange(n)[None, :]
    for start in range(0, n, block):
        stop = min(n, start + block)
        part = embeddings[start:stop] @ embeddings.T
        keep = (cols > np.arange(start, stop)[:, None]) & (groups[start:stop, None] != groups[None, :]) & (part >= t)
        rows, hit = np.nonzero(keep)
        found[0].append(rows + start)
        found[1].append(hit)
        found[2].append(part[rows, hit])
    return tuple(np.concatenate(x) if x else np.zeros(0) for x in found)


def cross_at_or_above(a, b, threshold, block=512):
    """Every (i in a, j in b) scoring at or above `threshold`."""
    t = np.float32(threshold)
    found = ([], [], [])
    for start in range(0, len(a), block):
        part = a[start : start + block] @ b.T
        rows, hit = np.nonzero(part >= t)
        found[0].append(rows + start)
        found[1].append(hit)
        found[2].append(part[rows, hit])
    return tuple(np.concatenate(x) if x else np.zeros(0) for x in found)


def different_pairs(counts):
    """Pairs of photos of different people, given each person's photo count."""
    counts = np.asarray(counts, dtype=np.int64)
    total = int(counts.sum())
    return (total * total - int((counts * counts).sum())) // 2


def bootstrap_false_match(weights, ga, gb, totals):
    a, b, trials, _ = stats.aggregate_pairs(ga, gb, np.ones(len(ga)))
    return stats.bootstrap_rate(stats.pair_sums(weights, a, b, trials), totals)


def compared_photos(posters):
    """(poster, its compared photos, each file once) for every poster with a compared photo."""
    compared = []
    for poster in posters:
        seen, mine = set(), []
        for image in poster["images"]:
            if image.get("outcome") == "compared" and image["sha256"] not in seen:
                seen.add(image["sha256"])
                mine.append(image)
        if mine:
            compared.append((poster, mine))
    return compared


def link_same_photographs(posters, compare=None, screen=SAME_PHOTOGRAPH_SCREEN):
    """Mark posters that carry one photograph as one person, and say which photos showed it.

    Every pair of compared photos on posters not already one person (by name or file)
    that scores `screen` or more is checked with `compare` (eval/same_photo.py's, on the
    files and the face boxes). A pair that is one photograph adds the other poster's id
    to each poster's `same_photograph`. The check reads pixels, not who the person is.
    Returns every checked pair, with its measurements, for the review file."""
    if compare is None:
        import same_photo

        compare = same_photo.compare
    for poster in posters:
        poster.pop("same_photograph", None)
    compared = compared_photos(posters)
    if not compared:
        return []
    cluster = person_clusters([p for p, _ in compared])
    owner = np.array([i for i, (_, mine) in enumerate(compared) for _ in mine], dtype=np.int64)
    photo = [image for _, mine in compared for image in mine]
    emb = np.array([image["embedding"] for image in photo], dtype=np.float32)
    pi, pj, ps = pairs_at_or_above(emb, cluster[owner], np.float32(screen))
    checked = []
    for i, j, score in sorted(zip(pi.astype(np.int64), pj.astype(np.int64), ps), key=lambda t: -t[2]):
        a, b = compared[owner[i]][0], compared[owner[j]][0]
        found = compare(photo[i]["path"], photo[i]["rect"], photo[j]["path"], photo[j]["rect"])
        if found["same"]:
            a.setdefault("same_photograph", []).append(b["id"])
            b.setdefault("same_photograph", []).append(a["id"])
        checked.append({"score": round(float(score), 4), **found,
                        "posters": [{"title": p["title"], "fbi_url": p["fbi_url"]} for p in (a, b)],
                        "photos": [{"url": photo[k]["url"], "caption": photo[k].get("caption", "")} for k in (i, j)]})
    return checked


def false_match_review(posters, threshold, near_duplicate=NEAR_DUPLICATE, same_photographs=()):
    """Every pair of different posters whose photos match at `threshold`, for a person to read.

    The same posters, photos, and merge rule as `statistics`, so these are the false
    matches the curve counts. Each entry is one pair of posters, with their FBI pages,
    the poster's own words (REVIEW_FIELDS), and every photo pair that matched. It answers
    one question from the posters' text: are these one person filed under two names?
    It is a separate file for review, not part of the curve. `same_photographs` is what
    `link_same_photographs` returned: the pairs merged as one photograph are listed too."""
    merged = [entry for entry in same_photographs if entry["same"]]
    compared = compared_photos(posters)
    if not compared:
        return {"threshold": threshold, "poster_pairs": [], "photo_pairs": 0, "merged_as_one_photograph": merged}
    cluster = person_clusters([p for p, _ in compared])
    owner = np.array([i for i, (_, mine) in enumerate(compared) for _ in mine], dtype=np.int64)
    photo = [image for _, mine in compared for image in mine]
    emb = np.array([image["embedding"] for image in photo], dtype=np.float32)
    pi, pj, ps = pairs_at_or_above(emb, cluster[owner], np.float32(threshold))
    by_posters = {}
    for i, j, score in zip(pi.astype(np.int64), pj.astype(np.int64), ps):
        a, b = sorted((int(owner[i]), int(owner[j])), key=lambda k: compared[k][0]["id"])
        if a != int(owner[i]):
            i, j = j, i
        by_posters.setdefault((a, b), []).append({
            "score": round(float(score), 4),
            "near_duplicate": bool(score >= np.float32(near_duplicate)),
            "photos": [{"url": photo[k]["url"], "caption": photo[k].get("caption", ""),
                        "age_progressed": photo[k]["age_progressed"]} for k in (i, j)],
        })

    def side(k):
        poster = compared[k][0]
        return {"title": poster["title"], "fbi_url": poster["fbi_url"], "class": poster["class"],
                "groups": poster["groups"], "text": poster.get("text", {})}

    entries = []
    for (a, b), hits in by_posters.items():
        hits.sort(key=lambda h: -h["score"])
        groups_a, groups_b = compared[a][0]["groups"], compared[b][0]["groups"]
        entries.append({
            "best_score": hits[0]["score"],
            "near_duplicate": hits[0]["near_duplicate"],
            "same_sex_group": groups_a["sex"] if groups_a["sex"] == groups_b["sex"] else None,
            "posters": [side(a), side(b)],
            "photo_pairs": hits,
        })
    entries.sort(key=lambda e: (-e["best_score"], e["posters"][0]["fbi_url"]))
    return {
        "threshold": threshold,
        "what": ("Pairs of different posters (after merging by name, photo file, and photograph) "
                 "whose photos match at the threshold."),
        "question": "From the posters' text alone: is each pair one person on two posters? Do not decide it from the faces.",
        "merge_rule": MERGE_RULE,
        "photo_pairs": int(len(pi)),
        "poster_pairs": entries,
        "merged_as_one_photograph": merged,
    }


MERGE_RULE = ("Posters with the same name, the same photo file, or the same photograph (one picture resized, "
              "recompressed, or cropped; eval/same_photo.py, which reads pixels, not faces) are one person.")


def statistics(posters, lfw_embeddings, lfw_names, threshold, replicates=1000, seed=20261019):
    """False matches, misses, and their groups, at `threshold`.

    `posters` are kept posters whose photos carry `outcome` and, when compared,
    `embedding` and `sha256`. `lfw_embeddings` are the public: one compared
    face per LFW photo, `lfw_names` its person."""
    t = np.float32(threshold)
    outcomes, reasons = Counter(), Counter()
    compared, repeated = [], 0
    for poster in posters:
        seen, mine = set(), []
        for image in poster["images"]:
            outcomes[image.get("outcome", "not_measured")] += 1
            if image.get("outcome") != "compared":
                continue
            if image["sha256"] in seen:
                repeated += 1
                continue
            seen.add(image["sha256"])
            mine.append(image)
        if mine:
            compared.append((poster, mine))
        else:
            reasons[poster_reason(poster)] += 1
    lfw = np.ascontiguousarray(lfw_embeddings, dtype=np.float32)
    dim = len(compared[0][1][0]["embedding"]) if compared else (lfw.shape[1] if lfw.ndim == 2 else 1)
    lfw = lfw.reshape(-1, dim) if lfw.size else np.zeros((0, dim), dtype=np.float32)
    cluster = person_clusters([p for p, _ in compared])
    clusters = int(cluster.max()) + 1 if len(cluster) else 0
    owner = np.array([i for i, (_, mine) in enumerate(compared) for _ in mine], dtype=np.int64)
    emb = np.array([image["embedding"] for _, mine in compared for image in mine], dtype=np.float32).reshape(-1, dim)
    img_cluster = cluster[owner] if len(owner) else np.zeros(0, dtype=np.int64)
    img_groups = {f: np.array([compared[o][0]["groups"][f] for o in owner], dtype=object) for f in DEMOGRAPHIC_FIELDS}
    lfw_labels, lfw_ids = np.unique(np.asarray(list(lfw_names), dtype=str), return_inverse=True)
    lfw_ids = lfw_ids.astype(np.int64).reshape(-1)
    lfw_counts = np.bincount(lfw_ids, minlength=len(lfw_labels))

    w_posters = stats.bootstrap_weights(clusters, replicates, seed)
    w_public = stats.bootstrap_weights(len(lfw_labels), replicates, seed + 1)
    w_both = np.hstack([w_posters, w_public])
    public_drawn = w_public @ lfw_counts

    # Posters against posters.
    pi, pj, ps = pairs_at_or_above(emb, img_cluster, t)
    pi, pj = pi.astype(np.int64), pj.astype(np.int64)

    def poster_pairs(mask):
        counts = np.bincount(img_cluster[mask], minlength=clusters)
        hit = mask[pi] & mask[pj]
        boot = bootstrap_false_match(w_posters, img_cluster[pi[hit]], img_cluster[pj[hit]], stats.impostor_totals(w_posters, counts))
        return rate(int(hit.sum()), different_pairs(counts), boot), hit

    # Posters against the public.
    xi, xj, xs = cross_at_or_above(emb, lfw, t)
    xi, xj = xi.astype(np.int64), xj.astype(np.int64)

    def public_pairs(mask):
        counts = np.bincount(img_cluster[mask], minlength=clusters)
        hit = mask[xi]
        totals = (w_posters @ counts) * public_drawn
        boot = bootstrap_false_match(w_both, img_cluster[xi[hit]], clusters + lfw_ids[xj[hit]], totals)
        return rate(int(hit.sum()), int(mask.sum()) * len(lfw), boot), hit

    every = np.ones(len(emb), dtype=bool)
    impostor = {}
    for kind, measure, (ia, ib, scores), what in (
        ("poster_x_poster", poster_pairs, (pi, pj, ps),
         "Every pair of compared poster photos of different people."),
        ("poster_x_lfw", public_pairs, (xi, xj, xs),
         "Every compared poster photo against every compared LFW face (enlarged 2x), the public."),
    ):
        fm, _ = measure(every)
        ga = img_cluster[ia]
        gb = img_cluster[ib] if kind == "poster_x_poster" else clusters + lfw_ids[ib]
        other = ib if kind == "poster_x_poster" else len(emb) + ib
        by_group = {}
        for field in DEMOGRAPHIC_FIELDS:
            values = img_groups[field]
            by_group[field] = {}
            for value in sorted(set(values.tolist())):
                mask = values == value
                entry, _ = measure(mask)
                entry["photos"] = int(mask.sum())
                entry["posters"] = int(len(set(owner[mask].tolist())))
                by_group[field][value] = entry
        impostor[kind] = {
            "what": what,
            "false_match": fm,
            "false_match_spread": stats.false_match_spread(ia, other, ga, gb),
            "false_matches_at_or_above_near_duplicate": int(np.count_nonzero(np.asarray(scores, dtype=np.float32) >= np.float32(NEAR_DUPLICATE))),
            "by_group": by_group,
            "by_group_rule": ("Both posters in the group." if kind == "poster_x_poster" else "The poster in the group, against every LFW face."),
        }

    # One poster's own photos.
    gen_s, gen_g, gen_aged, one_s, one_g = [], [], [], [], []
    more_than_one = near_duplicates = with_two = 0
    for index, (poster, mine) in enumerate(compared):
        if len(mine) < 2:
            continue
        if names_more_than_one(poster["title"]):
            more_than_one += 1
            continue
        with_two += 1
        vectors = [np.asarray(image["embedding"], dtype=np.float32) for image in mine]
        first = True
        for a, b in combinations(range(len(mine)), 2):
            score = np.float32(vectors[a] @ vectors[b])
            if score >= np.float32(NEAR_DUPLICATE):
                near_duplicates += 1
                continue
            gen_s.append(score)
            gen_g.append(int(cluster[index]))
            gen_aged.append(mine[a]["age_progressed"] or mine[b]["age_progressed"])
            if first:
                one_s.append(score)
                one_g.append(int(cluster[index]))
                first = False
    gen_s, gen_aged = np.asarray(gen_s, dtype=np.float32), np.asarray(gen_aged, dtype=bool)
    miss = gen_s < t
    one_miss = np.asarray(one_s, dtype=np.float32) < t

    def missed(mask):
        g = [x for x, keep in zip(gen_g, mask) if keep]
        flags = miss[mask]
        return rate(int(flags.sum()), int(mask.sum()), stats.grouped_pair_rate(w_posters, g, g, flags))

    genuine = {
        "what": ("Pairs of different photos on one poster, which names one person. These include "
                 "age-progressions and photos taken years apart, so a miss here is often an old or drawn face."),
        "posters_with_two_or_more_compared_photos": with_two,
        "posters_left_out_naming_more_than_one_person": more_than_one,
        "pairs_left_out_as_the_same_picture": near_duplicates,
        "near_duplicate_score": NEAR_DUPLICATE,
        "false_non_match": missed(np.ones(len(gen_s), dtype=bool)),
        "false_non_match_one_pair_per_poster": rate(int(one_miss.sum()), len(one_s),
                                                    stats.grouped_pair_rate(w_posters, one_g, one_g, one_miss)),
        "false_non_match_with_an_age_progressed_photo": missed(gen_aged),
        "false_non_match_without_one": missed(~gen_aged),
        "age_progressed_rule": "A photo whose caption says age-progressed or enhanced.",
    }

    pp, pl = impostor["poster_x_poster"]["false_match"], impostor["poster_x_lfw"]["false_match"]
    fmr = max(pp["rate"] or 0.0, pl["rate"] or 0.0)
    upper = max(stats.upper95(pp), stats.upper95(pl))
    section = {
        "threshold": threshold,
        "posters": len(posters),
        "posters_with_a_compared_face": rate(len(compared), len(posters)),
        "posters_without_a_compared_face": {"count": len(posters) - len(compared), "reasons": dict(sorted(reasons.items()))},
        "photos": {
            "measured": sum(len(p["images"]) for p in posters),
            "compared": int(len(emb)),
            "outcomes": dict(sorted(outcomes.items())),
            "same_file_twice_on_a_poster": repeated,
        },
        "people": {
            "posters_compared": len(compared),
            "people_after_merging": clusters,
            "posters_joined_by_the_same_photograph": sum(1 for p, _ in compared if p.get("same_photograph")),
            "rule": MERGE_RULE + " Their pairs are neither different-person nor same-person pairs.",
        },
        "public": {"lfw_faces": int(len(lfw)), "lfw_people": int(len(lfw_labels))},
        "impostor": impostor,
        "genuine": genuine,
        "chance": {
            "fmr": fmr,
            "fmr_upper95": upper,
            "source": "The higher of the poster x poster and poster x LFW rates, and the higher upper bound.",
            "posters": len(compared),
            "what": ("Expected false candidates in one scan against every poster with a compared face, "
                     "one vector per poster: FMR x posters x compared faces."),
            "per_scan": stats.chance_rows(fmr, upper, posters=(len(compared),)),
        },
        "intervals": (
            f"wilson95 treats pairs as independent. identity_bootstrap95 resamples the {clusters} poster people "
            f"and the {len(lfw_labels)} LFW people {replicates} times (seed {seed}), so a person's pairs move together."
        ),
    }
    return section
