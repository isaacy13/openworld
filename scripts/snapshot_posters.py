#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Save one snapshot of the FBI list and its poster photos for the evaluation (decisions §24).

Run by .github/workflows/poster-snapshot.yml. It reads api.fbi.gov and fbi.gov the way
scripts/save_posters.py does: an honest User-Agent, the core's FBI hosts only, a pause
before every request, a refused photo left out. The folder it writes holds:

    list.json    every item of the list as the API returned it, and when it was read
    photos.json  each photo the evaluation reads (eval/posters.py `plan_downloads`), by URL:
                 its file and SHA-256, or why it is missing
                 (a photo credited to someone other than the FBI is never saved: `credited`)
    images/<sha256>.<ext>
    README.md

The workflow adds it to the `poster-snapshots` branch as one new commit and never rewrites
that branch, so a curve can name the commit it measured (eval/poster_snapshot.txt).
"""

import argparse
import datetime
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import save_posters as sp  # noqa: E402  The same polite FBI reader as the app's photo copy.

posters = sp.posters


def snapshot(out: Path, pause=sp.PAUSE_SECONDS, fetch=sp.get, sleep=time.sleep, now=None):
    """Write the folder. Returns (kept posters, photos saved, photos planned). Raises SystemExit on a thin run."""
    items, total = posters.fetch_list(lambda url: fetch(url, sp.MAX_LIST_BYTES), pause=pause, sleep=sleep)
    if total == 0 or len(items) < total:
        raise SystemExit(f"the FBI list was read only in part: {len(items)} of {total}")
    kept, _ = posters.summarize_list(items, total)

    def photo(url):
        body = fetch(url, posters.PHOTO_MAX_BYTES)
        if posters.extension(body) == ".bin":
            raise OSError("not a picture (a challenge or error page)")
        return body

    credited = {image["url"] for poster in kept for image in poster["images"] if image["credited"] and image["url"]}
    for poster in kept:
        poster["images"] = [image for image in poster["images"] if not image["credited"] and image["url"] not in credited]
    planned = posters.download_photos(kept, out / "images", photo, pause=pause, sleep=sleep)
    saved = sum(1 for image in planned if image.get("path"))
    if planned and saved < sp.MIN_SAVED_SHARE * len(planned):
        raise SystemExit(f"fbi.gov gave {saved} of {len(planned)} photos; not saving a thin snapshot")
    fetched_at = (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    posters.write_snapshot(out, items, total, fetched_at, planned + [{"url": url, "outcome": "credited"} for url in credited])
    (out / "README.md").write_text(README.format(fetched_at=fetched_at, kept=len(kept), saved=saved))
    return len(kept), saved, len(planned)


README = """# FBI poster snapshot, read {fetched_at}

The FBI's public missing and wanted list (`list.json`, every item as api.fbi.gov returned it) and
{saved} photos of the {kept} open, named posters OpenWorld keeps (`photos.json`, `images/`), as
fbi.gov served them. OpenWorld's evaluation measures every curve on one of these snapshots, so
curves made on different devices or days compare the same posters (docs/decisions.md §24).

Written by `.github/workflows/poster-snapshot.yml`. Each snapshot is one new commit, and this
branch is never rewritten, so a curve names the commit it measured. The FBI's own page for each
poster is the authority. A photo whose caption credits someone other than the FBI is left out.
To ask for a photo to be removed, email support@onexengineering.com or open an issue in this repository;
removing it from older commits means rewriting this branch, which the owner does on request.
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True, help="an empty folder")
    args = parser.parse_args()
    if args.out.exists() and any(args.out.iterdir()):
        raise SystemExit(f"{args.out} is not empty")
    args.out.mkdir(parents=True, exist_ok=True)
    kept, saved, planned = snapshot(args.out)
    print(f"FBI list: {kept} kept, {saved} of {planned} photos saved", file=sys.stderr)


if __name__ == "__main__":
    main()
