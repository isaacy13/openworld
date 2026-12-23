# Measurements

`real_faces.py` measures the Fast bundle (YuNet 2023mar + SFace 2021dec) on public face photos and writes its curve, `bundles/fast/curve.json`. The scan is the Rust library. The scripts only count.

Real FBI posters stay off unless the poster-photo check below passes on a full run. Only then does the curve say `real_posters_allowed: true`, and its picker line says why. The published Fast curve says `true`: a full run on 2026-12-05 read the whole list, measured all 862 kept posters, joined posters that carry one photograph, and passed ([decisions §20](../docs/decisions.md)).

## What is measured

- **Cutoff.** Every same-person and every different-person pair of LFW photos (about 87 million pairs), faces enlarged 2x. The measured cutoff is the lowest score whose false match rate (FMR) is at or under one in a million. The run fails if the manifest threshold is under it.
- **FMR and FNMR** at the manifest threshold, at FMR 1e-3 to 1e-6, and in a table every 0.02. Each rate has its count, its trials, a Wilson interval, and an identity bootstrap interval (people are resampled, not pairs, because one person's photos are in many pairs). The false matches also report how many people and photos are behind them.
- **Miss rate.** The headline is one pair per person: each person's first two compared photos. That is what one poster against one photo sees. The all-pairs miss rate is weighted toward people with many photos.
- **Quality gates.** The share of LFW photos whose center face is compared, and the count for each gate code (`why_small`, `why_pose`, `why_blur`, `why_exposure`, `why_confidence`, `why_unaligned`), at 2x and at native size. The face nearest the middle of the photo is the labeled person; when it fails a gate, another face is never used in its place.
- **Held out.** CALFW (cross-age) and CPLFW (cross-pose), 6,000 pairs each, at the manifest threshold, unchanged. A same-person pair without a compared face is a miss. A different-person pair without one is reported as not compared, never as a true negative.
- **Groups** (`demographics`, code in `demographics.py`). FairFace validation (Karkkainen and Joo, 2021; CC BY 4.0; 10,954 Flickr photos labeled with race, sex, and age by annotators, balanced by race), at padding 1.25, read from a Hugging Face mirror at a pinned commit and checked by SHA-256. Each photo's center face goes through the scan's own detection, gates, and embedder. False matches are counted within each race, sex, age band (under 20, 20 to 39, 40 to 59, 60 and over), and race and sex together, at the manifest threshold, with the score at FMR 1e-2, 1e-3, 1e-4, and 1e-5 where a group has the pairs to tell (1e-2 and 1e-3 are tens of thousands of pairs, which a few photos of one person cannot move), and the share of each group's photos that were compared. FairFace has no identities, so every pair counts as two people: one person twice can only raise a rate. A pair at or over the threshold that is one photograph (below) is counted apart. Misses by group cannot be measured here.
- **Groups with identities** (`groups_with_identities`, only with `--group-set`). A licensed set that names the person in each photo and their group, converted to a CSV: `path` (relative to the CSV), `person`, and one column per group field (for example `sex`, `age`, `skin_tone`); a person whose labels differ between photos is refused. For each field, and all fields together: false matches between different people and misses between one person's photos at the manifest threshold, the miss rate for one pair a person, and the score at FMR 1e-3 to 1e-6 where the group has at least 1 / FMR different-person pairs. The set stays on the machine that runs it and is never committed or uploaded; `--group-set-name` writes its name, license, and version to the curve.
- **Scans.** Stills through `openworld scan`: enrolled people found, a wrong poster, strangers carded. The scores the scan reports must equal the library's cosines within 1e-4. Then H.264 clips: the enrolled face on screen for one second while it drifts and grows, under `complete` and `measured`; stranger clips (the false match rate of a multi-frame template); and a two-frame appearance, which must never be a candidate (`too_brief`).
- **Phone files.** A JPEG stored sideways with its orientation tag, a 12-megapixel photo with a 560 px face and one with a 190 px face, and a portrait clip stored on its side with a display rotation. The detection size is automatic, so both 12-megapixel files should be found.
- **Small faces** (`small_faces`). The manifest asks to compare faces under 112 px (`compare_face_px`). Each LFW photo is shrunk until its face is 48, 64, 80, or 96 px across, laid in a 1280x720 frame, and read by the scan's own detection, gates, and embedder. Every small face is compared with every full-detail LFW photo: a poster photo is large, the face in the file is not. A size holds when its own cutoff at FMR 1e-6 is not above the manifest threshold, it was measured on at least a million different-person pairs, and every larger size holds too. Each size's cutoff is a single number without an interval. The curve's `small_faces.compare_face_px` is the smallest size that holds; the library compares nothing smaller, and falls back to 112 px when the curve has no such entry. A full run fails when the manifest asks for a smaller size than holds.
- **Detection.** WIDER FACE validation recall for labeled faces of 112 px and up on the original image, 64 to 112 px, 48 to 64 px, and 64 px and up on the detection image, each split by occlusion.
- **Hardware.** The machine, the provider (CPU), and `openworld bench`: timings per provider and how far an accelerated provider's scores drift from the CPU's.
- **Chance per scan.** Expected false candidates = FMR x posters x compared faces, for 50, 200, and 1,000 posters and 10, 100, and 1,000 faces, with the upper bound. `chance.fmr_at_cutoff` drives the line each scan prints.
- **Poster photos** (`poster_domain`, code in `posters.py`). The public FBI list (`api.fbi.gov/wanted/v1/list`), read page by page to its `total` with a pause between requests, classified with the core's own rules (`classify_item` in `core/openworld-core/src/update.rs`; both are tested on `fbi_classify_cases.json`). Up to 5 photos per kept poster and 4,000 in all are downloaded, from fbi.gov only, and compared at their own size through the scan's gates. It reports:
  - false matches poster x poster (different posters, different people) and poster x LFW (every LFW face as the public), with counts, Wilson and identity-bootstrap intervals, and the same by the `sex`, `race`, and `race_raw` the poster states (`unknown` when it is blank);
  - misses between one poster's own photos, which include age-progressions and old photos;
  - posters with no compared face, by reason;
  - the raw `poster_classification` counts, kept and skipped, so a class the rules miss shows up;
  - expected false candidates per scan for the measured poster count and 10, 100, and 1,000 faces.
  Posters with the same name, the same photo file, or the same photograph (below) are one person. A poster that names two people (`AND`, `&`) gives no same-person pairs.

### Same photograph

A group poster carries its members' photos, and one photo can be filed on two posters. The face embedding cannot tell a copy of one photograph from two people who look alike, and nobody decides it from the faces. `same_photo.py` asks only whether two pictures are one photograph: each face's surroundings are cut out at the same scale (3.2 face-widths, 200 px), SIFT keypoints are matched, one move is fitted by RANSAC, and a pair is the same photograph when at least 20 keypoints and 30% of them agree, the move is near none (scale within 15%, turn within 10 degrees, face centre within 0.15 face-widths), and the pixels of the face box, moved, correlate at 0.95 or more. Every pair of photos on posters not already one person that scores 0.5 or more is checked; the review file lists the pairs it joined (`merged_as_one_photograph`) and the curve counts the posters (`people.posters_joined_by_the_same_photograph`).

The thresholds were set on LFW, and `calibrate_same_photo.py` reproduces it (seed 20261205):

| Set | Pairs | Judged the same photograph | Face-box correlation |
| --- | --- | --- | --- |
| Copies: resized 0.5-2x, JPEG 35-85, cropped, re-toned or gray, pasted into a montage | 389 | 389 | 0.983 and up |
| Different people | 1,000 | 0 | at most 0.762 |
| One photograph with another person's face pasted into the face box | 300 | 0 | at most 0.760 |
| The 3,000 most alike photos of one person | 3,000 | 18 | |

The 18 are pairs inside one person's folder that the check calls one photograph; LFW holds such duplicates, and the check does not read who is in them. It reads pixels; a lookalike in another photograph does not pass it, and a merged pair is still listed for a person to read.

### Where the poster run can run

Probed on 2026-10-19 and 2026-10-20: `api.fbi.gov` answers GitHub's runners and a home network. `www.fbi.gov`, which serves every poster photo, answers every request that is not a real browser with Cloudflare's managed challenge ("Just a moment...", HTTP 403, an HTML page instead of the photo), from GitHub's runners and from the owner's home network alike, whatever the User-Agent or headers; a browser on the same network loads the photo. OpenWorld will not pose as a browser to pass that control, so the poster-photo run, and real posters in the apps, wait on the FBI's answer to [docs/fbi-access-request.md](../docs/fbi-access-request.md). The script's User-Agent is `openworld-eval/1`; the earlier `openworld-eval (+https://github.com/isaacy13/openworld)` was refused by `api.fbi.gov` itself.

### The poster-photo gate

`real_posters_allowed` is true only on a full run (no `--people`, no `--posters`, the list read to its total) where the upper 95% bound of the false match rate (the wider of Wilson and the identity bootstrap) is at or under `GATE_FMR` (2e-6) for poster x LFW, and for poster x poster when it has enough comparisons, and at or under `GATE_GROUP_FMR` (1e-5) for every sex and race group with enough comparisons. Enough is the count at which zero false matches could pass, about 3.84 / rate: 1.92 million comparisons overall, 384,000 for a group. Smaller sets and groups are listed under `poster_domain.gate.not_enough_data`; only poster x LFW must have enough. The two rates sit at the top of `real_faces.py`; the owner accepted them on 2026-10-19. The cutoff rule (the manifest threshold may not be under the LFW cutoff) is a separate failure. `poster_domain.gate.failures` says what blocked.

The photos are downloaded into `--data` and refused unless their SHA-256 matches the pins in `real_faces.py`. CALFW and CPLFW are pinned as whole sets, so only a full run checks them; a sampled run says so in its log. No photo is committed. Only counts, rates, and thresholds are written. The FBI list and poster photos come from one saved snapshot, the commit of the `poster-snapshots` branch that `poster_snapshot.txt` pins ([decisions §24](../docs/decisions.md)); `--poster-snapshot` names a checkout of exactly that commit (`git fetch origin poster-snapshots && git worktree add /tmp/poster-snapshot "$(cat eval/poster_snapshot.txt)"`), and each photo is checked against its SHA-256. No run reads fbi.gov. No uid, name, URL, or caption reaches the curve. `--no-posters` skips them.

## Run

```sh
python3 -m pip install numpy==2.1.3 pillow==13.0.0 opencv-python-headless==5.1.0.95 pyarrow==26.0.1  # as CI
python3 scripts/build_opencv.py              # OpenCV DNN from pinned source (decisions §22)
python3 scripts/fetch_weights.py fast        # pinned YuNet and SFace
cargo build --release --manifest-path core/Cargo.toml -p openworld-cli --features eval
cargo build --release --manifest-path eval/real/Cargo.toml
python3 eval/real_faces.py --bin core/target/release/openworld \
  --eval-bin eval/real/target/release/openworld-eval --poster-snapshot /tmp/poster-snapshot --out /tmp/fast-curve.json
```

Workflow `measure` measures on OpenCV DNN, Linux's engine. Until it is on the default branch (where it can be started by hand), a push that changes it, `real_faces.py`, or `posters.py` runs it only when the commit message has `[measure]`. On Linux both programs always build with OpenCV DNN, on Apple with Core ML; elsewhere they load ONNX Runtime (`python3 scripts/fetch_ort.py` first), whose curves are not measured yet. `--features eval` puts each track's poster scores in the result. Never ship that build. `eval/real` (`openworld-eval`) prints the library's vectors and builds the evaluation poster pack; it is not shipped, and the `openworld` command still has no way to turn a photo into a poster.

Another path's curve (decisions §22) is made in two steps. The device makes the vectors, and counts nothing: `real_faces.py --eval-bin ... --poster-snapshot ... --unit fast --vectors-only DIR` (`--unit cpu` for its CPU path). Linux counts them, and runs the scans itself: `real_faces.py --bin ... --eval-bin ... --poster-snapshot ... --vectors-from DIR --out curve.json`. Workflow `apple-curves` does both for Core ML. The vectors are face templates, so between the two jobs they are encrypted (`eval/seal.py`, repository secret `VECTORS_KEY`), and the cached ones on a machine are deleted once they are 21 days old (`eval/forget.py`, at every run, and daily by workflow `forget-templates` once it is on the default branch; delete a `--vectors-only` folder made by hand yourself).

Copy the full run's output to `bundles/fast/curve.json` and rebuild: the library pins an official bundle's curve by its SHA-256 at build time.

CI runs a fixed sample against the published curve:

```sh
python3 eval/real_faces.py --bin core/target/release/openworld \
  --eval-bin eval/real/target/release/openworld-eval \
  --people 300 --wider-images 500 --fairface-images 2000 --scan-people 30 --video-people 5 --posters 100 \
  --check bundles/fast/curve.json > /dev/null
```

It fails unless the score at FMR 1e-4 is within 0.01 of the published one, every sampled rate's 95% interval holds the published rate (LFW false matches included), no stranger still or clip gets a card, and the scan's scores equal the library's. The poster rates (false matches overall and by group, and misses one pair per poster) are checked the same way when both curves have them; when either lacks `poster_domain` (an older published curve, or the list could not be read) they are skipped with a note. The published `real_posters_allowed` and picker line must be what its own `poster_domain` gives. A sample never turns real posters on. A full run fails on the last two and when the manifest threshold is under the measured cutoff. It still writes the curve first.

A licensed set with identities and group labels (decisions §25) is measured on the machine that holds it, never on a GitHub runner: add `--group-set /path/to/set.csv --group-set-name "<name>, <license>, <version>"` to the full run above.

`casual_conversations.py` turns one such set, Meta's Casual Conversations v2, into that CSV (one of Meta's own frames a video, age and skin tone) and measures it alone, without the full run. Its frames and vectors stay on that machine. Its result gives the rates as labeled, and beside them an estimate without the pairs of people who may be one person enrolled twice (`if_enrolled_twice`); the numbers are in [decisions §28](../docs/decisions.md).

