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
- **Core ML on the owner's Macs** (2026-12-06, workflow `coreml` runs 47675624683 and 47688053213; an M2 Pro Mac mini and an M1 Pro MacBook Pro). The VM's slow YuNet was the harness: it predicted once per output, 12 times a frame. What MLComputePlan and the timings show:
  - fp32 never runs on the Neural Engine (Core ML plans it for the CPU). fp16 does: SFace takes 0.9 to 1.0 ms there and YuNet at 640x640 1.9 to 2.4 ms, against 6.6 and 7.8 ms on OpenCV DNN on the same Macs.
  - The Neural Engine takes fixed shapes only. YuNet with any size fails to prepare there above 640, and with a list of sizes it runs 28 of its 106 operations on the CPU. fp32 YuNet with a list of sizes runs on the GPU: 3.4 to 4.2 ms for a 1080p source (960x544), 8.4 to 12 ms for 4K (1920x1088), 12 to 15 ms for 12 MP (2016x1536). fp32 YuNet with a list of sizes on CPU_AND_NE crashes the process (a trap in Core ML); nothing uses it.
  - Same bytes on both Macs: the packages, and every raw output of fp16 on CPU_AND_NE. fp32 on the CPU differs only in SFace's last bits (largest difference 3.6e-6, lowest cosine 0.9999998), well inside the load-time check (§22).
  - Against OpenCV DNN: fp32 on the CPU is inside the load-time tolerance (YuNet's raw outputs within 1e-3, SFace lowest cosine 0.9999998). fp16 on the Neural Engine finds the same 40 faces (boxes at most 1 px apart, SFace lowest cosine 0.99999), but its raw outputs are up to 0.04 apart, so it is its own path with its own curve.
- **fp32 on the GPU** (workflow `coreml` run 47689187300, both Macs): the same bytes on both, and inside the load-time tolerance of OpenCV DNN (raw outputs within 1e-5, SFace lowest cosine 0.9999998, the same 40 faces 0 px apart). SFace 1.6 ms, YuNet at 640x640 2.5 ms.
- **Apple's two paths** (2026-12-06, chosen from the above; the owner asked for the best decision). Both models in fp32. Fast: CPU_AND_GPU, YuNet with a list of sizes. CPU: CPU_ONLY, YuNet with any size. One precision halves the models the app ships, and the fast path stays inside the reference's tolerance; the Neural Engine's 0.6 ms a face is not worth a second precision and a 0.04 drift. fp16 stays converted, as the option if phone battery use calls for the Neural Engine. A detection size not on the list is padded to the next listed size of the same orientation. Not measured yet: iPhones and iPads (A-series chips), which need a device on a runner; until then the load-time check decides, and a failed check is the CPU path.
- **DirectML on the owner's Windows runner** (2026-12-06, workflow `directml` run 47675261875; RTX 3060, driver 32.0.15.9649, Core i5-11400F). Against OpenCV DNN, DirectML 1.24.4 gives the same faces and boxes 0 px apart, SFace lowest cosine 0.9999998. `openworld bench` on DirectML: embedding 1.5 ms (CPU 10.0), detection 8.5 ms at 1080p (CPU 12.4), 17 ms at 4K (CPU 41). The model alone is about 7 times faster on DirectML, so detection in the core is mostly CPU work around the model (profiled below).

## Next steps, in order

1. **Apple first** (the blocked platform):
   - Done: the conversion, the timing on the owner's Macs, and the choice of the two paths (above).
   - Done: the four fp32 packages are pinned in the Fast manifest, from `digests.json` of `coreml` runs on both of the owner's Macs, which converted the same bytes.
   - Fixed (2026-12-07): coremltools stamps the conversion date in each model's metadata, so the first pins held only on 2026-12-06; `convert.py` drops it, and the pins are from run 47767168629, both Macs alike. Weights and program are unchanged, so Apple's curves stand.
   - Done (2026-12-07): the core calls Core ML through an Objective-C++ shim (`core/openworld-core/cpp/coreml.mm`, `src/coreml.rs`), the seam `dnn.rs` uses for OpenCV. The `coreml` feature now means this, not ONNX Runtime's Core ML provider; Apple targets of the CLI, desktop and evaluation pick it. The Fast manifest pins the fp32 packages (`[[coreml]]`); the bundle checks each and copies it as read before Core ML compiles it. The CPU path reads any size; the GPU path pads to the listed size that holds the picture. `build-ort.sh` is gone, and the Apple build links no ONNX Runtime.
   - Measure Apple's two curves on Core ML: workflow `apple-curves` (a push of its files with `[apple-curves]` in the message). Each Mac makes every vector the measurement reads on one path (`real_faces.py --unit fast|cpu --vectors-only DIR`, through `openworld-eval vectors --unit`); a Linux job counts them (`--vectors-from DIR`) and runs the scans on OpenCV DNN, and uploads `curve-coreml-fast.json` and `curve-coreml-cpu.json`. The cache names a photo by its path under `--data`, so the Mac's rows are found on Linux; `device.json` beside them records the key, unit, providers and chip. First run (47739580559, vectors on the Mac mini, an M2 Pro): both Apple paths read as the Linux curve does, cutoff 0.5584, 48 px holding, the poster-photo gate passed on snapshot `dd3c6f2`; the CPU path's numbers equal Linux's, the GPU path's small-face cutoffs move by up to 0.003.
   - Done (2026-12-07): each curve is read only on the chip family it was measured on (decisions §22); the Fast manifest names `linux-x86_64` and `macos-aarch64`, and `openworld-eval check` records the family in `device.json`.
   - Done (2026-12-07): both curves are in the Fast bundle (`curve-coreml-gpu.json`, `curve-coreml-cpu.json`, run 47744347554, with the check recorded), and `curve.json` is the first `measure` run on the snapshot (47744347527). Left: see the Mac keep the fast path with the check holding (workflow `coreml`), and iPhones and iPads on a runner.
   - Building (2026-12-07): the manifest names the provider of each curve (`curve_provider`, `[[path_curve]]`), the build pins every `curve*.json`, the listing shows the curve of the first path this build runs, and `Bundle::on_path` gives a scan its path's curve; a build with no path measured (Windows and Android on ONNX Runtime) reads Not measured yet. `onnx_exec::load_path` keeps the fast path only when its outputs on fixed inputs (`FaceModels::path_check`) match those recorded with its curve (`hardware.vectors_made_on.check`, from `openworld-eval check` on the Mac), else the CPU path. A poster update embeds on the path `load_path` gives, refuses when that path's curve does not allow real photos, and records the path's provider in the pack (`provider`). A scan runs a network pack's own path, reads that path's curve (`Engine::new`, the estimate), and refuses a pack with no path or another one with `embedder_mismatch`: the same weights on another engine or unit are another embedder. §22 allows re-embedding the posters instead; refusing is the fail-closed half, and a new poster update fixes it.
2. Android (pick LiteRT or ncnn/MNN by measurement) and Windows (DirectML), each with its own curve, then remove ONNX Runtime once nothing needs it.
   - Windows (2026-12-07): workflow `windows-curves` (a push of its files with `[windows-curves]` in the message) makes each path's vectors on the owner's Windows runner, DirectML (`DmlExecutionProvider`) and ONNX Runtime's CPU (`CPUExecutionProvider`), and the shared workflow `count-curve` counts them on Linux, as for Apple. The curves cover `windows-x86_64` and, for DirectML, the card's maker as ONNX Runtime reports it. `bench` on the runner at the automatic detection size: 1080p 3.7 ms on DirectML and on the CPU, 4K 7.5 ms and 13.8 ms.
   - Done (2026-12-07): both curves are in the Fast bundle (run 47774185252; decisions §22). DirectML's cutoff is 0.5599, the CPU's equals Linux's. Workflow `directml` runs the load-time check on the runner (`the_fast_paths_check_holds_here`, as `coreml` does on the Macs).
   - Profile (workflow `directml` run 47765964983, `where_detection_time_goes`): on DirectML the model is fast (640x384 1.2 ms, 960x544 2.1 ms); the CPU work around it, the tensor (0.7 to 1.8 ms) and the shrink to 640 (1.5 to 2.7 ms), is as large. A 1080p frame's 640x360 picture is read as a 640x640 square on DirectML (no free-shape session), 3.3 ms where its own shape would take about 1.9. Not worth the code before other platforms. ONNX Runtime offers DirectML on one NVIDIA device there; the family reads `windows-x86_64-nvidia`. Update `docs/legal/third-party.txt`, the SBOM, docs/decisions.md §9, and release-gates.md as each piece changes.
   - Done (2026-12-07, the owner's choice): Windows builds ship the DirectML build the curves were measured on (picked by target; CI, release, and the Store package fetch `windows-x86_64-directml`). `DirectML.dll` is under Microsoft's proprietary license, taken from the Microsoft.AI.DirectML 1.15.4 package (NuGet's SHA-512; its x64 DLL is the wheel's build, only the PE checksum and signature differ) into the notices, and `scripts/ort_sbom.py` lists the DLLs with their pins. Its §2 data-collection clause waits on counsel (legal-review §9). ONNX Runtime's own telemetry is off in every build.
3. Before a second path exists, build §22's shared pieces: the pack records its path, one curve file per path, and the load-time check. The evaluation split into vectors (on the device) and counting (on Linux) is built (`apple-curves`). The saved poster snapshot is built (§24). A push that changes `eval/real_faces.py` or `eval/posters.py` starts workflow `measure` only when the commit message has `[measure]`, and workflow `posters` (which replaces the public `posters` branch) only with `[posters]`.
4. Each platform gets two curves, its fast unit and its CPU (§22), with the load-time check that picks the path. Open: a real Android phone on a runner. The owner has no Android phone and plans none (2026-12-07), so Android stays Not measured yet on both paths: its build still runs ONNX Runtime with no curve, and its engine is not chosen.

## Rules that still hold

- Specs are locked; decisions.md wins.
- No invented SHA-256s or measurements; digests come from publishers or from files you hashed yourself.
- No weights, `third_party/onnxruntime`, or artifacts committed.
- Never disable TLS verification.
- Shells read codes, not English.
- Develop on `claude/zealous-newton-fogxdw`; no pull request unless asked.
- A push cancels CI already running on the same branch.
- Other open owner items are unchanged: legal review, signing secrets, phone heat and battery, subgroup data, audit, Spanish review, merge to main, release tag.
