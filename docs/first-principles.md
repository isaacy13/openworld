# First-principles review, 2026-12-04

The owner asked for every limit in these specs to be checked against measurement instead of against the earlier text: which limits are physics, which are trust, and which were assumptions. This file records what was measured, what changed in the code, what was tried and dropped, and what stays out on purpose. [decisions.md](decisions.md) section 11 carries the decisions.

Numbers marked **official** come from `eval/real_faces.py`, through the Rust library, and are in `bundles/fast/curve.json`. Numbers marked **exploratory** come from one-off scripts on the same weights and the same LFW photos; they chose what to build and are not published claims.

## 1. Assumptions that were wrong

### "Compare only when the face is about 112 px" was not a physical limit

The rule came from the embedder's input size: SFace and ArcFace read a 112 px aligned crop, so a face under 112 px "has too little detail". Three things were wrong with that.

- The published curve itself is measured on LFW faces of about 94 px, enlarged 2x. Enlarging adds no detail. The locked cutoff has always described 94 px faces.
- The risk the rule guards is a false candidate on a stranger. Shrinking a face does not raise the false match rate. It lowers the scores of everyone, strangers and true matches alike. What rises is the miss rate, and a miss is already what a face that is "not compared" is.
- So refusing a 60 px face does not protect anyone. It only guarantees the miss.

**Official**, LFW, each photo shrunk until its face is the size shown, laid in a 1280x720 frame and read by the scan's own detector, gates, and embedder, then compared with every full-detail LFW photo, at the locked cutoff 0.63:

| Face size | Photos compared | False match rate | Cutoff this size would need | Misses, one photo against one poster |
|---|---|---|---|---|
| 48 px | 71.5% | 0.74 in a million (86 of 116 million) | 0.5783 | 30.6% |
| 64 px | 99.5% | 0.73 in a million (118 of 162 million) | 0.5773 | 29.5% |
| 80 px | 99.8% | 0.90 in a million (143 of 159 million) | 0.6203 | 31.6% |
| about 94 px, enlarged 2x (the main curve) | 96.5% | 0.75 in a million (61 of 81 million) | 0.586 | 26.5% |

The cutoff each size would need is under the locked 0.63 at every size, so 48 px holds. At 48 px about a quarter of the photos are refused as too small, because the detector's box came out a few pixels under 48; the rest behave like larger faces.

The same run found more small faces in WIDER FACE (labeled faces of 48 to 63 px: 90% found). It also compared more detections that sit on no labeled face (34 detections across 3,226 crowded images, up from 9). Each of those is one more comparison at the same false match rate, and the chance line of a scan counts them.

**Exploratory**, same photos, with sensor noise and JPEG compression added to each small face, misses at the locked cutoff: 48 px, 38% from one frame and 30% from five; 32 px, 66% and 50%; 24 px, 92% and 76%. False matches stayed at or under the full-size rate in every case. Real footage is worse than clean press photos, in misses, not in false matches.

**What changed.** A bundle's manifest may ask for a compare size under 112 px (`compare_face_px`; Fast asks for 48). The library honors it only as far down as that bundle's published curve says the locked cutoff held (`small_faces.compare_face_px`), and otherwise stays at 112. The check is in the evaluation, the pin is the curve's SHA-256, and the fallback is the old rule. Poster photos keep the full 112 px rule: a poster is the reference, and a weak reference would lower every score against it.

A small face is ranked under a large one when a track picks its five best frames, so a person who walks toward the camera is compared from their largest sharp frames.

### "Detection must shrink the frame until a 112 px face is 28 px" lost most faces in a wide shot

With the old rule a 1080p frame was searched at 640 px and a 4K frame at 960 px: a face had to be about 84 px (1080p) or 112 px (4K) in the file to be found at all. With a 48 px compare size the frame is searched at half its size in both cases (960 px and 1920 px).

YuNet's recall by face size on the detection image, **exploratory**, 100 LFW faces: 16 px, 75%; 20 px, 92%; 24 px, 97%; 28 px, 99%. The detector's stated minimum is now 24 px, and the detection size is the file's size divided by a whole number, so the shrink is an exact block average with no resampling blur.

### "The detector only takes 640x640" cost three passes on a 4K frame

The pinned YuNet file declares a fixed 640x640 input, so a wide frame was letterboxed into a square (40% of it padding) and a 4K frame was read as overlapping square tiles. The network itself is fully convolutional. `onnx_shape.rs` rewrites only the declared height and width of the one picture input, in memory, after the file's SHA-256 has been checked; every node and every weight is copied byte for byte. At load the reshaped detector and the pinned one read the same test picture, and the reshaped one is used only if their outputs agree. If they do not, or a provider refuses the shape, the scan goes back to squares and tiles.

A frame is now read once at its own shape, plus one cheap pass on the frame shrunk to 640 px for faces too large for the first pass.

### "The neural networks are the cost" was half true

