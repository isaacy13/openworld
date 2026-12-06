#!/usr/bin/env python3
"""Compare candidate shared engines with ONNX Runtime on SFace and YuNet (decisions §21).

  inputs   the pinned LFW -> sface.f32 (300x3x112x112) and yunet.f32 (30x3x640x640), BGR 0-255 NCHW.
  run      one engine (ort | dml | opencv | coreml-cpu | coreml-ne | coreml-gpu) -> outputs + timing.json, at --threads.
           dml (Windows) is ONNX Runtime's DirectML provider on the GPU, from the pinned wheel.
           coreml-* (macOS) read eval/coreml/convert.py's packages from --models: coreml-cpu the
           fp32 ones on the CPU only, coreml-ne the fp16 ones on the CPU and Neural Engine, coreml-gpu the fp32 ones on the CPU and GPU.
  compare  reference outputs vs another engine's -> the pass rule and the numbers.
  core     two `openworld-eval vectors` outputs -> whether two builds of the core agree.

Output files: sface.out.f32 (N x 128) and yunet.<output name>.f32 (frames concatenated),
plus outputs.json (names and per-frame lengths). The tract runner writes the same files.
"""

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

import numpy as np

SFACE_N, YUNET_N, SIDE = 300, 30, 640
WARMUP = 5
YUNET_SCORE = 0.6  # onnx_exec.rs YUNET_SCORE
STRIDES = (8, 16, 32)


def build_inputs(lfw: Path, out: Path):
    import cv2

    out.mkdir(parents=True, exist_ok=True)
    people = sorted(p for p in lfw.iterdir() if p.is_dir())
    firsts = [sorted(p.glob("*.jpg"))[0] for p in people]
    faces = firsts[:SFACE_N]
    frames = firsts[SFACE_N : SFACE_N + YUNET_N]
    sface = np.stack([cv2.imread(str(f))[69:181, 69:181].transpose(2, 0, 1) for f in faces]).astype(np.float32)
    yunet = np.stack(
        [cv2.resize(cv2.imread(str(f)), (SIDE, SIDE), interpolation=cv2.INTER_LINEAR).transpose(2, 0, 1) for f in frames]
    ).astype(np.float32)
    sface.tofile(out / "sface.f32")
    yunet.tofile(out / "yunet.f32")
    (out / "inputs.json").write_text(
        json.dumps({"sface": [str(f.relative_to(lfw)) for f in faces], "yunet": [str(f.relative_to(lfw)) for f in frames]}, indent=1)
    )


def load_inputs(inputs: Path):
    sface = np.fromfile(inputs / "sface.f32", np.float32).reshape(SFACE_N, 3, 112, 112)
    yunet = np.fromfile(inputs / "yunet.f32", np.float32).reshape(YUNET_N, 3, SIDE, SIDE)
    return sface, yunet


def timed(fn, batch):
    for x in batch[:WARMUP]:
        fn(x)
    outs, ms = [], []
    for x in batch:
        start = time.perf_counter()
        outs.append(fn(x))
        ms.append((time.perf_counter() - start) * 1e3)
    return outs, {"median_ms": statistics.median(ms), "mean_ms": statistics.fmean(ms), "n": len(ms)}


def ort_runner(path: Path, threads: int, provider="CPUExecutionProvider"):
    import onnxruntime as ort

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = threads
    opts.inter_op_num_threads = 1
    opts.add_session_config_entry("session.intra_op.allow_spinning", "0")  # as runtime.rs
    if provider == "DmlExecutionProvider":
        # DirectML's own requirements (onnxruntime docs): no memory pattern, one operator at a time.
        opts.enable_mem_pattern = False
        opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    session = ort.InferenceSession(str(path), opts, providers=[provider])
    if session.get_providers()[0] != provider:
        raise SystemExit(f"{provider} did not register: {session.get_providers()}")
    names = [o.name for o in session.get_outputs()]
    feed = session.get_inputs()[0].name
    return names, lambda x: session.run(names, {feed: x[None]})


def opencv_runner(path: Path, threads: int):
    import cv2

    cv2.setNumThreads(threads)
    # OpenCV's own engine, never its ONNX Runtime wrapper (ENGINE_ORT).
    net = cv2.dnn.readNetFromONNX(str(path), cv2.dnn.ENGINE_OPENCV)
    names = list(net.getUnconnectedOutLayersNames())

    def run(x):
        net.setInput(np.ascontiguousarray(x[None]))
        return net.forward(names)

    return names, run


def coreml_runner(units: str, precision: str):
    """A Core ML package beside the ONNX file's name; `threads` is Core ML's to choose."""

    def make(path: Path, _threads: int):
        import coremltools as ct

        model = ct.models.MLModel(str(path.with_name(f"{path.stem}-{precision}.mlpackage")), compute_units=getattr(ct.ComputeUnit, units))
        names = [o.name for o in model.get_spec().description.output]
        def run(x):
            got = model.predict({"input": np.ascontiguousarray(x[None])})
            return [got[n] for n in names]

        return names, run

    return make


