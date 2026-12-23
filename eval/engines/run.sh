#!/usr/bin/env bash
# The shared-engine comparison (decisions §21): ONNX Runtime as the reference, run with no
# network, against OpenCV DNN and tract, at 1 and 4 threads.
# Usage: eval/engines/run.sh <models dir> <inputs dir> <results dir>
# PYTHON defaults to python3; build the tract runner first (see eval/README.md).
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
py="${PYTHON:-python3}"
models=$1 inputs=$2 out=$3
for t in 1 4; do
  unshare -rn "$py" -I "$here/engines.py" run --engine ort --models "$models" --inputs "$inputs" --out "$out/ort-$t" --threads "$t"
  "$py" -I "$here/engines.py" run --engine opencv --models "$models" --inputs "$inputs" --out "$out/opencv-$t" --threads "$t"
  "$here/tract/target/release/tract-bench" "$models" "$inputs" "$out/tract-$t" "$t"
done
for e in opencv tract; do
  "$py" -I "$here/engines.py" compare --ref "$out/ort-1" --other "$out/$e-1" > "$out/compare-$e.json"
done
