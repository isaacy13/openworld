# Decisions, 2026-10-19

These corrections were approved by the project owner after the production-readiness review. Where they disagree with an older spec in `docs/`, **this file wins**. Everything not listed here stays as written.

## 1. Base rates set the cutoff

A scan compares every face in a file with every enabled poster. At a false-match rate *f*, *N* posters, and *M* compared faces, chance alone gives about *f·N·M* false candidates. At the old cutoff (*f* ≈ 1e-5 on LFW), a 2,000-face video against 500 posters would give about 9 false cards.

- Fast's cutoff is the lowest LFW all-pairs score with a false-match rate at or under **one in a million**, rounded up: **0.63** (now **0.60**, see §13). Misses go up; that is accepted.
- A video face is a candidate only after it passes the quality gates on **3 frames or across 1 second**, and its template (the mean of its best gated frames) passes the cutoff. A still decides on its one face.
- Every result states the chance line: how many false candidates chance alone gives this scan, from the bundle's measured rate.
- Real FBI posters stay off. Turning them on needs a curve on poster-like photos and a per-scan false-candidate rate the owner accepts (§10).

## 2. Fast ships real, redistributable weights

InsightFace's SCRFD and ArcFace weights are non-commercial research only, so the old Fast (SCRFD-0.5GF + MobileFace) could never ship, and its "curve" measured synthetic markers.

- **Fast is now YuNet 2023mar (MIT) + SFace 2021dec (Apache-2.0)**, pinned by SHA-256 and measured on LFW, CALFW, CPLFW, and WIDER FACE by `eval/real_faces.py`. The separate Open bundle is folded into Fast.
- Fast reads **Not measured yet** until `bundles/fast/curve.json` is produced by that evaluation for this pipeline.
- Accurate stays a selectable, unmeasured slot until redistributable weights exist.
- The demo markers are a build feature (`fixture`), not a bundle curve. `openworld selftest` checks the pipeline's rules on them.

## 3. Detection size is automatic

The detection size is no longer a prompt. The long side is chosen so a face **112 px across in the original** reaches the detector at the smallest size it reliably finds (YuNet: 28 px), never below 640 px and never above the original. Every face the detector finds is listed; it is compared only when its original-frame box is at least 112 px and it passes the quality gates. The 64 px inventory rule is retired. A 12-megapixel group photo no longer loses its 190 px faces.

## 4. One embedding pass per face

The detector still reads every frame `complete` covers. Each track keeps its five best gated frames (sharp, frontal, confident, at least 0.2 s apart); when the face leaves, those frames are embedded once and averaged into one template. Results hold one row per face, not per frame.

## 5. Plates and vehicles are out of v0

Removed from the code, the manifests, the poster schema, and the screens. Reasons: no redistributable plate OCR model existed (the old path read only demo markers), FBI posters rarely publish a plate, and reading every bystander's plate is a privacy cost for almost no benefit.

**If plates come back:** a bundle-level OCR model with a license that allows shipping and its own measured read accuracy; OCR runs only when an enabled poster publishes a plate; plate text is never stored for a plate that did not match; a vehicle is never a person-candidate.

## 6. Scores can differ by hardware

The cutoff is measured on the CPU provider. `openworld bench` times each provider that registers and reports the lowest cosine between its embeddings and the CPU's on the same crops. A provider whose embeddings drift (lowest cosine under 0.99) is not described by the curve, so the embedder always runs on the CPU; only the detector is accelerated. Benchmarks run on Linux and Windows in CI now; Apple devices are measured when the owner's Mac is available.

## 7. Words and screens

- Every sentence comes from the core with a stable code (`docs/api.md`). Shells translate by code and never compare English text.
- No raw score and no near-miss list reach a shipped screen or result file. A candidate shows a band ("Clearly past the locked cutoff").
- "No candidate" is neutral grey, never green. Incomplete is orange. Candidates are amber, not red (`docs/ux.md`).
- The README is a user and developer document. Behavior is specified by `docs/` and checked by tests, not listed in the README.

## 8. Fail closed, enforced in code

- A scan writes only to a new or empty folder, or one it marked as its own. `delete` and `sweep` touch only marked folders.
- "Complete" needs a clean decode **and** a frame count that agrees: a phone that pushes fewer frames than it promised, a header that under-counts, a decode error, a stop for heat, battery, background, or Cancel are all Incomplete, with the reason.
- Poster vectors must be unit vectors of the embedder's length. Poster photos are pinned by SHA-256 inside the snapshot.
- Packs older than **7 days**, dated in the future, or expired refuse. Posters older than a day carry a warning. Results expire after 7 days or with their pack.
- `official = true` holds only for manifests whose bytes this build pinned. Weights load from the bytes that were hashed.
- Untrusted files are read in bounded memory: one frame at a time, headers by seeking, pictures over 120 megapixels refused.

## 9. Build and platforms

