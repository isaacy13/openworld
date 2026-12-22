# Release gates

Two lists. The fixture CLI can still be written first: synthetic or consented media, a placeholder threshold, and no live FBI faces. v0 is not done without the measured curve. A public app that matches real posters waits on the second list.

What the curve has to contain: [validation](validation.md). The reviewer checklist — what a release ships, how to check a binary, and what an eval may claim — is in [trust](trust.md). Product locks: [project context](project-context.md).

## Must exist for v0

### Measured FMR/FNMR

False-match and false-non-match rates, with counts and a threshold curve, plus detection recall at the 64 px rule, and the miss rate for a ~1 s appearance under both `complete` and `measured` (5 Hz).

v0 includes this eval. The cosine value in the bundle starts as a placeholder so the pipeline can be tested. That run is not the accuracy claim. Real poster matching stays off until the measured curve replaces the placeholder. A candidate is still not an identification. One public clip is not this measurement.

## Open before the first public release (2026-12-05)

The concrete list, kept current. Each item links to where it is explained. A release waits on every box.

- [x] **A Fast curve that passes the poster-photo gate on every kept poster.** Passed on 2026-12-05, run 47499695508 ([decisions §20](decisions.md)); the Male group passed narrowly. Passed again on OpenCV DNN, the Linux engine, run 47570913392 ([decisions §22](decisions.md)), which is now the shipped curve.
- [x] **The saved photo copy turned back on** ([decisions §20](decisions.md)). It runs on a schedule only from the default branch.
- [x] **The `apple` CI job green.** It failed building ONNX Runtime for macOS. Apple builds now run Core ML instead ([decisions §22](decisions.md)), and it passes on Core ML (ci run 47906160316, 2026-12-07): the iPhone app for the simulator, and the Mac app, kit, and decoder tests on the linked core.
- [ ] **The work merged to the default branch.** Scheduled jobs, the photo copy's included, run only there.
- [ ] **A curve for each other platform's paths, or Not measured yet there.** Apple's Macs have both curves on Core ML, and Windows both on the DirectML build of ONNX Runtime it ships, DirectML for NVIDIA cards and the CPU (2026-12-07; iPhones, iPads, and AMD and Intel cards not measured yet). Shipping DirectML.dll waits on counsel ([legal-review §9](legal-review.md#9-open-source-licensing-and-model-provenance)). Android still runs ONNX Runtime without a curve, so it reads Not measured yet; it moves to its own engine with its own curves when a phone is on a runner ([decisions §22](decisions.md)). The owner has no Android phone and plans none (2026-12-07).
- [ ] **Legal review** (below), including counsel on republishing the poster photos ([decisions §15](decisions.md)) and on whether GitHub seeing a device's address keeps the store answers at "data not collected" ([store listing](store-listing.md)).
- [ ] **Phone thermals** measured on named phones (below).
- [ ] **Error rates by age, sex, and skin tone** beyond the sex and race words on the posters ([decisions, still open](decisions.md)). FairFace measured part of it (decisions §25): children and some races score closer together, so false matches are more likely for them; the rate at the cutoff and misses by group need a set with identities.
- [ ] **Signed binaries**: the owner's signing keys set as repository secrets (below).
- [ ] **Security review** published (below).

## Still blocks a public app

### Legal review

A review of the product for each jurisdiction and each source, including a data-protection impact assessment where the law requires one.

It blocks a public app because comparing a face to a real poster is a biometric check on an identifiable person. Shipping that before the review can break privacy law or a source’s terms.

The fixture harness does not call `api.fbi.gov` and does not load real missing or wanted faces. Source clearance still has to allow **Update posters** before real records are on.

### Phone thermals

Heat, speed, and memory measured on named phones. A laptop run is not that measurement.

It blocks a public app because the phone is the audience. A build that throttles, stalls, or calls a hot pass `complete` would misstate what was scanned.

The first code is the laptop CLI on fixtures. Long video belongs on the laptop. Phone thermals are proof for the phone build.

### Signed binaries

Signed release binaries, checksums, a software bill of materials, and provenance. How to check them is in [trust](trust.md).

It blocks a public app because the install people download has to be the build that matches the tagged source and the hashed models.

The harness is a local developer CLI on fixtures. It is not a published install.

### Security review

Claude's security review, published with its scope, date, and findings and labeled as not independent ([decisions §26](decisions.md)), and an independent computer-vision review — or a plain statement that the vision review was not done.

It blocks a public app because publishing the source is not a review of the threat model or the error rates.

The harness is not a public release and does not match real posters.

Usability is the same kind of gate: on-device and an empty result are not proof, and the screen does not nudge anyone to approach. The wording lives in [trust](trust.md).