`python3 -m unittest discover -s eval -p 'test_*.py'` tests the counting on synthetic numbers.

## Shared engine

`engines/` compares the candidate shared engines with ONNX Runtime ([decisions §21](../docs/decisions.md), [engine handoff](../docs/engine-handoff.md) step 1). `engines.py inputs` makes 300 SFace crops (LFW pixels 69..181) and 30 YuNet frames (640x640) from the pinned LFW; `run.sh` runs ONNX Runtime (with no network), OpenCV DNN (its own engine), and tract (`engines/tract`) at 1 and 4 threads, and writes each engine's timings and the comparison. SFace passes at a lowest cosine of 0.99 (§6). YuNet's raw outputs are checked with the load-time rule of `onnx_exec.rs`, and passes when every frame decodes to the same faces with boxes within 1 px. Workflow `engines` runs it on a GitHub runner.

## What the numbers mean

The base rate matters more than the rate. A scan compares every face with every poster. At an FMR of one in a million, 1,000 posters and 1,000 faces are a million comparisons: about one false candidate from chance alone. The curve's `chance.per_scan` table gives the numbers and their upper bounds. A candidate is not an identification.

They do not mean:

- LFW, CALFW, and CPLFW are celebrity press photos. They are not mugshots, posters, CCTV, or NIST. NIST FRTE numbers are not this curve.
- LFW has no demographic labels. The poster groups are the sex and race the FBI wrote on the poster, not self-description. FairFace's groups are what annotators judged from Flickr photos, not self-description, mugshots, or footage, and give false matches only, not misses.
- The poster x LFW rate uses press photos as the public, not the phone photos and video a scan reads.
- LFW faces are enlarged from about 94 px for the main measurement. The small-face measurement shrinks clean press photos. A small face in real footage is also blurred, noisy, and compressed, and is missed more often.
- The clips are stills moved on a gray screen, not real footage.
- The rates are on the CPU. Another provider is described only as far as `openworld bench` shows its scores match.

`open-curve-2026-10-18.json` is the earlier Open bundle's curve, measured on the old pipeline at cutoff 0.51. It is kept for reference. It is not comparable with this one.