- Linux links OpenCV 5.1.0 DNN statically (§22), built by `scripts/build_opencv.py` from the source archive PyPI publishes for opencv-python-headless 5.1.0.95, kept only when its SHA-256 is PyPI's published digest. Nothing is downloaded while configuring. The build carries MLAS from ONNX Runtime (MIT); the script checks the ONNX Runtime commit its README names. There is no library file to hash at run time; the weights are still read from the bytes whose SHA-256 the bundle checked. The rest of this section is ONNX Runtime, which Windows and Android still use.
- ONNX Runtime is loaded at run time from a library pinned by SHA-256, not downloaded while building. The pins live in one file, `core/openworld-core/onnxruntime.pins`: the PyPI wheel's published digest, and the digest of the library inside it, computed from that checked wheel. `scripts/fetch_ort.py` downloads and extracts with them; `build.rs` builds the one library digest for the target into the core.
- The core hashes the library file before it loads it and refuses any other bytes, with the `runtime` refusal. This holds for every place it looks: `OPENWORLD_ORT_LIB` (when set, the only place), beside the program, `../Frameworks`, `../lib`, and the development copy. On a computer it never falls back to the system loader, because those bytes cannot be checked; a platform without a pin loads nothing. Release packaging never re-signs or replaces the library, because that would change its bytes.
- Android loads the library by name from the app's signed APK (stored uncompressed, mapped in place, so there is no file to hash). Gradle verifies the ONNX Runtime AAR against `android/gradle/verification-metadata.xml` when it builds, and the APK signature covers it after that. iOS and the Mac app have no ONNX Runtime: their engine is Core ML (§22).
- Windows builds (the CLI, the desktop app, the evaluation) always load the pinned DirectML build of ONNX Runtime, 1.24.4 (`windows-x86_64-directml`, picked by target; 2026-12-07), the build both Windows curves were measured on (§22). It ships `DirectML.dll` 1.15.4 beside `onnxruntime.dll`, under Microsoft's proprietary DirectML license, reproduced in the notices; shipping it waits on counsel ([legal-review §9](legal-review.md#9-open-source-licensing-and-model-provenance)). The plain `windows-x86_64` pin (1.28.0) stays for a CPU-only build. Telemetry is off in every build. The NuGet pin (1.24.2) was for the removed Apple ONNX Runtime build and nothing uses it.
- Build inputs are pinned too: GitHub Actions by commit SHA (`scripts/pin_actions.py --check` in CI), the Gradle distribution by Gradle's published SHA-256, and every Gradle artifact by `android/gradle/verification-metadata.xml`, which CI regenerates from what the build resolves and compares with the committed file. Two plugin markers (Kotlin Android, Kotlin Compose) also trust the Gradle plugin portal's copy, by its full hash, because the portal serves different bytes from Maven Central's and runners fall back to it when Maven Central does not answer; `scripts/gradle_verify.py` accepts either listed hash and nothing else. A committed pin the build does not report is only a note: with a warm cache Gradle does not re-hash some BOM metadata, and a pin for a file nobody reads lets nothing in.
- A `v*` tag runs `.github/workflows/release.yml`: it builds the files, lists them in `SHA256SUMS`, writes CycloneDX SBOMs (the Rust workspaces, the Gradle build, and the OpenCV build), attests each file's build provenance, and attaches them to a **draft** release. Signing uses the owner's keys from the `release` environment's secrets, which only a `v*` tag can read, and is skipped, with a log line, when they are absent. No key is committed.
- **Android releases ship an APK and an app bundle** (2026-12-23), both signed with the owner's one Android key. Google Play takes only the bundle: there the key is the upload key, Google makes and holds the key that signs what Play installs, and a lost upload key can be reset. The APK on GitHub keeps the owner's key, so a phone cannot update from one to the other, and losing the key means GitHub users must uninstall before they can update. The owner keeps a backup file and its password outside GitHub. New Play apps must target Android 16 (API level 36), and every upload to Play needs a higher `versionCode` than the last. Google's developer verification ties a package name to its signing keys, so Play Console has to list both keys for `app.openworld`, or phones that enforce it may refuse the GitHub APK.
- The desktop app is Rust + GTK 4 + libadwaita on Linux and Windows, linking the core in-process. On Windows it looks like a GNOME app; a WinUI shell is a later option.
- Phones push decoded frames to the core (`ow_job_*`); nothing writes frames to disk.

## 10. The poster-photo gate

`eval/real_faces.py` measures the Fast bundle on the real FBI posters too (`poster_domain` in the curve). It reads the public list, keeps the posters the core keeps, and compares their photos with each other and with every LFW face, at the manifest threshold, by the sex and race each poster states. No photo and nothing about one person is committed; only counts and rates are.

`real_posters_allowed` comes from that section alone, and only on a full run:

- The upper 95% bound of the false match rate is at or under **2e-6** for poster x LFW (a poster against the public, the comparison a scan makes), and for poster x poster when it has enough comparisons.
- For every sex or race group with enough comparisons, the upper bound is at or under **1e-5**.
- "Enough" is the count at which zero false matches could pass (about 3.84 / rate: 1.92 million comparisons, or 384,000 for a group). Smaller sets and groups are listed as not enough data; only poster x LFW must have enough.

The owner accepted these two rates on 2026-10-19 (`GATE_FMR`, `GATE_GROUP_FMR`). Changing either is the owner's call. The cutoff rule (§1) stays a separate failure. The picker line says either that real FBI photos stay off or that real posters are on because the poster-photo check passed. Passing it is not legal review or source clearance.

## 11. Faces are compared as far down as the curve holds (2026-12-04)

The owner asked for the limits in these specs to be checked against measurement. [first-principles.md](first-principles.md) has the numbers. This section corrects §3 and the 112 px rule in the older specs.

- The 112 px compare rule was the embedder's input size, not a measured limit. Shrinking a face lowers every score; it does not raise the false match rate. A bundle's manifest may ask for a smaller compare size (`compare_face_px`). The library uses it only down to the size at which that bundle's published curve shows the locked cutoff still holds (`small_faces.compare_face_px`), and uses 112 px when the curve does not say. Fast asks for **48 px**. The cutoff, the three-frames-or-one-second rule, and the other gates are the same for every face.
- A full evaluation run fails when the manifest asks for a smaller size than holds. Nobody sets the size by hand below what was measured.
- **Poster photos keep the 112 px rule.** So do the demo markers.
- The detection size follows from the compare size: the file's size divided by a whole number, chosen so the smallest compared face reaches the detector at its minimum (YuNet: 24 px, was 28), never under 640 px. For Fast that is half the file's size. The results still name the size.
- The pinned detector reads a frame at the frame's own shape. Only the declared input size is changed, in memory, after the SHA-256 check; the weights are untouched; the reshaped detector must agree with the pinned one at load or the scan uses squares and tiles as before.
- Misses on small faces in real footage are higher than the curve's clean photos show. The curve says so in `not`.
- Live camera scanning, background scanning, and a lower cutoff for hard faces stay out. They were reconsidered and are excluded for trust, not for difficulty. (Live public feeds are no longer excluded: §23.)

