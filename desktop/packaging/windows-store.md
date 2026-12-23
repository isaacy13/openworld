# Microsoft Store (MSIX)

The `windows-store` workflow packages the GTK desktop app as an **MSIX** for the Microsoft
Store. The package is a full-trust (Win32 / desktop-bridge) MSIX: the same
`openworld-desktop.exe`, its DLLs, the LGPL `ffmpeg.exe`/`ffprobe.exe`, the pinned
`onnxruntime.dll` and `DirectML.dll`, the bundle catalog, and GTK's run-time data that
`windows-bundle.sh` collects (see [windows.md](windows.md)), copied under `app\` with the
layout intact. The app still finds its DLLs and its `share\`/`lib\` data next to the
executable, so nothing is remapped through a VFS folder.

**The Store signs it, we do not.** When you submit the package, the Store re-signs it to
your Store-assigned identity. There is no code-signing certificate in this repo and the
workflow adds no signing step. A checksum shipped beside a binary is not the check
(`docs/decisions.md`); for the Store, the signature the Store applies is.

## Files

- `windows-store/AppxManifest.xml` — the package manifest, with the identity Partner Center assigned.
- `windows-store/msix-layout.sh` — stages a `makeappx`-ready root from the bundle folder.
- `windows-store/Assets/README.md` — the four logos the manifest needs, committed beside it, and their sizes.
- `.github/workflows/windows-store.yml` — builds, bundles, lays out, packs, validates.

## Identity and icons

### 1. Store identity (from Partner Center)

The name is reserved in Partner Center (2026-12-23), and `windows-store/AppxManifest.xml` has
the three values from its **Product → Product identity** page:

| Partner Center                          | AppxManifest.xml                         |
| --------------------------------------- | ---------------------------------------- |
| Package/Identity/Name                   | `<Identity Name="...">`                  |
| Package/Identity/Publisher              | `<Identity Publisher="CN=...">`          |
| Package/Properties/PublisherDisplayName | `<Properties><PublisherDisplayName>`     |

- The `Publisher` is a `CN=...` string containing your Store publisher hash. **Do not
  invent it** — the uploaded package's Identity must match exactly what Partner Center
  assigned, or the Store rejects it.
- `Version` stays `N.N.N.0`: the Store reserves the fourth part (revision), so leave it `0`
  and bump the first three for each submission.
- `ProcessorArchitecture` is `x64` (the only build target).

### 2. Icons

The four PNGs in `windows-store/Assets/` are exported from
`desktop/packaging/app.openworld.OpenWorld.svg` (sizes in the README there). Partner Center
also asks for listing screenshots and a store listing icon uploaded directly; those are not
part of the package.

## What CI does (`windows-store.yml`, `windows-latest`)

1. Builds the desktop app with MSYS2 UCRT64 GTK and rustup's pinned
   `1.97.0-x86_64-pc-windows-gnu`, the same toolchain as `ci.yml`'s `desktop-windows` job
   (plus `ntldd`, which the bundle script needs).
2. Fetches the pinned ONNX Runtime (`scripts/fetch_ort.py windows-x86_64-directml`, the DirectML build).
3. Builds the LGPL-only, decode-only FFmpeg (`desktop/packaging/windows-ffmpeg.sh`, cached),
   runs `desktop/packaging/windows-bundle.sh dist` to assemble the runnable folder, and checks
   that the folder's FFmpeg reports the LGPL, loads no MSYS2 library, and decodes a test movie
   as the core does.
4. Runs `windows-store/msix-layout.sh dist msix-root`, which fails if a logo is missing.
5. Checks the manifest is well-formed and every file it references is present.
6. Runs `makeappx pack` (which validates `AppxManifest.xml` against the package schema and
   fails on any missing referenced file) and round-trips it with `makeappx unpack`.
7. Runs the Windows App Certification Kit if it is installed on the runner (best effort,
   non-gating — WACK's full checks need an elevated, installed package), and prints its result
   with the reason for each finding (see below).
8. Uploads the unsigned `.msix` as the `openworld-msix-unsigned` artifact.

## Checker findings

**Blocked executables: FAIL, expected.** The test is
[optional](https://learn.microsoft.com/en-us/windows/uwp/debug-test-perf/windows-desktop-bridge-app-tests):
Microsoft does not use it to evaluate an app for the Store. It lists every file that can start
a program, and every file whose bytes contain a name such as `reg`, `cdb`, or `cmd`, even by
chance (it lists two animated cursors). The app starts only the `ffmpeg.exe` and `ffprobe.exe`
in its own package, which Microsoft says to ignore, and opens poster links in the browser. The
`cmd.exe` in it is from Rust's standard library, which uses it only to run batch files, and the
app runs none.

**DPIAwarenessValidation: expected to pass.** The checker's report marks this test as not
optional. `desktop/src/main.rs` declares system DPI awareness, which is what GTK 4.24 uses. Do
not switch to per-monitor to satisfy it while the package has GTK 4.24: GTK then stops
enlarging text at 125% and 150% scaling. GTK 4.25 fixes that and makes per-monitor its default,
which the declaration overrides, so change it to per-monitor when MSYS2 moves to 4.25 or later.

## Submitting

1. Take the `.msix` from the workflow's run on `main` at the reviewed commit, never from a
   work branch or a pull request, or build it locally:

   ```sh
   # in an MSYS2 UCRT64 shell, from the repo root
   desktop/packaging/windows-ffmpeg.sh
   desktop/packaging/windows-bundle.sh dist
   desktop/packaging/windows-store/msix-layout.sh dist msix-root
   # then, from a normal Windows shell with the Windows SDK:
   makeappx pack /o /d msix-root /p openworld.msix
   ```

2. Read the checker's result in that run's log. The step never fails the job, so look for
   `WACK overall result: PASS` and no finding but Blocked executables.
3. Upload `openworld.msix` in the Partner Center submission (**Packages**). Do not sign it
   first; the Store signs it on acceptance.
4. Complete the store listing (description, screenshots, age rating, privacy — the scan is
   on-device and makes no network request; "Update posters" is the only networked action;
   Microsoft's DirectML may report its own use to Microsoft, as the Privacy Policy's section 4
   says).
