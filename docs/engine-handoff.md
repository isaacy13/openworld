# Engine handoff (2026-12-05)

The state of the inference-engine work for the next agent, as of commit after 009ac63 on `claude/zealous-newton-fogxdw`. The decision is [decisions §21](decisions.md). Read AGENTS.md, then docs/handoff.md, then docs/decisions.md first.

## Why this exists

- The core (`core/openworld-core`) runs two ONNX models through ONNX Runtime via the `ort` crate (`=2.0.0-rc.13`, Cargo.toml line 23):
  - YuNet `face_detection_yunet_2023mar.onnx`, the detector, on every decoded frame. `onnx_shape.rs` reshapes its input in memory to the frame's own shape, after the SHA-256 check, and the reshaped model is used only if it agrees with the pinned one at load.
  - SFace `face_recognition_sface_2021dec.onnx`, the embedder. It runs only on the gated frames a track keeps, and always on the CPU (§6).
- Where ONNX Runtime comes from today:
  - Desktop: PyPI 1.28.0 wheels, pinned in `core/openworld-core/onnxruntime.pins` and fetched by `scripts/fetch_ort.py`.
  - Android: Maven `com.microsoft.onnxruntime:onnxruntime-android` 1.28.0.
  - Apple: `apple/scripts/build-ort.sh` (called by `build-core.sh`). It takes the iOS and simulator slices from NuGet `Microsoft.ML.OnnxRuntime` 1.24.2, with the SHA-512 checked against nuget.org's packageHash, and builds macOS from source at commit `058787ceead760166e3c50a0a4cba8a833a6f53f`.
- What broke:
  - download.onnxruntime.ai served another host's certificate and a pod archive with the wrong SHA-256. The owner's copy hashed to `4e20d0f4…` and was not opened.
  - github.com/microsoft/onnxruntime returns 404, both from CI and in the owner's browser. The owner reports Microsoft took ONNX Runtime and related projects offline for malicious content.
  - So the macOS slice cannot be built, and the CI `apple` job fails at the clone, which prints GitHub's answer. Every other CI job passed on 85b8954.
- We have not seen Microsoft's announcement. Get it from the owner, then check each pin against the affected versions and dates:
  - PyPI 1.28.0 (2026-07-25)
  - DirectML 1.24.4 (2026-03-17)
  - Maven 1.28.0
  - NuGet 1.24.2 (2026-02-19)
- Nothing has shipped. ONNX Runtime has only run on CI runners and in eval. Do not upgrade ONNX Runtime in the meantime.

## The decision (owner, 2026-12-05): option 7, the hybrid

The owner weighed seven options. Large video is the deciding load: in `complete` mode YuNet reads every frame at full size. Measured CPU cost, on a 4-core x86 laptop (first-principles.md): 1080p takes 28 ms a frame (about real time for 30 fps), and 4K takes 62 ms a frame (about 1 h 50 min per hour of video). Phones have not been measured.

| Option | Why not alone |
|---|---|
| 1. Keep ONNX Runtime | Apple downloads and source are gone; its status is unexplained |
| 2. OpenCV DNN everywhere | CPU only on Apple and phones (no Metal; OpenCL is deprecated on Mac and absent on iOS) |
| 3. tract everywhere | CPU only, the slowest |
| 4. burn (wgpu) | GPU but not the neural chip; young; model becomes generated code |
| 5. ncnn / MNN | Strong for mobile video; kept as candidates for the Android fast path |
| 6. Each platform's engine for both models | Linux has none; four embedder implementations would each need to match the curve |
| **7. Hybrid** | **Chosen** |

How the hybrid works:

- **Shared engine:** built from source for all six targets; runs SFace on the CPU at full precision. It is the detector's fallback and the engine the curve is measured with on Linux. Candidates are OpenCV DNN and tract. The comparison was started but never run: the owner stopped the tract work, and its harness was never run. Pick with the measurement below, not by preference.
- **Fast detector per platform:**
  - Apple: Core ML (part of the OS, nothing to download, neural chip and GPU).
  - Android: LiteRT GPU or NPU, or ncnn/MNN, or ONNX Runtime from Maven until it is cleared.
  - Windows: DirectML.
  - Linux: the shared engine.
  - Each fast path passes the existing load-time agreement check against the shared engine, or the scan falls back to the shared engine.

## Next steps, in order

1. **Pick the shared engine.**
   - Compare OpenCV DNN (and tract, if the owner wants it measured) against ONNX Runtime's saved outputs.
   - Pass rule: lowest SFace cosine at least 0.99 (§6); the YuNet output difference is small enough that the boxes and scores agree after decoding.
   - Record CPU ms per face and per 640x640 frame, at 1 and 4 threads.
   - The inputs are not in the repo: regenerate them from LFW. SFace: 300 centre crops, pixels 69..181, BGR 0–255, NCHW, 112x112. YuNet: 30 frames resized to 640x640, outputs concatenated in output order.
2. **Re-measure the curve** with the shared engine (workflow `measure`), before switching. The gate rules in §16/§20 apply unchanged; do not loosen anything to fit a result.
3. **Apple first** (the blocked platform):
   - Convert YuNet to Core ML. coremltools no longer reads ONNX, so go through PyTorch: onnx2torch, or YuNet's own PyTorch training code (libfacedetection.train).
   - Pin the converted model's SHA-256, computed from our own conversion and recorded with the script that makes it.
   - Check it against the shared engine within tolerance, and time it at 1080p and 4K on a Mac. That needs the macOS runner or the owner's Mac mini; the `APPLE_RUNNER` repository variable is already wired into ci.yml/release.yml, and pull requests never use it.
   - Then drop `build-ort.sh` from the Apple build.
4. Android and Windows fast paths, then remove ONNX Runtime once nothing needs it. Update `docs/legal/third-party.txt`, the SBOM, docs/decisions.md §9, and release-gates.md as each piece changes.

## Rules that still hold

- Specs are locked; decisions.md wins.
- No invented SHA-256s or measurements; digests come from publishers or from files you hashed yourself.
- No weights, `third_party/onnxruntime`, or artifacts committed.
- Never disable TLS verification.
- Shells read codes, not English.
- Develop on `claude/zealous-newton-fogxdw`; no pull request unless asked.
- A push cancels CI already running on the same branch.
- Other open owner items are unchanged: legal review, signing secrets, phone heat and battery, subgroup data, audit, Spanish review, merge to main, release tag.
