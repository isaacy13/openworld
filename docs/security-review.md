# Security review by Claude, 2026-12-22

The review found two serious problems, five moderate and seven minor. The worst pattern was a scan that says “complete” when part of the file was never read. Eleven are now fixed, one is partly fixed and two are left as known limits. The fixes are in commit aea691b, and the automatic builds and tests of the core and the phone, Mac, Windows and Linux apps pass with them. No way to steal data or send a photo off the device was found.

**This is not an independent audit.** Claude wrote most of this code, did this review and wrote the fixes. The code first reviewed is commit 7848ee3 of the public repository.

## Status after the fixes

The files that triggered each problem were scanned again on the fixed code, on Linux, with FFmpeg 6.1.1 and with 7.1.6.

| # | Status | Result now |
| --- | --- | --- |
| 1 | Fixed | Stray bytes no longer hide frames. A cut-short WebP, GIF, PNG or JPEG ends as incomplete, on phones too. |
| 2 | Fixed; Linux app not built yet | The Windows package was built with FFmpeg 7.1.6 and decodes video. The Linux package is set to 7.1.6 but has not been built with it. Only formats that OpenWorld reads can be opened. |
| 3 | Fixed, with a limit | The damaged video ended as incomplete in 40 of 40 scans. In 2 of 12 other damaged videos, FFmpeg reported no damage and the scan still said complete. |
| 4 | Fixed | A smaller later picture is scanned without distortion. A larger one ends the scan as incomplete. |
| 5 | Fixed | The clip is found and scanned despite the extra bytes. |
| 6 | Fixed | The report says that another video track was not scanned. |
| 7 | Fixed | All playlist types are refused. |
| 8 | Fixed | The test picture now peaks at 0.55 GB instead of 3.0 GB. |
| 9 | Known limit | The picture reader gives no sign of this damage, so OpenWorld cannot report it. |
| 10 | Fixed | A crash in the core always makes the scan incomplete. |
| 11 | Fixed, not run yet | The packages are installed after the signing key is removed. |
| 12 | Fixed, not run yet | The installer is a fixed version, checked against the publisher’s checksum. |
| 13 | Known limit | This affects only the command line, and an attacker would already need access to the computer. |
| 14 | Partly fixed | Leftover clips are deleted at startup after two days. The data-flow page and Privacy Policy still need a sentence about them, which belongs in the legal review. |

The `rustix` package is updated to 1.1.6. The first repeat scan showed that the first fix for finding 4 could shrink a face too small to find, so that fix was changed.

Findings 1, 3, 4, 5, 6, 7 and 10 have automatic tests, and the core’s tests pass. A new round of about 4.4 million altered files over six minutes caused no crash. Reading videos with one thread is slower: a 10-second full-HD clip took 1.7 seconds instead of 1.0.

The rest of this page describes the code as it was before the fixes.

## Findings

“Reproduced” means a file was built that triggers the problem, and the result was observed. “By reading” means the code or a published list shows it, but it was not triggered.

| # | Severity | Problem | Affects | Evidence |
| --- | --- | --- | --- | --- |
| 1 | High | A cut-short or altered animated picture is scanned for one frame, or part of one, and called complete | Linux, Windows, command line | Reproduced |
| 2 | High | The apps ship FFmpeg 7.1.1, which lacks published security fixes | Linux and Windows apps | By reading |
| 3 | Medium | A damaged video is sometimes called complete | Linux, Windows, command line | Reproduced |
| 4 | Medium | A video that changes shape partway is squashed, and matches in the later part are missed | Linux, Windows, command line | Reproduced |
| 5 | Medium | A motion photo with extra bytes at the end loses its video clip without a warning | All | Reproduced on Linux |
| 6 | Medium | Only one video track is scanned, and the report does not say others exist | All | Reproduced on Linux |
| 7 | Medium | A file posing as a video can make FFmpeg read other files on the computer | Linux, Windows, command line | Reproduced |
| 8 | Low | A 3 MB picture can use 3 GB of memory | Linux, Windows, command line | Reproduced |
| 9 | Low | A damaged JPEG that is not cut short is called complete | Linux, Windows, command line | Reproduced |
| 10 | Low | An internal crash on an Android photo could be reported as complete | Android | By reading |
| 11 | Low | The Mac release step installs unverified Python packages while the signing key is unlocked | Release process | By reading |
| 12 | Low | The Windows test machine runs a downloaded installer without checking it | Build process | By reading |
| 13 | Low | FFmpeg is found by name and not checked, unlike ONNX Runtime | Command line | By reading |
| 14 | Low | A temporary copy of a motion photo’s clip stays behind if the program is killed, and the data-flow page does not mention it | Linux, Windows, command line | By reading |

## Serious problems

### 1. Unread animated pictures are called complete

A three-frame WebP with a demo face in its last frame was scanned correctly. With 16 stray bytes added to the end, or 60 bytes cut off, only the first frame was read. The report still said complete, with no faces. A GIF cut in half behaved similarly: its missing part hid the face, and the scan was called complete.