def run_engine(engine: str, models: Path, inputs: Path, out: Path, threads: int):
    out.mkdir(parents=True, exist_ok=True)
    make = {"ort": ort_runner, "dml": lambda path, threads: ort_runner(path, threads, "DmlExecutionProvider"), "opencv": opencv_runner,
            "coreml-cpu": coreml_runner("CPU_ONLY", "fp32"), "coreml-ne": coreml_runner("CPU_AND_NE", "fp16"),
            "coreml-gpu": coreml_runner("CPU_AND_GPU", "fp32")}[engine]
    sface_in, yunet_in = load_inputs(inputs)
    timing = {"engine": engine, "threads": threads}

    _, sface = make(models / "face_recognition_sface_2021dec.onnx", threads)
    outs, timing["sface_per_face"] = timed(sface, sface_in)
    np.stack([np.asarray(o[0], np.float32).reshape(-1) for o in outs]).tofile(out / "sface.out.f32")

    names, yunet = make(models / "face_detection_yunet_2023mar.onnx", threads)
    outs, timing["yunet_per_frame_640"] = timed(yunet, yunet_in)
    lengths = {}
    for i, name in enumerate(names):
        planes = [np.asarray(o[i], np.float32).reshape(-1) for o in outs]
        lengths[name] = len(planes[0])
        np.concatenate(planes).tofile(out / f"yunet.{name}.f32")
    (out / "outputs.json").write_text(json.dumps({"yunet": lengths}, indent=1))
    (out / "timing.json").write_text(json.dumps(timing, indent=1))
    print(json.dumps(timing))


# Decoding, as core/openworld-core/src/yunet.rs and scrfd.rs nms.


def iou(a, b):
    ix = max(0.0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = a[2] * a[3] + b[2] * b[3] - inter
    return inter / union if union > 0 else 0.0


def decode(planes, side=SIDE, threshold=YUNET_SCORE):
    faces = []
    for level, s in enumerate(STRIDES):
        cols = rows = side // s
        cls, obj = planes[f"cls_{s}"], planes[f"obj_{s}"]
        bbox, kps = planes[f"bbox_{s}"], planes[f"kps_{s}"]
        for index in range(rows * cols):
            score = float(np.sqrt(np.clip(cls[index], 0, 1) * np.clip(obj[index], 0, 1)))
            if not score >= threshold:
                continue
            r, c = divmod(index, cols)
            d = bbox[index * 4 : index * 4 + 4]
            cx, cy, w, h = (c + d[0]) * s, (r + d[1]) * s, np.exp(d[2]) * s, np.exp(d[3]) * s
            x1, y1 = np.clip(cx - w / 2, 0, side), np.clip(cy - h / 2, 0, side)
            x2, y2 = np.clip(cx + w / 2, 0, side), np.clip(cy + h / 2, 0, side)
            rw, rh = round(float(x2 - x1)), round(float(y2 - y1))
            if rw < 1 or rh < 1:
                continue
            k = kps[index * 10 : index * 10 + 10]
            points = [((k[p * 2] + c) * s, (k[p * 2 + 1] + r) * s) for p in range(5)]
            faces.append({"rect": (round(float(x1)), round(float(y1)), rw, rh), "score": score, "kps": points})
    faces.sort(key=lambda f: -f["score"])
    kept = []
    for f in faces:
        if all(iou(f["rect"], k["rect"]) <= 0.3 for k in kept):
            kept.append(f)
    return kept


def read_yunet(folder: Path):
    lengths = json.loads((folder / "outputs.json").read_text())["yunet"]
    return {name: np.fromfile(folder / f"yunet.{name}.f32", np.float32).reshape(-1, n) for name, n in lengths.items()}


def compare(ref: Path, other: Path):
    a = np.fromfile(ref / "sface.out.f32", np.float32).reshape(SFACE_N, -1)
    b = np.fromfile(other / "sface.out.f32", np.float32).reshape(SFACE_N, -1)
    cos = (a * b).sum(1) / (np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1))
    result = {"sface": {"dim": a.shape[1], "min_cosine": float(cos.min()), "mean_cosine": float(cos.mean()), "pass": bool(cos.min() >= 0.99)}}

    ya, yb = read_yunet(ref), read_yunet(other)
    raw = {}
    for name in ya:
        x, y = ya[name], yb[name]
        raw[name] = {
            "max_abs": float(np.abs(x - y).max()),
            "within_load_check": bool((np.abs(x - y) <= 1e-3 * (1 + np.abs(x))).all()),  # onnx_exec.rs OwnShape rule
        }
    result["yunet"] = {"raw": raw, "raw_within_load_check": all(r["within_load_check"] for r in raw.values())}
    if "cls_8" not in ya:  # not YuNet (the harness smoke test)
        print(json.dumps(result, indent=1))
        return result
    frames = []
    for i in range(YUNET_N):
        fa = decode({n: v[i] for n, v in ya.items()})
        fb = decode({n: v[i] for n, v in yb.items()})
        same_count = len(fa) == len(fb)
        rect_px = score = kps_px = 0.0
        for f in fa:
            match = max(fb, key=lambda g: iou(f["rect"], g["rect"]), default=None)
            if match is None or iou(f["rect"], match["rect"]) < 0.5:
                same_count = False
                continue
            rect_px = max(rect_px, max(abs(p - q) for p, q in zip(f["rect"], match["rect"])))
            score = max(score, abs(f["score"] - match["score"]))
            kps_px = max(kps_px, max(abs(p - q) for u, v in zip(f["kps"], match["kps"]) for p, q in zip(u, v)))
        frames.append({"faces_ref": len(fa), "faces_other": len(fb), "same_faces": same_count, "rect_px": rect_px, "score": score, "kps_px": kps_px})
    decoded = {
        "frames": YUNET_N,
        "frames_same_faces": sum(f["same_faces"] for f in frames),
        "faces_ref": sum(f["faces_ref"] for f in frames),
        "faces_other": sum(f["faces_other"] for f in frames),
        "max_rect_px": max(f["rect_px"] for f in frames),
        "max_score_diff": max(f["score"] for f in frames),
        "max_kps_px": float(max(f["kps_px"] for f in frames)),
    }
    decoded["pass"] = decoded["frames_same_faces"] == YUNET_N and decoded["max_rect_px"] <= 1
    result["yunet"]["decoded"] = decoded
    print(json.dumps(result, indent=1))
    return result