On a 4-core x86 laptop CPU, more than half of a 4K scan was not the networks: a slow resize, a decoder that waited while the detector ran, landmark work on faces that were never compared, and ONNX Runtime threads spinning on cores the decoder needed. After the changes (area-average shrink shared across cores, a reader thread one frame ahead, alignment done only for the frames a track keeps, no spinning):

| File | Before | After | Smallest face found, before → after |
|---|---|---|---|
| 1080p, 30 fps | 27 ms a frame | 28 ms a frame | 84 px → 48 px |
| 4K, 30 fps | 115 ms a frame | 62 ms a frame | 112 px → 48 px |

Measured here on 6-second H.264 clips, start-up included. The time bought by the cheaper pipeline was spent on searching four times as many pixels. At the old detection sizes the same code runs at 18 ms (1080p) and 53 ms (4K) a frame.

### "0.63 is what one in a million costs" was mostly the test set's label mistakes

Found after the first version of this review. The pairs of "different people" that scored highest in LFW, and so set the cutoff, were largely not different people: one photograph filed under two names, and one person filed under two spellings. With the provable ones corrected ([decisions §13](decisions.md)), the cutoff is 0.558 with a narrow uncertainty range, the manifest threshold moved from 0.63 to **0.60**, and misses of one photo against one poster fell from 26.5% to 17.6%. The tables above were measured at 0.63; `bundles/fast/curve.json` has the figures at 0.60 (small faces hold at 48 px there too, with about 22% missed).

## 2. Tricks that were tried and dropped

Measured on all 174.6 million different-person LFW pairs, **exploratory**. None of these is in the code.

- **Averaging a face with its mirror image.** No gain at a matched false match rate.
- **Fusing pixels before embedding** (averaging aligned crops of one track into one sharper crop). Worse than averaging the embeddings, which the scan already does.
- **More than five frames per track.** Eight frames gave about one point over five. Not worth the time.
- **Cohort score normalization** (scoring a face against a background set and normalizing). Catastrophic with this embedder: misses rose to about 83%.
- **A cutoff per face size.** Not needed: the single locked cutoff held at every size measured.

## 3. Limits that are real

- **Old poster photos.** On the cross-age set the Fast bundle misses most true matches (see `held_out_pairs.calfw` in the curve). No geometry trick fixes this; it needs a stronger embedder, and the strong public ones are trained on data whose licenses do not allow shipping. This is the largest real limit on what a scan can find.
- **Tiny, noisy faces.** Under about 32 px the information is gone: misses pass 50% even with five frames.
- **Subgroup error rates.** LFW has no labels for them. FairFace (decisions §25) shows different people score closer together when they are children or Black, Indian, East Asian, or Southeast Asian; how much that raises false matches at the cutoff, and misses by group, are not measured.
- **Poster photos from fbi.gov** depend on where the request comes from. On 2026-12-04 the evaluation, with its honest non-browser client, downloaded the photos of all 143 kept posters from a GitHub runner, twice. The same client from a datacenter address behind a proxy got the browser challenge (HTTP 403). The app will not impersonate a browser to get past a challenge. That is a trust line, not a technical one; a person whose network is challenged gets no real posters.

## 4. What stays out, though it could be built

- **Live camera or background scanning.** Technically it is the same pipeline with a camera in front. It stays out: a person choosing one file and reading an estimate first is the difference between this tool and covert street scanning, and that difference is what the public is asked to trust.
- **Enrolling anyone who is not on a public poster.** Unchanged.
- **Lowering the cutoff for small or brief faces.** A small face gets the same cutoff and the same three-frames-or-one-second rule as any other.

## 5. Real posters are on

A full run on 2026-12-05 (workflow `measure`, run 47499695508) read the whole FBI list and measured all 862 kept posters (773 with a compared face) at the 0.60 cutoff, with posters that carry one photograph joined as one person ([decisions §19](decisions.md)). The poster-photo gate of [decisions §10](decisions.md) passed with no failures, so real posters are on again ([decisions §20](decisions.md)). The Male group passed narrowly: 0 false matches in 456,319 pairs, upper bound 8.4e-06 against the limit of 1e-05. The same run on OpenCV DNN, the Linux engine (run 47570913392, [decisions §22](decisions.md)), gave the same cutoff (0.5584) and the same gate counts, and was the shipped curve until the run on the saved poster snapshot (run 47744347527, [decisions §22](decisions.md)), which reads the same.

## 6. Not verified here

- Phones. The reshaped detector is checked at load on every device and falls back if it disagrees, but its speed under Core ML and NNAPI, and phone heat and memory at the larger detection size, are not measured. The estimate times the networks at the new detection size on the device; its decode constant was not refitted.
- The Android and Apple apps were built by CI but not run or looked at. The desktop app was built and every screen captured and read here, in light, dark, and narrow.
- The cutoff of each small-face size is one number with no interval, and the closest one sits 0.011 under the threshold (80 px). See `small_faces` in the curve.
- A photo over about 16 megapixels is detected in overlapping parts to bound memory (a 48-megapixel still peaks near 520 MB on a laptop). That path is covered by a unit test and one hand run, not by the evaluation, whose photos are small.