**Cause:** the WebP reader gives up on an unexpected ending, and the program then treats the file as a still photo (`webp_chunks` in `decode.rs`).

**Fix:** treat a WebP that cannot be fully listed as unreadable or incomplete, and check that a GIF has its end marker.

### 2. The bundled FFmpeg is missing security fixes

FFmpeg is the program that opens untrusted videos. Version 7.1.2 fixed six numbered vulnerabilities that 7.1.1 still has, according to [FFmpeg’s security page](https://ffmpeg.org/security.html). One of them, CVE-2025-59733, is a memory error in reading OpenEXR pictures. FFmpeg’s [download page](https://ffmpeg.org/download.html) now offers 7.1.6.

No attack was tried. Building without network access and the Linux app’s sandbox both limit the damage.

**Fix:** move both builds to 7.1.6, and turn off every format OpenWorld does not need. That also closes finding 7.

## Moderate problems

### 3. A damaged video gives different answers

One video with 30 damaged bytes was decoded repeatedly. FFmpeg usually stopped at the damage after 9 of 32 frames, and the scan correctly said incomplete. In 5 of 30 full scans it carried on past the damage and the scan said complete.

**Fix:** `-threads 1` made FFmpeg stop at the damage in 25 of 25 runs. It would slow decoding, so the cost needs measuring first.

### 4. Videos that change shape

A video that switched from upright to sideways had its later frames squashed. A demo match in that part was missed, while the same match was found when the shape stayed the same. The effect on real faces was not measured.

**Fix:** when a frame’s size differs from the first, resize it without distortion or mark the scan incomplete.

### 5. Motion photos with extra bytes

Adding 32 bytes to the end of a motion photo made the program ignore the clip, and a match in the clip was missed. The code does this on purpose, for photos whose clip was removed. It cannot tell the two cases apart.

**Fix:** when a photo claims a clip that cannot be found, say so in the report.

### 6. Videos with more than one picture track

A match in the second track was missed and the report said complete. The project’s documents do not mention this limit.

**Fix:** add a line to the report when other video tracks exist.

### 7. Files that point to other files

FFmpeg accepts playlist files that name other files to open. A small file named like a video made the scan read a different video beside it. A playlist ending in `.m3u8` reached any folder. A third type, DASH, also reached any folder, but the FFmpeg builds in the apps probably cannot read DASH.

What was read stayed on the computer. On Windows, a playlist could name a file on another machine, which may cause a network connection during a scan. That was not tested.

**Fix:** give FFmpeg a list of allowed formats. In a test, `-format_whitelist` blocked all three types and still opened normal MP4 and MKV files.

## Minor problems

- **8. Memory:** the color profile inside a PNG is unpacked without a limit. The test scan peaked at 3.0 GB.
- **9. Damaged JPEG:** 400 overwritten bytes left the picture readable but wrong, with no warning.
- **10. Android crash:** the photo reader ignores the core’s “stopped” answer and reports a clean finish. No way to cause such a crash was found.
- **11. Mac release:** `release.yml` installs PyTorch and other packages by version, without checksums, before the signing keychain is deleted. Move that step to a job without the key.
- **12. Windows runner:** `windows-curves.yml` and `directml.yml` download `rustup-init.exe` over HTTPS and run it. Compare it with the publisher’s checksum.
- **13. FFmpeg lookup:** someone who can place a program on the search path can replace it. They would already have access to the computer.
- **14. Temporary clips:** add them to the startup cleanup and to `data-flow.md`.

The desktop app also uses `rustix` 1.1.5, which has an [advisory](https://rustsec.org/advisories/RUSTSEC-2026-0486.html) fixed in 1.1.6. Whether the app reaches the affected functions was not checked. The other Rust packages, 126 in the core and 168 in the desktop app, had no known advisories.

## What held up

- **Memory safety:** about 2.1 million altered files over four minutes caused no crash or memory error in the reader. One 2 KB WebP asked for 2.4 GB of memory, but almost none of it was used.
- **Network:** poster updates contact only the FBI and the saved photo copy, check certificates, and refuse redirects elsewhere.
- **Models and posters:** the core checks fingerprints of model files and poster photos before use.
- **Apps and core:** size checks on pictures passed between the phone apps and the core were correct.
- **Phones:** backups are off, only shared photos and videos are accepted, and only fbi.gov pages open.
- **Build:** outside build tools are pinned, and pull requests never run on the owner’s machines.

## What was not covered

- **Phone, Mac and Windows apps were read, not run.** Cut-short WebP, PNG and GIF files should be tested on iPhone and Android.
- **Fuzzing was short.** A thorough run takes days, and FFmpeg itself was not fuzzed.
- **Real faces were not used.** Match tests used the built-in demo markers.
- **Face-matching accuracy and fairness** are outside this review. No independent computer-vision review was done.
- **Android packages** were not checked for known vulnerabilities.

## What is left

1. Add a sentence about temporary clips to the Privacy Policy and the data-flow page (finding 14).
2. Build the Linux package with FFmpeg 7.1.6 (finding 2), and run the release and Windows runner steps that changed (findings 11 and 12).
