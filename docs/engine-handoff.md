# Engine handoff (2026-12-05)

The state of the inference-engine work for the next agent, as of commit after 009ac63 on `claude/zealous-newton-fogxdw`. The decision is [decisions §22](decisions.md), which replaced §21's hybrid on the same day. Read AGENTS.md, then docs/handoff.md, then docs/decisions.md first.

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

## The options (owner, 2026-12-05: option 7, then option 6)

The owner weighed seven options. Large video is the deciding load: in `complete` mode YuNet reads every frame at full size. Measured CPU cost, on a 4-core x86 laptop (first-principles.md): 1080p takes 28 ms a frame (about real time for 30 fps), and 4K takes 62 ms a frame (about 1 h 50 min per hour of video). Phones have not been measured.

| Option | Why not alone |
|---|---|
| 1. Keep ONNX Runtime | Apple downloads and source are gone; its status is unexplained |
| 2. OpenCV DNN everywhere | CPU only on Apple and phones (no Metal; OpenCL is deprecated on Mac and absent on iOS) |
| 3. tract everywhere | CPU only, the slowest |
| 4. burn (wgpu) | GPU but not the neural chip; young; model becomes generated code |
| 5. ncnn / MNN | Strong for mobile video; kept as candidates for the Android fast path |
| **6. Each platform's engine for both models** | **Chosen (§22).** Linux uses OpenCV DNN; each platform engine gets its own curve |
| 7. Hybrid | Chosen first (§21), then replaced by 6 |

Option 6 (§22):

- Each platform runs both models on its own engine, on the fastest unit it uses: Apple Core ML, Android LiteRT (GPU or NPU) or ncnn/MNN, Windows DirectML, Linux OpenCV DNN.
- Each engine and unit gets its own curve from a full evaluation run, under the same rules. Until it has one, Fast reads Not measured yet there and real posters stay off there.

## Done

- **Linux engine chosen: OpenCV DNN.** Workflow `engines` (`eval/engines/`, run 47557351042) measured OpenCV DNN and tract against ONNX Runtime 1.28.0. Both agree (SFace lowest cosine 0.9999998 on 300 LFW faces; YuNet the same 41 faces on 30 frames, boxes 0 px apart). OpenCV is faster; the times are in §22.
- **Linux switched to OpenCV DNN** (2026-12-06). The curve re-measured on it (workflow `measure`, run 47570913392) reads as the ONNX Runtime run did and is now `bundles/fast/curve.json`. Linux builds always use OpenCV DNN (picked by target) and contain no ONNX Runtime. The notices and an OpenCV SBOM (`scripts/opencv_sbom.py`) list OpenCV, its built-in libraries, and its MLAS copy.

- **Core ML conversion works and repeats** (2026-12-06, workflow `coreml`, run 47607681604, GitHub's virtual M1). `eval/coreml/convert.py` converts each pinned ONNX file through PyTorch, fp32 for the CPU path and fp16 for the fast unit; with the manifest names and the spec's map order made steady and `PYTHONHASHSEED=0`, two conversions give the same bytes. Against OpenCV DNN on the `engines` inputs: fp32 on the CPU agrees (SFace lowest cosine 0.9999998; YuNet the same 40 faces, boxes 0 px apart). fp16 on every unit finds the same faces with SFace lowest cosine 0.99989 but YuNet boxes up to 7 px apart, so it is its own path with its own curve (§22). Not pinned yet: YuNet is converted at a fixed 640x640 and changes when it gets flexible shapes. On the VM, YuNet took 137 ms a frame on Core ML's CPU and 91 ms on every unit, against 10.5 ms on OpenCV; the VM has no Neural Engine, so this needs the owner's Mac before anything is concluded.

## Next steps, in order

1. **Apple first** (the blocked platform):
   - Done: the conversion (above). Next: time it on the owner's Mac (`APPLE_RUNNER`; the `coreml` workflow uses it when set), find why YuNet is slow on the VM, and give YuNet flexible shapes (the core reads a frame's own shape).
   - Pin each converted model's SHA-256, from `digests.json` of a `coreml` run, once the shapes are final.
   - Decide how the core calls Core ML: the core is Rust, Core ML is an Apple framework.
   - Measure Apple's own curve on Core ML, and time YuNet at 1080p and 4K on a Mac. That needs the macOS runner or the owner's Mac mini; the `APPLE_RUNNER` repository variable is already wired into ci.yml/release.yml, and pull requests never use it.
   - Then drop `build-ort.sh` from the Apple build.
2. Android (pick LiteRT or ncnn/MNN by measurement) and Windows (DirectML), each with its own curve, then remove ONNX Runtime once nothing needs it. Update `docs/legal/third-party.txt`, the SBOM, docs/decisions.md §9, and release-gates.md as each piece changes.
3. Before a second path exists, build §22's shared pieces: the pack records its path, one curve file per path, the load-time check, and the evaluation split into vectors (on the device) and counting (on Linux). The saved poster snapshot is built (§24). A push that changes `eval/real_faces.py` or `eval/posters.py` starts workflow `measure` only when the commit message has `[measure]`, and workflow `posters` (which replaces the public `posters` branch) only with `[posters]`.
4. Each platform gets two curves, its fast unit and its CPU (§22), with the load-time check that picks the path. Open: a real Android phone on a runner.

## Rules that still hold

- Specs are locked; decisions.md wins.
- No invented SHA-256s or measurements; digests come from publishers or from files you hashed yourself.
- No weights, `third_party/onnxruntime`, or artifacts committed.
- Never disable TLS verification.
- Shells read codes, not English.
- Develop on `claude/zealous-newton-fogxdw`; no pull request unless asked.
- A push cancels CI already running on the same branch.
- Other open owner items are unchanged: legal review, signing secrets, phone heat and battery, subgroup data, audit, Spanish review, merge to main, release tag.
