# Packaging the desktop app

## Linux: Flatpak

`app.openworld.OpenWorld.json` builds the app on the GNOME 46 runtime, with:

- FFmpeg built from its tagged source as a module, because the core runs the `ffmpeg` and `ffprobe` programs. The freedesktop `ffmpeg-full` extension ships only libraries, not those programs. The module turns off autodetected external libraries, so it decodes with FFmpeg's own decoders (no AV1 without dav1d).
- OpenCV DNN, the Linux engine ([decisions §22](../../docs/decisions.md)), built from the same source archive `scripts/build_opencv.py` pins, checked by that SHA-256 (`scripts/test_build_opencv.py` checks that this manifest and the script agree). The script builds it static inside the app module and the app is built with `--features opencv`, so no ONNX Runtime is installed.
- The bundle manifests (and curves) beside the program in `/app/bin/bundles`. Weights are fetched with `scripts/fetch_weights.py`, never committed.

Cargo runs offline inside flatpak-builder, so the crates are listed first:

```sh
python3 flatpak-cargo-generator.py desktop/Cargo.lock -o desktop/packaging/cargo-sources.json
flatpak-builder --user --install --force-clean build-dir desktop/packaging/app.openworld.OpenWorld.json
flatpak run app.openworld.OpenWorld
```

`flatpak-cargo-generator.py` is in `flatpak/flatpak-builder-tools`. The generated file is not committed. The `dir` source is for local builds; a Flathub build names a tagged commit of this repository instead. The `rust-stable` extension for the GNOME 46 runtime (freedesktop 23.08) may be older than the Rust that `gtk4` 0.11 needs (1.92); a newer GNOME runtime fixes that.

Results and the poster pack live in the sandbox's data folder (`~/.var/app/app.openworld.OpenWorld/data/openworld`). `--share=network` is for Update posters only: the scan library fetches the FBI list and poster photos itself, and a scan makes no request.

## Windows

See `windows.md`.
