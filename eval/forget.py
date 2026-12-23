#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Delete the face templates the evaluation cached, once they are KEEP_DAYS old.

real_faces.py calls this at every start; workflow forget-templates runs it every day on the
owner's machines, so a template goes even where nothing is measured again. The goal is within 30 days (decisions §27).
Only the standard library, so it runs before anything is installed.
"""

import argparse
import sys
import time
from pathlib import Path

DATA = Path.home() / ".cache" / "openworld-eval"
KEEP_DAYS = 21  # Under 30, so a machine that was off for a week is still in time.


def forget(data: Path, now=None):
    """Delete the old vectors files in `data`'s cache. Returns how many."""
    before = (time.time() if now is None else now) - KEEP_DAYS * 86400
    old = [path for path in (data / "cache").glob("vectors-*.jsonl") if path.stat().st_mtime < before]
    for path in old:
        path.unlink()
    return len(old)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", type=Path, default=DATA, help="as real_faces.py --data")
    print(f"deleted {forget(parser.parse_args().data)} vectors files over {KEEP_DAYS} days old", file=sys.stderr)
