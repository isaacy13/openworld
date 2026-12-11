#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""A CycloneDX SBOM of the ONNX Runtime files a release packs beside its program (decisions §9).

cargo-cyclonedx lists the `ort` crate, not the library it loads. This writes CycloneDX 1.5 JSON
with the pinned wheel those files come from and each DLL packed beside the Windows program,
with the SHA-256 core/openworld-core/onnxruntime.pins holds for it. DirectML.dll is under
Microsoft's DirectML license (THIRD-PARTY.txt, scripts/notices.py). No network.

    python3 scripts/ort_sbom.py --version v0.1.0 --out openworld-onnxruntime-windows.cdx.json
"""

import argparse
import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import fetch_ort  # noqa: E402

PLATFORM = "windows-x86_64-directml"


def bom(version: str, platform: str = PLATFORM) -> dict:
    pins = fetch_ort.read_pins()[platform]
    wheel_sha, wheel = pins["wheel"]
    project, ort_version = wheel.split("-")[:2]
    files = []
    for kind, sha, leaf, _ in pins["files"]:
        if not leaf.endswith(".dll"):
            continue
        license = ({"license": {"name": "Microsoft Software License Terms for DirectML (THIRD-PARTY.txt)"}}
                   if leaf == "DirectML.dll" else {"license": {"id": "MIT"}})
        files.append({"type": "file", "bom-ref": f"onnxruntime/{leaf}", "name": leaf, "licenses": [license],
                      "hashes": [{"alg": "SHA-256", "content": sha}], "properties": [{"name": "pin", "value": kind}]})
    runtime = {
        "type": "library",
        "bom-ref": "onnxruntime",
        "name": project,
        "version": ort_version,
        "licenses": [{"license": {"id": "MIT"}}],
        "hashes": [{"alg": "SHA-256", "content": wheel_sha}],
        "externalReferences": [{"type": "distribution", "url": f"https://pypi.org/project/{project.replace('_', '-')}/{ort_version}/"}],
        "components": files,
    }
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        # The same pins give the same serial number.
        "serialNumber": f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, f'openworld-onnxruntime:{version}:{platform}:{wheel_sha}')}",
        "version": 1,
        "metadata": {"component": {"type": "application", "bom-ref": "openworld-windows", "name": "openworld-windows", "version": version}},
        "components": [runtime],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", required=True, help="the release version")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    out = bom(args.version)
    Path(args.out).write_text(json.dumps(out, indent=2) + "\n")
    print(f"{args.out}: {out['components'][0]['name']} {out['components'][0]['version']} and {len(out['components'][0]['components'])} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