## 13. Fast's cutoff is 0.60, measured on corrected labels (2026-12-04)

This corrects the number in §1; the rule there stands.

- LFW files a few photographs under two names and a few people under two names. Those pairs were being counted as different people who look identical, and they set the cutoff. `eval/lfw_corrections.json` lists each correction with evidence that does not rest on reading a face: the same name respelled, a documented other name, or two files that are the same photograph. Twins, siblings, and lookalikes stay in as different people. Three photos that only look mislabeled stay in too.
- On the corrected labels the cutoff at one in a million is **0.558**, and its identity-bootstrap range is 0.510 to 0.595. Before, it was 0.586 with a range of 0.52 to 0.73.
- The manifest threshold is **0.60**: above the top of that range and above what each small-face size needs. At 0.60 the false match rate is 0.34 in a million (upper bound 0.96).
- Misses, one photo against one poster: 26.5% before, **17.6%** now. Cross-age (CALFW): 73% before, **64%** now. Stills through the scan: 65% of enrolled people found before, 88% now. No stranger got a card.
- The curve reports the as-labeled cutoff beside the corrected one.

## 14. Real FBI posters are on (2026-12-05; reversed by §17)

The owner turned real posters on.

- `bundles/fast/curve.json` is the full run of workflow `measure` on 2026-12-04 (run 47379453781): threshold 0.60, cutoff 0.558, faces compared from 48 px, and the poster-photo gate of §10 passed on all 143 kept posters (131 with a compared face) with no failures. Its `real_posters_allowed` is true, so **Update posters** runs for Fast.
- The evaluation's honest client got the photos from fbi.gov on a GitHub runner. The same client from another datacenter address got the browser challenge. A phone that is challenged gets no real posters; it never poses as a browser.
- Turned on before the legal review of [legal-review.md](legal-review.md) and counsel's sign-off on image rights. That review still blocks a public release ([release-gates.md](release-gates.md)).
- Groups the posters describe with too few comparisons to tell (every poster x poster group) are listed as not enough data, not as passed.

## 16. Posters are classed by what the FBI list says they are (2026-12-05)

The first real Update posters kept 117 missing posters and **no wanted poster**. The rule looked for the word "wanted" in `poster_classification`, but the live list uses codes (`default`, `ten`, `terrorist`, `fraudster`, `information`, ...), and files most posters under `default`. It also dropped the 149 ViCAP missing-person posters filed under `default`. The synthetic test items had invented classification names.

The classifier (core `classify_item` and `eval/posters.py`, held together by `eval/fbi_classify_cases.json`) now reads `subjects` and the poster's own page address too, following [record-classes.md](record-classes.md), and fails closed:

- **Skipped:** resolved; ECAP; unidentified persons, and "John Doe" / "Jane Doe" / "Unknown ..." titles; ViCAP homicide and sexual assault posters (victims and unnamed series); and **Seeking Information** posters unless they are about terrorism or a missing person. On 2026-12-05 nearly every named Seeking Information poster was about a homicide victim, so the old rule "a named Seeking Information poster is wanted" would have labeled murder victims as wanted. It is withdrawn.
- **Missing:** Kidnappings and Missing Persons, ViCAP Missing Persons (by subject, class code, or page address).
- **Wanted:** Ten Most Wanted, terrorists, fraudsters, crimes against children, law enforcement assistance, and named posters whose subjects are cyber, violent crime, criminal enterprise, white-collar, counterintelligence, human trafficking, transnational repression, or domestic terrorism; parental-kidnapping abductors.
- Anything else is skipped as neither.

On the 2026-12-05 list (1,287 items): 306 missing and 556 wanted kept. The poster-photo gate (§10) was measured on the 143 missing posters the old rule kept, so it is measured again on the new set; if it fails, real posters go off again.

## 15. Poster photos are saved in the repository (2026-12-05)

The owner chose to keep a copy of the poster photos in this repository, fetched by a runner, after being shown that the photos stay public in git and that the specs said no faces in git and no OpenWorld-hosted posters. This section replaces those lines in [handoff.md](handoff.md) and [trust.md](trust.md) for the lead poster photos only.

- `.github/workflows/posters.yml` runs every day from the default branch (and on a change to it). Paused since 2026-12-05 (§18). `scripts/save_posters.py` reads the FBI list and each kept poster's lead photo from fbi.gov, with the same honest client and the same keep rules as the core, and writes `index.json` and `images/<sha256>.<ext>`. A run where fbi.gov refused more than a fifth of the photos fails and publishes nothing.
- The photos live on the **`posters` branch**, never on `main`. Each run replaces that branch with a single new commit, so a poster the FBI closes leaves the branch at the next run. GitHub can still serve an old commit by its hash for a while; removing it sooner needs a request to GitHub.
- A phone still reads the list from api.fbi.gov and asks fbi.gov for each photo first. Only when fbi.gov does not give a photo (a refusal or a challenge page) does it ask the saved copy (`raw.githubusercontent.com/isaacy13/openworld/posters/`), and only for a poster open on the list it just read, for the exact photo address that list names, from a copy under seven days old, with the SHA-256 the copy's index names. The photo is then checked on the phone like any other. The copy cannot add a poster or keep a closed one.
- The saved hash shows the copy was not changed after the runner wrote it. It does not prove the runner got the FBI's bytes; a compromised repository could replace a photo. That is the cost of this choice. The pack's source line says how many photos came from the copy.
- Update posters now reaches `api.fbi.gov`, `www.fbi.gov`, `fbi.gov`, and that one GitHub address. A scan still reaches nothing.

