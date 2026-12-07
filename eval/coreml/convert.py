#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Convert the Fast bundle's YuNet and SFace to Core ML (decisions §22: Apple's engine).

coremltools no longer reads ONNX, so each pinned ONNX file goes through PyTorch
(onnx2torch), is traced, and is converted to an ML program. Two of each:

  <stem>-fp32.mlpackage   full precision, for the CPU path and its curve
  <stem>-fp16.mlpackage   half precision, for the fast unit (Neural Engine or GPU) and its curve

YuNet is also converted with any input size (`-any-`, 32 to 2048 a side), because the
core reads a frame at its own shape padded to a multiple of 32, up to 2048 a side
(onnx_exec.rs OWN_SHAPE_SIDE), and with a list of sizes (`-enum-`), because the Neural
Engine takes a list of sizes and not a range. digests.json holds each package's SHA-256: the digest of its
files' paths and SHA-256s in sorted order, so a pin names exactly these bytes. The
manifest's item names, the spec's map order, and the conversion date (dropped) are made
steady so the same conversion gives the same bytes on any day; run it with PYTHONHASHSEED=0, as workflow coreml does.

    python eval/coreml/convert.py --models bundles/fast/weights --out /tmp/coreml
"""

import argparse
import hashlib
import json
import uuid
from pathlib import Path

# The ONNX files, pinned in bundles/fast/manifest.toml, and their fixed input shapes.
MODELS = {
    "face_detection_yunet_2023mar": (1, 3, 640, 640),
    "face_recognition_sface_2021dec": (1, 3, 112, 112),
}
# A detector input of any size the core reads (onnx_exec.rs OWN_SHAPE_SIDE).
ANY_SIDE = (32, 2048)
# Detector inputs (height, width) the core reads for common sources, from `openworld bench`:
# 1080p and 4K frames either way up, a 12 MP photo either way up, and the fixed 640. Also the
# half square the core reads at load to check that planes follow the input (onnx_exec.rs
# OwnShape), and 2048 a side, which holds any part the core reads (OWN_SHAPE_SIDE): the core
# pads a picture to the smallest listed size that holds it.
ENUM_SHAPES = [(640, 640), (320, 640), (544, 960), (960, 544), (1088, 1920), (1920, 1088), (1536, 2016), (2016, 1536), (2048, 2048)]


# The metadata key coremltools writes the day of the conversion under.
CONVERSION_DATE = "com.github.apple.coremltools.conversion_date"


def steady_manifest(package: Path):
    """coremltools names each item in Manifest.json with a random UUID; name it by its path
    instead, so the same conversion gives the same bytes."""
    path = package / "Manifest.json"
    manifest = json.loads(path.read_text())
    ids = {old: str(uuid.uuid5(uuid.NAMESPACE_URL, entry["path"])).upper() for old, entry in manifest["itemInfoEntries"].items()}
    manifest["itemInfoEntries"] = {ids[old]: entry for old, entry in manifest["itemInfoEntries"].items()}
    manifest["rootModelIdentifier"] = ids[manifest["rootModelIdentifier"]]
    path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")


def steady_spec(package: Path):
    """protobuf writes map fields in no fixed order; write the spec again with its maps sorted,
    and without the day coremltools stamps on it, which would change the bytes each day."""
    from coremltools.proto import Model_pb2

    path = package / "Data/com.apple.CoreML/model.mlmodel"
    spec = Model_pb2.Model()
    spec.ParseFromString(path.read_bytes())
    metadata = spec.description.metadata.userDefined
    if CONVERSION_DATE in metadata:
        del metadata[CONVERSION_DATE]
    path.write_bytes(spec.SerializeToString(deterministic=True))


def file_digests(package: Path) -> dict:
    return {p.relative_to(package).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(package.rglob("*")) if p.is_file()}


def package_digest(package: Path) -> str:
    lines = []
    for path in sorted(p for p in package.rglob("*") if p.is_file()):
        lines.append(f"{path.relative_to(package).as_posix()} {hashlib.sha256(path.read_bytes()).hexdigest()}")
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


def convert(onnx_path: Path, shape, out: Path, sizes="") -> dict:
    """`sizes`: "" for the fixed shape, "any" for ANY_SIDE, "enum" for ENUM_SHAPES."""
    import coremltools as ct
    import onnx
    import torch
    from onnx2torch import convert as to_torch

    model = onnx.load(str(onnx_path))
    names = [o.name for o in model.graph.output]
    module = to_torch(model).eval()
    with torch.no_grad():
        traced = torch.jit.trace(module, torch.zeros(shape))
    digests = {}
    if sizes == "any":
        side = ct.RangeDim(lower_bound=ANY_SIDE[0], upper_bound=ANY_SIDE[1], default=shape[2])
        shape = (1, 3, side, ct.RangeDim(lower_bound=ANY_SIDE[0], upper_bound=ANY_SIDE[1], default=shape[3]))
    elif sizes == "enum":
        shape = ct.EnumeratedShapes(shapes=[(1, 3, h, w) for h, w in ENUM_SHAPES], default=shape)
    for tag, precision in (("fp32", ct.precision.FLOAT32), ("fp16", ct.precision.FLOAT16)):
        mlmodel = ct.convert(
            traced,
            inputs=[ct.TensorType(name="input", shape=shape)],
            outputs=[ct.TensorType(name=name) for name in names],
            convert_to="mlprogram",
            compute_precision=precision,
            minimum_deployment_target=ct.target.iOS17,
        )
        package = out / f"{onnx_path.stem}-{sizes + '-' if sizes else ''}{tag}.mlpackage"
        mlmodel.save(str(package))
        steady_manifest(package)
        steady_spec(package)
        digests[package.name] = {"sha256": package_digest(package), "files": file_digests(package)}
    return digests


def spec_diff(a: Path, b: Path):
    """The lines that differ between the model specs of two conversions, package by package."""
    import difflib

    from google.protobuf import text_format

    from coremltools.proto import Model_pb2

    def lines(package):
        spec = Model_pb2.Model()
        spec.ParseFromString((package / "Data/com.apple.CoreML/model.mlmodel").read_bytes())
        return text_format.MessageToString(spec).splitlines()

    for package in sorted(a.glob("*.mlpackage")):
        print(f"== {package.name}")
        for line in difflib.unified_diff(lines(package), lines(b / package.name), lineterm="", n=1):
            print(line)


def check(folder: Path, digests: Path) -> int:
    """How many packages in `folder` are no longer the bytes `digests` (a digests.json) names."""
    wanted = json.loads(digests.read_text())
    changed = 0
    for package in sorted(folder.glob("*.mlpackage")):
        pin = wanted.get(package.name)
        if pin and package_digest(package) != pin["sha256"]:
            changed += 1
            files = file_digests(package)
            moved = sorted(set(files) ^ set(pin["files"]) | {f for f in files if pin["files"].get(f) not in (None, files[f])})
            print(f"{package.name} changed: {', '.join(moved)}")
    return changed


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--models", type=Path, help="folder with the pinned ONNX files")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--spec-diff", nargs=2, type=Path, metavar=("A", "B"), help="print how two conversions' specs differ")
    parser.add_argument("--check", nargs=2, type=Path, metavar=("FOLDER", "DIGESTS"), help="fail when a package is not the bytes digests.json names")
    args = parser.parse_args()
    if args.spec_diff:
        return spec_diff(*args.spec_diff)
    if args.check:
        raise SystemExit(1 if check(*args.check) else 0)
    if not (args.models and args.out):
        parser.error("--models and --out are needed")
    args.out.mkdir(parents=True, exist_ok=True)
    digests = {}
    for stem, shape in MODELS.items():
        digests.update(convert(args.models / f"{stem}.onnx", shape, args.out))
    yunet = "face_detection_yunet_2023mar"
    for sizes in ("any", "enum"):
        digests.update(convert(args.models / f"{yunet}.onnx", MODELS[yunet], args.out, sizes))
    (args.out / "digests.json").write_text(json.dumps(digests, indent=1, sort_keys=True) + "\n")
    print(json.dumps(digests, indent=1))


if __name__ == "__main__":
    main()