def compare_core(ref: Path, other: Path):
    """Two `openworld-eval vectors` outputs on the same list: the whole scan path (detection
    size, gates, alignment, embedder) of two builds of the core, face by face."""
    rows = [[json.loads(line) for line in path.read_text().splitlines() if line.strip()] for path in (ref, other)]
    result = {"photos": len(rows[0]), "providers": [sorted({r.get("provider", "") for r in side}) for side in rows]}
    same_faces = same_gates = compared = 0
    rect_px, cosines = 0, []
    for a, b in zip(*rows, strict=True):
        assert a["path"] == b["path"]
        fa, fb = a.get("faces", []), b.get("faces", [])
        if len(fa) != len(fb):
            continue
        same_faces += 1
        same_gates += all(x["reject"] == y["reject"] for x, y in zip(fa, fb))
        for x, y in zip(fa, fb):
            rect_px = max(rect_px, max(abs(p - q) for p, q in zip(x["rect"], y["rect"])))
            if x["embedding"] and y["embedding"]:
                u, v = np.asarray(x["embedding"]), np.asarray(y["embedding"])
                cosines.append(float(u @ v / (np.linalg.norm(u) * np.linalg.norm(v))))
                compared += 1
    result.update(
        photos_same_faces=same_faces,
        photos_same_gates=same_gates,
        max_rect_px=rect_px,
        faces_compared=compared,
        min_cosine=min(cosines) if cosines else None,
    )
    result["pass"] = bool(same_faces == same_gates == len(rows[0]) and rect_px <= 1 and cosines and min(cosines) >= 0.99)
    print(json.dumps(result, indent=1))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("inputs")
    p.add_argument("--data", type=Path, default=Path.home() / ".cache" / "openworld-eval", help="as real_faces.py --data")
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("run")
    p.add_argument("--engine", choices=("ort", "dml", "opencv", "coreml-cpu", "coreml-ne", "coreml-gpu"), required=True)
    p.add_argument("--models", type=Path, required=True)
    p.add_argument("--inputs", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--threads", type=int, required=True)
    p = sub.add_parser("compare")
    p.add_argument("--ref", type=Path, required=True)
    p.add_argument("--other", type=Path, required=True)
    p = sub.add_parser("core")
    p.add_argument("--ref", type=Path, required=True)
    p.add_argument("--other", type=Path, required=True)
    args = parser.parse_args()
    if args.cmd == "inputs":
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        import real_faces  # the pinned LFW download

        real_faces.fetch(args.data, ["lfw.tgz"])
        build_inputs(args.data / "lfw", args.out)
    elif args.cmd == "run":
        run_engine(args.engine, args.models, args.inputs, args.out, args.threads)
    elif args.cmd == "core":
        compare_core(args.ref, args.other)
    else:
        compare(args.ref, args.other)


if __name__ == "__main__":
    main()