## 18. The saved photo copy is paused (2026-12-05; resumed by §20)

The owner paused the job that saves the FBI poster photos (§15) while real posters are off (§17): no app uses the copy, so running it would only keep republishing the photos.

- `.github/workflows/posters.yml` has no schedule and no push trigger. It runs only when someone starts it by hand.
- The `posters` branch keeps its last copy (2026-12-05, 810 photos) until someone deletes it. A phone ignores a copy over seven days old, so from 2026-12-12 it is not used even if real posters come back.
- **To do when a Fast curve passes the poster-photo gate and real posters go back on:** restore the schedule and push triggers written in the workflow's header comment, and run it once by hand so the copy is fresh before the first phone update.

## 21. Inference engine: one shared CPU engine plus a fast face-finder on each platform (2026-12-05; replaced by §22)

ONNX Runtime's Apple downloads and its source repository went offline in December 2026 (the owner reports Microsoft took them down for malicious content; the pod archive served a wrong SHA-256). The owner chose a hybrid:

- **Shared engine:** one engine built from source on all six targets runs SFace (the embedder), always on the CPU at full precision, as §6 already requires. It is also the detector's fallback and the engine the curve is measured with on Linux. Candidates: OpenCV DNN or tract. Not chosen yet; the comparison against ONNX Runtime's outputs (lowest embedding cosine at least 0.99, detector output difference, CPU time) has not run.
- **Fast face-finder per platform:** YuNet runs on every decoded frame in `complete`, so it is the cost of a long video. Apple: Core ML (part of the OS; neural chip and GPU). Android: LiteRT GPU/NPU, or ONNX Runtime from Maven until it is cleared. Windows: DirectML. Linux: the shared engine. A fast path is used only if it agrees with the shared engine on the load-time test picture; otherwise the scan uses the shared engine.
- **Until then:** no ONNX Runtime upgrade, and the existing pins (PyPI 1.28.0, Maven 1.28.0, NuGet 1.24.2) are checked against Microsoft's announcement before anything ships. The curve is re-measured on the shared engine before the switch.

Plan and state: [engine-handoff.md](engine-handoff.md).

## 22. Inference engine: each platform's own engine for both models (2026-12-05; built on Linux 2026-12-06)

The owner replaced §21's hybrid with option 6 of [engine-handoff.md](engine-handoff.md): each platform runs YuNet and SFace on its own best engine, on the fastest unit that engine uses.

