#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Where and how fast the converted Core ML packages run on this Mac.

For each package from convert.py and each compute unit setting: how many of its
operations Core ML plans for the CPU, GPU, and Neural Engine (MLComputePlan), and
the median time of one prediction. The any-size YuNet is timed at 640x640 and at the
padded shapes of a 1080p and a 4K frame; the listed-size YuNet at each of its sizes. Pictures are noise: this times, it does
not compare outputs (workflow coreml's engines comparison does that).

    python eval/coreml/plan.py --packages /tmp/coreml
"""

import argparse
import json
import statistics
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np

from convert import ENUM_SHAPES

RUNS, WARMUP = 20, 3
SHAPES = {
    "face_recognition_sface_2021dec": [(112, 112)],
    "face_detection_yunet_2023mar": [(640, 640)],
    # 1080p and 4K frames, padded to a multiple of 32 as the core pads them.
    "face_detection_yunet_2023mar-any": [(640, 640), (1088, 1920), (2048, 2048)],
    "face_detection_yunet_2023mar-enum": ENUM_SHAPES,
}
UNITS = ("CPU_ONLY", "CPU_AND_GPU", "CPU_AND_NE", "ALL")


def plan(model, units) -> dict:
    """Operations by the device Core ML prefers for each, or why the plan could not be read.

    `model` must stay alive: its compiled folder is deleted with it."""
    from coremltools.models.compute_plan import MLComputePlan

    try:
        compiled = model.get_compiled_model_path()
        computed = MLComputePlan.load_from_path(path=compiled, compute_units=units)
        devices = Counter()
        for function in computed.model_structure.program.functions.values():
            for op in function.block.operations:
                usage = computed.get_compute_device_usage_for_mlprogram_operation(op)
                if usage is not None:
                    devices[type(usage.preferred_compute_device).__name__] += 1
        return dict(devices)
    except Exception as error:  # a plan is a diagnosis; its absence is reported, not fatal
        return {"error": f"{type(error).__name__}: {error}"[:200]}


def timed(model, shape) -> float:
    x = {"input": np.random.default_rng(0).uniform(0, 255, (1, 3, *shape)).astype(np.float32)}
    for _ in range(WARMUP):
        model.predict(x)
    ms = []
    for _ in range(RUNS):
        start = time.perf_counter()
        model.predict(x)
        ms.append((time.perf_counter() - start) * 1e3)
    return round(statistics.median(ms), 2)


def one(package: Path, name: str) -> dict:
    import coremltools as ct

    stem = package.name.removesuffix(".mlpackage").rsplit("-", 1)[0]
    units = getattr(ct.ComputeUnit, name)
    model = ct.models.MLModel(str(package), compute_units=units)
    row = {"package": package.name, "units": name, "plan": plan(model, units)}
    for h, w in SHAPES[stem]:
        try:
            row[f"median_ms_{w}x{h}"] = timed(model, (h, w))
        except Exception as error:
            row[f"median_ms_{w}x{h}"] = f"{type(error).__name__}: {error}"[:200]
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--packages", type=Path, required=True)
    parser.add_argument("--one", nargs=2, metavar=("PACKAGE", "UNITS"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.one:
        print(json.dumps(one(args.packages / args.one[0], args.one[1])))
        return
    report = []
    for package in sorted(args.packages.glob("*.mlpackage")):
        for name in UNITS:
            # Each setting in its own process: Core ML can crash the process preparing one.
            done = subprocess.run([sys.executable, __file__, "--packages", str(args.packages), "--one", package.name, name], capture_output=True, text=True)
            lines = done.stdout.strip().splitlines()
            row = json.loads(lines[-1]) if done.returncode == 0 and lines else {"package": package.name, "units": name, "crashed": done.returncode}
            print(json.dumps(row), flush=True)
            report.append(row)
    (args.packages / "profile.json").write_text(json.dumps(report, indent=1) + "\n")


if __name__ == "__main__":
    main()
