#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Save the lead photo of every open poster the app keeps, for the `posters` branch.

Run by .github/workflows/posters.yml on a schedule. It reads the public FBI list
from api.fbi.gov and each kept poster's lead photo from fbi.gov, with an honest
User-Agent and a pause before every request, the way Update posters does on a
phone. It never poses as a browser: a photo that is refused is left out.

The folder it writes holds `index.json` and `images/<sha256>.<ext>`, nothing
else. The workflow commits it as the only commit of the `posters` branch, so a
poster the FBI closes leaves the branch at the next run.

A phone uses a saved photo only for a poster that is open on the list it read
itself, only when fbi.gov did not give it the photo, and only when the photo's
SHA-256 is the one in the index (core/openworld-core/src/update.rs).
"""

import argparse
import datetime
import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "eval"))
import posters  # noqa: E402  The same classifier as the core, tested on shared cases.

SCHEMA = "openworld.saved-photos.v1"
USER_AGENT = "OpenWorld-posters/1 (+https://github.com/isaacy13/openworld)"
# The core's FBI hosts (update::fbi_url): exactly these, no subdomains.
HOSTS = ("api.fbi.gov", "www.fbi.gov", "fbi.gov")
MAX_IMAGE_BYTES = 20 << 20
MAX_LIST_BYTES = 8 << 20
PAUSE_SECONDS = 1.0
# Fewer saved than this share of the kept posters means fbi.gov refused this
# runner; the last saved copy is better than a thin one.
MIN_SAVED_SHARE = 0.8


def core_fbi_url(url):
    """`update::fbi_url`: https, one of HOSTS exactly, printable ASCII only."""
    if not isinstance(url, str) or not url.startswith("https://"):
        return False
    host = url[len("https://"):].split("/")[0].split("?")[0].split("#")[0].lower()
    return all(0x21 <= ord(c) <= 0x7E for c in url) and host in HOSTS


def lead_photo(item):
    """`update::lead_photo`: the first image only, `original` then `large`, on an FBI host.
    None when its caption credits someone else: OneX does not republish that photo."""
    images = item.get("images") if isinstance(item, dict) else None
    if not isinstance(images, list) or not images or not isinstance(images[0], dict):
        return None
    if posters.photo_refs(item)[0][0]["credited"]:
        return None
    for size in ("original", "large"):
        url = images[0].get(size)
        if isinstance(url, str) and core_fbi_url(url):
            return url
    return None


class FbiOnlyRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not core_fbi_url(newurl):
            raise urllib.error.HTTPError(newurl, code, "redirect off the FBI hosts refused", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


OPENER = urllib.request.build_opener(FbiOnlyRedirects)


def get(url, limit, attempts=3):
    if not core_fbi_url(url):
        raise OSError(f"not an FBI address: {url}")
    for attempt in range(1, attempts + 1):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with OPENER.open(request, timeout=120) as response:
                body = response.read(limit + 1)
            if len(body) > limit:
                raise OSError(f"over {limit} bytes")
            return body
        except urllib.error.HTTPError as error:
            # A refusal is an answer; asking again does not change it.
            if error.code in (401, 403, 404, 410):
                raise
            if attempt == attempts:
                raise
        except OSError:
            if attempt == attempts:
                raise
        time.sleep(2**attempt)


def save(out: Path, pause=PAUSE_SECONDS, fetch=get, sleep=time.sleep, now=None):
    """Write the folder. Returns (index, kept). Raises SystemExit when the run is too thin to publish."""
    items, total = posters.fetch_list(lambda url: fetch(url, MAX_LIST_BYTES), pause=pause, sleep=sleep)
    if total == 0 or len(items) < total:
        raise SystemExit(f"the FBI list was read only in part: {len(items)} of {total}")
    images = out / "images"
    images.mkdir(parents=True, exist_ok=True)
    kept, saved, refused = 0, [], 0
    for item in items:
        if posters.classify_item(item) is None:
            continue
        kept += 1
        url = lead_photo(item)
        if url is None:
            continue
        sleep(pause)
        try:
            body = fetch(url, MAX_IMAGE_BYTES)
        except OSError:
            refused += 1
            continue
        ext = posters.extension(body)
        if ext not in (".jpg", ".png", ".webp", ".gif"):
            # A challenge page or an error page, not a photo.
            refused += 1
            continue
        digest = hashlib.sha256(body).hexdigest()
        name = f"images/{digest}{ext}"
        (out / name).write_bytes(body)
        saved.append({"url": url, "sha256": digest, "file": name})
    with_photo = len(saved) + refused
    if with_photo and len(saved) < MIN_SAVED_SHARE * with_photo:
        raise SystemExit(f"fbi.gov gave {len(saved)} of {with_photo} photos; not publishing a thin copy")
    fetched_at = (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    index = {
        "schema": SCHEMA,
        "what": "The lead photo of each open FBI poster OpenWorld keeps, as fbi.gov served it to this run. "
                "A phone uses one only for a poster open on the list it read itself, when fbi.gov did not give it the photo.",
        "source": f"{posters.FBI_LIST} and the photos on fbi.gov",
        "fetched_at": fetched_at,
        "list_total": total,
        "kept": kept,
        "photos": sorted(saved, key=lambda entry: entry["url"]),
    }
    (out / "index.json").write_text(json.dumps(index, indent=1, sort_keys=True) + "\n")
    (out / "README.md").write_text(README.format(fetched_at=fetched_at, count=len(saved)))
    return index, kept


README = """# FBI poster photos, saved {fetched_at}

{count} photos: the lead photo of each open, named FBI missing or wanted poster that OpenWorld keeps,
as fbi.gov served it. Written by `.github/workflows/posters.yml` on the main branch; each run replaces
this branch with one new commit, so a poster the FBI closes leaves here at the next run.

These are the FBI's public posters. The FBI's own page for each poster is the authority. A photo whose
caption credits someone other than the FBI is left out. To ask for a photo to be removed, email
support@onexengineering.com or open an issue in this repository.
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True, help="an empty folder")
    args = parser.parse_args()
    if args.out.exists() and any(args.out.iterdir()):
        raise SystemExit(f"{args.out} is not empty")
    index, kept = save(args.out)
    print(f"FBI list: {index['list_total']} read, {kept} kept, {len(index['photos'])} photos saved", file=sys.stderr)


if __name__ == "__main__":
    main()
