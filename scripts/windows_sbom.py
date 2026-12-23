#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""A CycloneDX SBOM of the Windows desktop folder windows-bundle.sh assembles (legal-review §13).

Every .dll and .exe in the folder, with its SHA-256 and the component it belongs to: an MSYS2
package (name, version, and license, from share/licenses/packages.tsv and files.tsv, by path, which
windows-bundle.sh writes from pacman), FFmpeg (share/licenses/ffmpeg/SOURCE.txt), ONNX Runtime
and DirectML (onnxruntime.pins), or OpenWorld itself. A file that belongs to none is refused.
No network.

    python scripts/windows_sbom.py dist --version v0.1.0 --out openworld-windows.cdx.json
"""

import argparse
import hashlib
import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import fetch_ort  # noqa: E402
import ort_sbom  # noqa: E402

OPENWORLD = {"openworld-desktop.exe"}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tsv(path: Path) -> list:
    return [line.split("\t") for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def bom(folder: Path, version: str) -> dict:
    licenses = folder / "share/licenses"
    packages = {}
    for name, package_version, license in tsv(licenses / "packages.tsv"):
        packages[name] = {"type": "library", "bom-ref": f"msys2/{name}", "name": name, "version": package_version,
                          "licenses": [{"license": {"name": license}}],
                          "purl": f"pkg:alpm/msys2/{name}@{package_version}", "components": []}
    owner = {rel: f"msys2/{package}" for rel, package in tsv(licenses / "files.tsv")}
    source = (licenses / "ffmpeg/SOURCE.txt").read_text(encoding="utf-8").splitlines()
    ffmpeg = {"type": "application", "bom-ref": "ffmpeg", "name": "ffmpeg", "version": source[0].split()[1].rstrip(","),
              "licenses": [{"license": {"id": "LGPL-2.1-or-later"}}],
              "properties": [{"name": line.split(":", 1)[0], "value": line.split(":", 1)[1].strip()} for line in source[1:]],
              "components": []}
    runtime = ort_sbom.bom(version)["components"][0]
    pinned = {leaf for _, _, leaf, _ in fetch_ort.read_pins()[ort_sbom.PLATFORM]["files"] if leaf.endswith(".dll")}
    runtime["components"] = []
    app = {"type": "application", "bom-ref": "openworld-desktop", "name": "openworld-desktop", "version": version,
           "licenses": [{"license": {"id": "Apache-2.0"}}], "components": []}
    by_ref = {"ffmpeg": ffmpeg, "onnxruntime": runtime, "openworld-desktop": app, **{f"msys2/{n}": c for n, c in packages.items()}}
    for path in sorted(p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in (".dll", ".exe")):
        leaf, rel = path.name, path.relative_to(folder).as_posix()
        if leaf in OPENWORLD:
            ref = "openworld-desktop"
        elif leaf in ("ffmpeg.exe", "ffprobe.exe"):
            ref = "ffmpeg"
        elif leaf in pinned or leaf == "onnxruntime.dll":
            ref = "onnxruntime"
        elif rel in owner:
            ref = owner[rel]
        else:
            raise SystemExit(f"{rel} belongs to no known component. Refusing.")
        by_ref[ref]["components"].append({"type": "file", "bom-ref": f"file/{rel}", "name": rel,
                                          "hashes": [{"alg": "SHA-256", "content": sha256(path)}]})
    components = [app, ffmpeg, runtime] + [packages[n] for n in sorted(packages) if packages[n]["components"]]
    digest = hashlib.sha256(json.dumps(components, sort_keys=True).encode()).hexdigest()
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        # The same folder gives the same serial number.
        "serialNumber": f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, f'openworld-windows:{version}:{digest}')}",
        "version": 1,
        "metadata": {"component": {"type": "application", "bom-ref": "openworld-windows", "name": "openworld-windows", "version": version}},
        "components": components,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", help="the folder windows-bundle.sh assembled")
    parser.add_argument("--version", required=True, help="the release version")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    out = bom(Path(args.folder), args.version)
    Path(args.out).write_text(json.dumps(out, indent=2) + "\n")
    files = sum(len(c["components"]) for c in out["components"])
    print(f"{args.out}: {files} files in {len(out['components'])} components")
    return 0


if __name__ == "__main__":
    sys.exit(main())