- **Engines:** Apple: Core ML. Android: LiteRT (GPU or NPU) or ncnn/MNN, chosen by measurement. Windows: DirectML. Linux has no platform engine: **OpenCV DNN**, its own engine, built from source.
- **Why OpenCV DNN on Linux:** workflow `engines` (run 47557351042, 4-core AMD EPYC runner) compared it and tract with ONNX Runtime 1.28.0. Both agree: lowest SFace cosine 0.9999998 on 300 LFW faces, and YuNet finds the same 41 faces on 30 frames with boxes 0 px apart. OpenCV is faster: SFace 18.5 ms a face at 1 thread and 9.3 ms at 4 (tract 34.0 and 26.7); YuNet 20.5 ms a 640x640 frame at 1 thread and 11.1 ms at 4 (tract 29.6 and 16.1).
- **This replaces §6** for the embedder: SFace runs on the platform engine's fastest unit (neural chip or GPU), not only the CPU at full precision.
- **One curve per platform engine.** Scores can differ by engine and unit, so a curve describes only the engine and unit it was measured on. Each gets its own full run of the evaluation, with the same rules: the cutoff rule (§1), the poster-photo gate (§10), the compare size (§11). Until a platform's curve exists, Fast reads **Not measured yet** there and real posters stay off there. A gate is never loosened to fit one platform.
- **Until then:** no ONNX Runtime upgrade; it is removed once nothing needs it.
- **Linux runs OpenCV DNN** (2026-12-06). `bundles/fast/curve.json` is the full run of workflow `measure` on OpenCV DNN (run 47570913392), the reference path. It reads as the ONNX Runtime run did: cutoff 0.5584, the poster-photo gate passed, real posters on, threshold 0.60 and 48 px unchanged. A Linux build of the CLI, the desktop app, or the Flatpak always uses OpenCV DNN (the engine is picked by target, not by a flag) and has no ONNX Runtime in it, not even the `ort` crate. A failure to load the models is the `runtime` refusal, worded for any engine. Windows and Android still load ONNX Runtime until their own engines and curves exist. Apple builds run Core ML (2026-12-07): the core calls it through `cpp/coreml.mm`, reads the fp32 packages pinned in the manifest's `[[coreml]]` entries, checked and copied as read before Core ML compiles them, and has no ONNX Runtime in it.
- **Two curves per platform: the fast unit and the CPU** (owner, 2026-12-05). A device whose engine will not run SFace on the fast unit (an older phone, low memory, an operation that unit lacks) uses the CPU path, which has its own curve. Which path ran is checked, not assumed: at load, the fast path's output on a fixed test picture must match the output recorded with its curve, or the scan uses the CPU path. A path without a curve compares nothing; its faces are Not compared.
- **A curve covers one chip family.** Android phones (Qualcomm, MediaTek, Tensor) and Windows graphics cards (NVIDIA, AMD, Intel) can give different scores, so each family is measured on a real device. An emulator measures the host CPU, not a phone's chip. Families not measured read Not measured yet. Built 2026-12-07: the manifest names each curve's family (`curve_family`, and `family` in `[[path_curve]]`), the system and processor (`linux-x86_64`, `macos-aarch64`), and for a unit ONNX Runtime drives, the maker of the device it offers (`onnx_exec::family`). A curve of another family is not read, so iPhones and iPads (`ios-aarch64`) read Not measured yet on both paths until one is measured.
- **A pack belongs to the path that made it** (2026-12-05). A score compares a poster's vector with a face's vector, and a curve describes both made on one path. A poster pack records the engine and unit that made its vectors; a scan on another path re-embeds the posters from their pinned photos on its own path, or refuses. Built with the first platform that has two paths.
- **One curve file per path.** A bundle holds `curve.json` for the reference path (Linux, OpenCV DNN, CPU) and one curve per other path, each naming its engine, unit, and chip family, each pinned by SHA-256 at build time like today's. The library uses the curve of the path that ran. A path's cutoff may differ; the manifest threshold must be at or above every shipped path's measured cutoff, or that path compares nothing.
- **The load-time check has the tolerances the core already uses:** detector outputs within 1e-3 x (1 + |value|) of the recorded ones (the `onnx_exec` rule), and the embedder's vector at a cosine of 0.99 or more with the recorded one (§6's number).
- **Every path is measured on the same photos.** The device only makes vectors: the evaluation's list of photos goes in, one line of vectors per photo comes out (the format of `openworld-eval vectors`), and a Linux runner does all the counting. Poster photos come from one saved snapshot (§24), not from a new read of fbi.gov per path, so curves are comparable and fbi.gov is read once.
- **Apple's two paths** (2026-12-06; the owner asked for the best choice, evidence in [engine-handoff.md](engine-handoff.md)). Both models in fp32. Fast: the GPU (CPU_AND_GPU), YuNet at a list of sizes, a size not listed padded to the next listed one. CPU: CPU_ONLY. On an M1 Pro and an M2 Pro the GPU path gives the same bytes and is inside the load-time tolerance of the Linux reference; the CPU path differs between them by at most 3.6e-6. The Neural Engine (fp16 only) is 0.6 ms a face faster for SFace but is 0.04 from the reference; it stays an option if phone battery use calls for it.
- **Apple's curves are in the bundle** (2026-12-07). Workflow `apple-curves` run 47744347554 made every vector on the owner's Mac mini (an M2 Pro), one path at a time, and counted them on Linux: `curve-coreml-gpu.json` (`CoreMlGpu`) and `curve-coreml-cpu.json` (`CoreMlCpu`), named in the manifest's `[[path_curve]]` entries. Both read as Linux does: cutoff 0.5584, faces compared from 48 px, the poster-photo gate passed, real posters on. The CPU path's numbers equal Linux's; the GPU path's small-face cutoffs move by up to 0.003. Each records the fast path's load-time check. `curve.json` is now workflow `measure` run 47744347527, the first on the saved snapshot `dd3c6f2` (§24): the same cutoff and gate result; poster x poster 5 false matches in 1,129,380 pairs, Male 0 in 455,430 (upper bound 8.4e-06), 709 people after merging. Not measured yet: iPhones and iPads, Windows, Android.
- **Windows's curves are in the bundle** (2026-12-07). Workflow `windows-curves` run 47774185252 made every vector on the owner's Windows runner (an RTX 3060 and a Core i5-11400F), one path at a time, and counted them on Linux: `curve-directml-gpu.json` (`DmlExecutionProvider`, family `windows-x86_64-nvidia`) and `curve-windows-cpu.json` (`CPUExecutionProvider`, `windows-x86_64`). The CPU path reads as Linux does. DirectML: cutoff 0.5599 (identity-bootstrap range 0.510 to 0.593, under the 0.60 threshold), faces compared from 48 px, the poster-photo gate passed, real posters on. AMD and Intel graphics cards are not measured: their DirectML path reads Not measured yet, so the load-time check sends them to the CPU path.
- **Runners:** Apple on the macOS runner or the owner's Mac mini (`APPLE_RUNNER`); Windows on the owner's self-hosted runner with a graphics card (set up 2026-12-05); Android needs a real phone on a runner (open). The owner has no Android phone and plans none (2026-12-07), so Android stays Not measured yet on both paths: its build still runs ONNX Runtime with no curve, and its engine is not chosen.

## 23. Live public feeds are no longer excluded (2026-12-05; decided, not built)

The owner removed the rule that kept OpenWorld from reading live public video feeds, such as a public webcam of a city square. What stays out is a person pointing a camera at someone: no shell opens a camera (§12), and there is no background capture of the device's own camera.

- This corrects "a live street scanner" in [handoff.md](handoff.md), the live-scanning line in §11, "live public-space scanning" in [mvp-questions.md](mvp-questions.md), and the "no live scanning" premise of [legal-review.md](legal-review.md) and [first-principles.md](first-principles.md), for public feeds only.
- Not built, and not part of v0 unless the owner says so. The owner's plan is to improve accuracy first.
- Everything else stands for a feed as for a file: the cutoff rule and the chance line (§1), the gates, a candidate is not an identification, no auto-report, a tap opens the poster's FBI page, and the legal review blocks a public release ([release-gates.md](release-gates.md)).

## 24. The evaluation reads a saved poster snapshot, on a branch that keeps its history (2026-12-06)

§22 said the posters every curve measures come from one saved snapshot, "the `posters` branch at a named commit". That branch cannot be it: each run of `posters.yml` replaces it, so an old commit does not stay, and it holds only each poster's lead photo, not the list text the measurement reads (the sex and race for the groups, the titles that join one person's posters) or a poster's other photos. The owner chose to publish the snapshot on a branch that keeps its history.

