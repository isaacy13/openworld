#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""A CycloneDX SBOM of the OpenCV DNN the Linux programs link (decisions §22).

cargo-cyclonedx lists Rust crates only, and OpenCV is C++ built by scripts/build_opencv.py.
This writes CycloneDX 1.5 JSON with one component: OpenCV, with the SHA-256 of the pinned
source archive, and inside it each library built into it, named by the license files
docs/legal/licenses/opencv holds (scripts/notices.py copies them from that source). MLAS
carries the ONNX Runtime commit build_opencv.py checks its README names. No network.

    python3 scripts/opencv_sbom.py --version v0.1.0 --out openworld-opencv.cdx.json
"""

import argparse
import json
import re
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_opencv  # noqa: E402

ROOT = build_opencv.ROOT
TEXTS = ROOT / "docs/legal/licenses/opencv"


def parts() -> list:
    """Each library built into OpenCV, one per license file, with the file THIRD-PARTY.txt prints."""
    out = []
    for text in sorted(TEXTS.iterdir()):
        name = re.split(r"[-_]", text.name, maxsplit=1)[0]
        if name == "opencv":
            continue
        entry = {"type": "library", "bom-ref": f"opencv/{name}", "name": name,
                 "licenses": [{"license": {"name": f"THIRD-PARTY.txt: {text.name}"}}]}
        if name == "mlas":
            entry["licenses"] = [{"license": {"id": "MIT"}}]
            entry["pedigree"] = {"ancestors": [{"type": "library", "name": "onnxruntime", "version": build_opencv.MLAS_COMMIT}]}
        out.append(entry)
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", required=True, help="the release version")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    if not TEXTS.is_dir():
        raise SystemExit(f"{TEXTS} is missing. Run scripts/notices.py. Refusing.")
    opencv = {
        "type": "library",
        "bom-ref": "opencv",
        "name": "opencv",
        "version": "5.1.0",
        "licenses": [{"license": {"id": "Apache-2.0"}}],
        "hashes": [{"alg": "SHA-256", "content": build_opencv.SOURCE_SHA256}],
        "externalReferences": [{"type": "distribution", "url": build_opencv.SOURCE_URL}],
        "properties": [{"name": "build", "value": " ".join(build_opencv.OPTIONS)}],
        "components": parts(),
    }
    bom = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        # The same source and options give the same serial number.
        "serialNumber": f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, f'openworld-opencv:{args.version}:{build_opencv.stamp()}')}",
        "version": 1,
        "metadata": {"component": {"type": "application", "bom-ref": "openworld-linux", "name": "openworld-linux", "version": args.version}},
        "components": [opencv],
    }
    Path(args.out).write_text(json.dumps(bom, indent=2) + "\n")
    print(f"{args.out}: OpenCV and {len(opencv['components'])} libraries in it")
    return 0


if __name__ == "__main__":
    sys.exit(main())
