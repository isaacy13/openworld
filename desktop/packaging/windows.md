# Windows build

CI's `desktop-windows` job builds the app on `windows-latest` with MSYS2 UCRT64 GTK and rustup's pinned `1.97.0-x86_64-pc-windows-gnu`, and runs `cargo test` (the view-model tests and the window smoke test). The bundle script below is not run in CI yet.

The app is the same Rust crate. GTK 4 and libadwaita come from MSYS2, FFmpeg runs as `ffmpeg.exe` / `ffprobe.exe` beside the program, and ONNX Runtime is `onnxruntime.dll` beside the program (the core looks there first, see `core/openworld-core/src/runtime.rs`).

## Build (MSYS2 UCRT64 shell)

```sh
pacman -S --needed git python \
  mingw-w64-ucrt-x86_64-toolchain mingw-w64-ucrt-x86_64-pkgconf \
  mingw-w64-ucrt-x86_64-rust \
  mingw-w64-ucrt-x86_64-gtk4 mingw-w64-ucrt-x86_64-libadwaita \
  mingw-w64-ucrt-x86_64-ffmpeg mingw-w64-ucrt-x86_64-ntldd
cargo build --release --manifest-path desktop/Cargo.toml
python scripts/fetch_ort.py windows-x86_64-directml
```

`fetch_ort.py` keeps the wheel only when its SHA-256 matches its pin in `core/openworld-core/onnxruntime.pins`, checks each file it takes out against its own pin, and writes `third_party/onnxruntime/windows-x86_64-directml/`: `onnxruntime.dll`, `DirectML.dll`, and their licenses. A Windows build of the CLI, the desktop app, or the evaluation always uses this DirectML build (picked by target, decisions §22). The core refuses any `onnxruntime.dll` whose SHA-256 is not that pin, so do not re-sign or replace it.

The MSYS2 `rust` package builds for `x86_64-pc-windows-gnu`, which links against the UCRT64 GTK. A rustup toolchain works too with `rustup default stable-x86_64-pc-windows-gnu` and the UCRT64 `bin` folder first on `PATH`.

## Bundle

`desktop/packaging/windows-bundle.sh dist` (run in the same shell) collects a folder that runs on a machine without MSYS2:

- `openworld-desktop.exe` and every DLL it loads from `/ucrt64/bin` (found with `ntldd -R`)
- `onnxruntime.dll`, `onnxruntime_providers_shared.dll` and `DirectML.dll` from `fetch_ort.py`
- `ffmpeg.exe`, `ffprobe.exe` and their DLLs
- `bundles/` with each bundle's `manifest.toml` (and `curve.json` when there is one). Weights are fetched with `scripts/fetch_weights.py`, never committed.
- `share/glib-2.0/schemas` (compiled), `share/icons/Adwaita` and `share/icons/hicolor`, and `lib/gdk-pixbuf-2.0` with its `loaders.cache`

Results and the demo posters go to `%LOCALAPPDATA%\openworld`. Temporary copies of files with no local path go to `%TEMP%\openworld-import-<pid>` and are removed on the next launch after two days.

## Release

There is no release yet. When there is one, its checksum comes from that GitHub release, not from a file shipped beside the program.