- `scripts/snapshot_posters.py` reads the FBI list and every photo the evaluation reads (up to 5 a poster, 4,000 in all), the way `save_posters.py` reads (an honest User-Agent, the core's FBI hosts only, paced, a thin run refused). It writes `list.json` (every item as api.fbi.gov returned it), `photos.json` (each photo's file and SHA-256, or why it is missing), and the photos.
- Workflow `poster-snapshot` adds each snapshot to the **`poster-snapshots`** branch as one new commit and never force-pushes it. It runs by hand (once on the default branch) or on a push of its files whose commit message has `[snapshot]`.
- `eval/poster_snapshot.txt` pins the commit every run of `real_faces.py` measures. The run refuses unless its `--poster-snapshot` folder is a checkout of exactly that commit, and every photo is checked against its SHA-256. The curve's `poster_domain` names the commit (`snapshot`). Workflow `measure` and CI's sampled check check it out; no run reads fbi.gov any more.
- The first snapshot is commit `dd3c6f2` (read 2026-12-06T01:44:40Z): the whole list (1,287 items), and 1,765 of the 1,895 photos of the 862 kept posters (fbi.gov refused the rest). The published curve was measured on a live read the day before; the next full run of `measure` measures this snapshot (done 2026-12-07, run 47744347527, §22).
- The app's photo copy (§15) is unchanged: the `posters` branch still holds only the current lead photos, replaced each run, because a phone must not fall back to a closed poster's photo.
- Removal requests: a photo can be removed from the newest snapshot by taking a new one after the FBI closes the poster; removing it from older commits means rewriting `poster-snapshots`, which only the owner does, and which breaks the curves that name those commits. Republishing the list and more photos is part of the legal review's question on republishing (§15, [release-gates.md](release-gates.md)).

## 20. Real FBI posters are on again (2026-12-05)

The owner kept real posters on only if the poster-photo gate passes. The full run of workflow `measure` with §19's rule (run 47499695508) passed, so `bundles/fast/curve.json` is that run, with `real_posters_allowed: true`. The threshold (0.60) and the 48 px compare size are unchanged.

- **The list:** read to its total; 862 posters kept, 773 with a compared face. 41 posters were joined to another because they carry one photograph: 30 checked pairs, nearly all a group poster (APT, IRGC, GRU, DPRK and similar case posters) and one member's own poster, and the two Sacramento mail-fraud posters of §17, whose crossed photos were each one photograph (face-box correlation 0.99 and 1.00). 708 people after merging.
- **Male, poster x poster:** 0 false matches in 456,319 pairs; Wilson upper bound 8.4e-06, under the 1e-05 group limit. A narrow pass: one false match in a later run could fail it again, and §16's rule then turns real posters off again.
- **Poster x poster overall:** 5 false matches in 1,128,891 pairs (4.4e-06), still fewer pairs than the 1,920,730 the gate needs, so listed as not enough data. The 5 are three poster pairs: a group poster and a member's poster whose photos are not one photograph, a man's and a woman's fraud posters from one case, and a group poster and a member's poster (sex unknown on both).
- **Poster x LFW** stays under its 2e-06 limit.
- The saved photo copy (§15) is on again: `posters.yml` has its schedule and push triggers back (§18), and a push of this change runs it once.
- Real posters on is not legal review or source clearance ([release gates](release-gates.md)).

## 19. One photograph on two posters is one person (2026-12-05)

The owner asked for the most accurate measurement. The review in §17 showed that 22 of 24 poster pairs behind the false matches were a group poster against one member's own poster, and the failing Male pair is two posters whose second photos cross: each carries a file named for the other's surname that matches the other's first photo. Whether those are copies of one photograph can be read from pixels, without reading a face.

- `eval/same_photo.py` decides it from the face's surroundings and the face box's own pixels after one fitted move (keypoints, RANSAC, correlation 0.95 or more). On LFW it joined all 389 made copies and none of 1,000 pairs of different people or 300 photographs with another face pasted in (`eval/README.md`, "Same photograph"; `eval/calibrate_same_photo.py` reproduces it).
- Posters with one photograph are one person, as posters with one photo file already were. Every pair of photos on posters not already one person that scores 0.5 or more is checked. The rule and its thresholds are fixed before the run that uses them.
- The review file lists every pair joined this way, with both FBI pages and the photos' captions, so a person can still read it. The curve counts only how many posters were joined.
- It changes nothing else: not the threshold, not the gate rates, not the group limits. If the Male pair is not one photograph, the gate still fails on it and real posters stay off.

## 17. Real FBI posters are off again (2026-12-05; reversed by §20)

§16 said real posters go off if the poster-photo gate fails on the fixed classifier's set. It failed. `bundles/fast/curve.json` is now the full run of workflow `measure` on 2026-12-05 (run 47456435131), with `real_posters_allowed: false`. The threshold (0.60) and the 48 px compare size are unchanged.

- **The list:** 1,287 items, read to its total. 306 missing and 556 wanted kept; 768 of the 862 had a compared face (89%).
- **Failed:** poster x poster, sex Male: 2 false matches in 444,288 pairs; the identity-bootstrap upper bound, 2.53e-05, is over the group limit of 1e-05.
- **Poster x poster overall:** 31 false matches in 1,105,431 pairs (2.8e-05). That is fewer pairs than the 1,920,730 the gate needs, so it is listed as not enough data, not as passed. 8 of the 31 score at or above 0.99; the merge rule joins posters only by the same name or the same file. The review below found what they are from the posters' text, not from the faces.
- **Poster x LFW:** 0 false matches in 19,014,530 comparisons (upper bound 2.0e-07), under the 2e-06 limit.
- **Misses:** two different photos on one poster fail to match 62% of the time (85% when one is age-progressed). A real poster subject in a user's file is missed more often than found.
- Which posters the 31 false matches are is not in the curve. The measure run also writes `poster-false-matches.json` (a 30-day CI artifact, never committed): each pair of posters with their FBI pages and their own text (aliases, dates of birth, description), so the owner can say from the text whether a pair is one person filed twice. A merge rule that follows from that is written down before the next run and applies to every pair.
- **What the review showed** (run 47485561862 on a3d0405, same gate result: Male 2 in 457,558, upper bound 2.4e-05). It listed 24 poster pairs behind 29 false matches. 22 pairs, all 8 at or above 0.99 included, are a group poster (a case title with no stated sex or date of birth, such as an APT or IRGC actors poster) against one member's own poster from the same case: the same or overlapping charges, the same field office where one is given, published within five months of each other. The group poster carries the member's photo, so these are not two names for one person, and none is in the Male group. The two Male false matches are one pair: two Sacramento mail-fraud posters with similar surnames whose text gives different dates of birth (six years apart) and different places of birth. By their text they are two people, so the merge rule does not join them and the Male failure stands. The other pair is a man and a woman on two fraud posters from one case.
- **Open for the owner:** whether a group poster is compared as a different person from its members' own posters. A rule for that is written from the text (sex and dates of birth missing, same case) before a run, and it cannot change the Male result above.
- The gate is not loosened to fit this result. The saved photo copy (§15) and the classifier (§16) stay; Update posters refuses with `real_posters_off` until a curve passes.

## 12. No camera, ever (2026-12-04)

The owner removed the live camera and the in-app recorder from every "later" list. OpenWorld reads a photo or video the person already has. No shell asks for the camera permission, and none may be added. The older "parked" and "later" notes in [design-gaps.md](design-gaps.md) and [frictionless-ux.md](frictionless-ux.md) are corrected.

## 25. False matches by group, measured on FairFace (2026-12-08)

The owner's goal is high precision. The specs listed a demographic evaluation as open, and the legal review named unaddressed group differences as a risk. FairFace validation (Karkkainen and Joo, 2021: 10,954 Flickr photos, race, sex, and age labeled by annotators, balanced by race, CC BY 4.0) now runs in workflow `measure` through the scan's own detection, gates, and embedder (`eval/demographics.py`, the curve's `demographics`). Full runs 47992614295, 48002840271, and 48076861154 (published), on OpenCV DNN; nothing else in the curve changed.

- FairFace has no identities. Every pair counts as two people, so several photos of one person count as false matches, and nobody can say how many there are without deciding from the faces. The false match rates at 0.60 are therefore an upper bound: 5.2e-5 over all 26.7 million pairs (LFW: 3.6e-7), and 1e-4 to 1.5e-3 within one race and sex (highest: East Asian men, 196 in 126,756 pairs). The poster x poster check found 0 in 455,430 pairs within men in the same run, so most of these are probably one person twice. This is not settled.
- The bulk is settled. The score at a false match rate of 1e-2 sits 3,000 to 9,000 pairs into a race's tail, too many for repeated photos of one person to move. Within White pairs it is 0.32; within Latino/Hispanic and Middle Eastern pairs 0.34 to 0.35; within Black, Indian, East Asian, and Southeast Asian pairs 0.38 to 0.39. Within people labeled under 20 it is 0.44, against 0.30 for 20 to 39. Different people of those races, and children, score closer together with this embedder. That is the known pattern (NIST IR 8280), and it means the LFW rate in the chance line is likely low for them by a factor not yet measured.
- 67% of FairFace photos have a compared face; most of the rest fail the pose gate (`why_pose`). The share is similar across groups (61% to 76%).
- Nothing is a gate, and the cutoff rule (§1) and threshold are unchanged. The disclosure line `groups_unmeasured` and the Terms now say that false matches are more likely for children and for people of some races, and that how much more likely at the cutoff is not measured (Terms and `legal::VERSION` dated 2026-12-08).
- Still open: false matches at the cutoff and misses, by group, on a set with identities and group labels, for example one whose license allows evaluating fairness. The public candidates found so far are under research agreements or need an application.
- **The owner applies for such a set** (2026-12-08), for example Meta's Casual Conversations, made for fairness evaluation. The evaluation is ready for it: `real_faces.py --group-set` reads a CSV of photos with a person and group fields, on the machine that holds the licensed set, and writes `groups_with_identities` to the curve: false matches and misses at the threshold and the score at FMR 1e-3 to 1e-6, for each group with enough pairs. A group's score is reported only when it has at least 1 / FMR pairs; before this, FairFace's two smallest groups (60 and over; Middle Eastern women) showed their single highest score at 1e-5. A threshold that holds for every group is decided on that measurement, not before.

## 26. Claude's security review is the launch review (2026-12-22)

The owner chose a published security review by Claude in place of an outside audit before launch.

- The published review gives its scope, date, and findings, and says plainly that it is not independent: Claude wrote most of the code it reviewed.
- It is published after its findings are fixed and the review is repeated on the fixed code: [security-review.md](security-review.md).
- Nothing may say OpenWorld was independently audited. An outside audit can still be added later.
- The computer-vision review keeps its rule: an independent one, or a plain statement that it was not done.

## 27. Test face templates stay private and are deleted (2026-12-23)

The evaluation makes face templates of test photos and FBI poster photos. Anyone signed in to GitHub can download a public repository's workflow artifacts.

- `apple-curves` and `windows-curves` encrypt a device's vectors before they leave it (`eval/seal.py`). The key is the repository secret `VECTORS_KEY`; a run without it stops before it measures anything. `coreml` no longer uploads the engines' raw outputs, which held the templates of 300 LFW faces; the printed SHA-256s still compare two Macs. Artifacts uploaded before this change stay until they expire or are deleted.
- `real_faces.py` deletes cached vectors over 21 days old at every start, and workflow `forget-templates` does so daily on the owner's Mac and Windows machine. The goal is that none is kept past 30 days; it holds once the workflow is on the default branch while GitHub keeps the schedule enabled, and while a machine is on at least once in nine days.
- A photo whose caption credits someone other than the FBI is left out of new copies on `posters` (§15) and `poster-snapshots` (§24). Existing copies are unchanged. The next snapshot therefore holds a few photos fewer than `dd3c6f2`, and a phone cannot fall back to the saved copy for a poster whose lead photo is credited (none on 2026-12-06). A photo with no credit in its caption is still copied; the rule does not show who took it.

## 28. Errors by age and skin tone, measured on Casual Conversations v2 (2026-12-23)

The owner accepted Meta's Casual Conversations V2 Dataset License Agreement on 2026-12-23 (§25's open item). The set is 26,467 videos of 5,567 paid adults. Each gave their own age; annotators labeled apparent skin tone on the Monk scale. It has no race labels and nobody under 18. Meta publishes ten frames of each video; `eval/casual_conversations.py` takes the middle one and counts as `real_faces.py --group-set` does. Measured on the owner's Mac (Apple M2 Pro) on Core ML at 0.60. The numbers are the CPU path's; the GPU path agrees (767 false matches for 763, misses 9.97% for 9.99%).

- Every video was read. 23,757 of the 26,467 frames (90%) have a compared face, from 5,553 people; 1,769 fail the exposure gate.
- **False matches as labeled: 763 in 282,141,022 different-person pairs (2.7e-6).** LFW's rate is 3.6e-7. This is the measurement.
- They are clustered. 33 pairs of people, at least half of whose photo pairs match, hold 635 of the 763. In the 13 pairs where every photo pair matches, the mean score of a pair of people is 0.75 at the median, as the mean score of one person's own photos is (0.755): probably one person enrolled twice. Without the 33 pairs the count is 128 in 282,140,303 (4.5e-7). That is an estimate, not a finding, and it may be too low: the pairs are picked by the score being measured, nobody looked at a photo to confirm one, and two people who look alike are left out with them. A person enrolled twice whose photos match less often is still counted. Of the 33, all agree on country and 32 on gender, but 10 differ in labeled skin tone and 10 in age by more than a year. The result file carries it as `if_enrolled_twice`.
- Within one skin tone, as labeled and by that estimate:

  | Monk scale | People | Different-person pairs | False matches | Without the 33 pairs |
  | --- | --- | --- | --- | --- |
  | 1 | 30 | 12,052 | 0 | 0 |
  | 2 | 299 | 1,228,126 | 20 | 0 |
  | 3 | 740 | 7,535,947 | 36 | 0 |
  | 4 | 962 | 10,854,935 | 3 | 3 |
  | 5 | 2,500 | 40,526,786 | 93 | 12 |
  | 6 | 720 | 4,502,201 | 0 | 0 |
  | 7 | 166 | 307,695 | 0 | 0 |
  | 8 | 91 | 110,558 | 286 | 0 |
  | 9 | 39 | 15,903 | 27 | 0 |
  | 10 | 6 | 452 | 6 | 6 |

  As labeled, scales 8 to 10 run hundreds to thousands of times the overall rate; by the estimate, only scale 10 does, and it is 6 people. Neither settles it. A group under a million pairs cannot show a rate near 1e-6 either way: that is scale 1, every scale from 7 up, and the two age bands below with about 20,000 pairs. By age: 601 in 191,388,296 pairs for 20 to 39 (107 by the estimate), 118 in 6,798,365 for 40 to 59 (16), and none in about 20,000 pairs each for 18 and 19 and for 60 and over.
- **Misses: 4,456 of 44,624 same-person pairs (10.0%)**; one pair a person, 390 of 5,518 (7.1%). Over all pairs they are higher in the oldest, the youngest, and the darkest-skinned groups, which are small. With Wilson intervals, which are too narrow because one person gives several pairs: 60 and over (40 people) 88 of 470, 18.7% (15.5 to 22.5); 40 to 59 (749 people) 1,005 of 7,840, 12.8% (12.1 to 13.6); 20 to 39 (4,707 people) 3,298 of 35,665, 9.2% (9.0 to 9.6); 18 and 19 (38 people) 64 of 426, 15.0% (11.9 to 18.7). Scale 9 (39 people) 70 of 387, 18.1% (14.6 to 22.2); scale 10 (6 people) 21 of 76, 27.6% (18.8 to 38.6); scales 1 to 8, 8.6% to 13.6%. One pair a person, the small groups have too few people to rank: 3 of 39 for 60 and over, 8 of 38 for 18 and 19, 5 of 35 for scale 9, 1 of 6 for scale 10. A person's videos may be from one day, so misses against an old poster photo are likely higher than any of these.
- Nothing is a gate, and the threshold and the cutoff rule (§1) are unchanged. The license allows these labels for measuring only, so no cutoff is fitted to this set; §25's threshold that holds for every group waits on data whose license allows it. The disclosure line `groups_unmeasured` and the Terms are unchanged: race and children are still not measured at the cutoff.
- The set stays on the owner's Mac, outside the repository and off GitHub's runners, and CI never reads it. Only counts and rates are written here, and nothing that names a participant or a pair. Its vectors are face templates: `measure` deletes the cached ones over 21 days old as `real_faces.py` does, and the owner's copy of the frames and vectors is deleted by hand within 30 days of 2026-12-23 (§27). Linux's, Windows's, and Android's paths were not measured on it.
- Still open: whether the 33 pairs are one person each, the rates for the small groups, and the same by race and for children.

## Still open

Legal review, measured phone heat and battery on named devices, signed release binaries, false match and miss rates at the cutoff by race and for children (§25: FairFace shows children and some races score closer together, by an amount not measured at the cutoff; §28 measured age and skin tone among adults), and the FBI's answer on photo access ([fbi-access-request.md](fbi-access-request.md)): www.fbi.gov gave poster photos to the evaluation's honest client from a GitHub runner on 2026-12-04 and a browser challenge to the same client from another datacenter address, and OpenWorld will not pose as a browser.
