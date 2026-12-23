#!/usr/bin/env python3
"""Build the OpenCV DNN the core links with its `opencv` feature (decisions §22), from pinned source.

The source is OpenCV 5.1.0 as PyPI publishes it inside opencv-python-headless
5.1.0.95's source archive: the build eval/engines measured against ONNX Runtime.
The archive is kept only when its SHA-256 is the digest PyPI publishes for it.
Only its opencv/ tree is used. OpenCV is built static, with only the modules DNN
needs, nothing downloaded while configuring, and installed to
third_party/opencv/<platform>/, where core/openworld-core/build.rs finds it.
"""

import argparse
import hashlib
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_ort import host_platform, sha256_file  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
# From PyPI (pypi.org/pypi/opencv-python-headless/5.1.0.95/json). Never typed from memory.
SOURCE = "opencv_python_headless-5.1.0.95.tar.gz"
SOURCE_URL = (
    "https://files.pythonhosted.org/packages/6b/51/33b8c7255f3bdd920d6238aa478faf1e2136d5a51f17d826c13902ca7195/" + SOURCE
)
SOURCE_SHA256 = "9002add14b121b9a0d64dcaff48e5cac69a7987efcf2847f7db075c2d3b9633b"
# The ONNX Runtime commit SOURCE's 3rdparty/mlas/README.md names for its MLAS copy. Checked at build.
MLAS_COMMIT = "62f742f1aa0c3102745ed35e3d869eaee845b9ac"
# DNN and what it needs, static, no GPU paths, no downloads, no vendor runtimes.
OPTIONS = [
    "-DCMAKE_BUILD_TYPE=Release",
    "-DBUILD_SHARED_LIBS=OFF",
    "-DCMAKE_POSITION_INDEPENDENT_CODE=ON",
    "-DBUILD_LIST=dnn",
    "-DBUILD_ZLIB=ON",
    "-DBUILD_PROTOBUF=ON",
    "-DWITH_IPP=OFF",
    "-DWITH_OPENCL=OFF",
    "-DWITH_ITT=OFF",
    "-DWITH_EIGEN=OFF",
    "-DWITH_KLEIDICV=OFF",
    "-DWITH_OPENVINO=OFF",
    "-DWITH_ONNXRUNTIME=OFF",
    # No image files are read through OpenCV.
    "-DWITH_JPEG=OFF",
    "-DWITH_PNG=OFF",
    "-DWITH_TIFF=OFF",
    "-DWITH_WEBP=OFF",
    "-DWITH_OPENJPEG=OFF",
    "-DWITH_JASPER=OFF",
    "-DWITH_OPENEXR=OFF",
    "-DWITH_AVIF=OFF",
    "-DWITH_IMGCODEC_GIF=OFF",
    "-DWITH_FFMPEG=OFF",
    "-DWITH_GTK=OFF",
    "-DOPENCV_DOWNLOAD_TRIES=0",
    "-DBUILD_TESTS=OFF",
    "-DBUILD_PERF_TESTS=OFF",
    "-DBUILD_EXAMPLES=OFF",
    "-DBUILD_opencv_apps=OFF",
    "-DBUILD_DOCS=OFF",
    "-DBUILD_JAVA=OFF",
    "-DBUILD_opencv_python3=OFF",
]


def stamp() -> str:
    return hashlib.sha256("\n".join([SOURCE_SHA256, *OPTIONS]).encode()).hexdigest()


def build(out: Path, work: Path, jobs: int) -> Path:
    if (out / "openworld-stamp").is_file() and (out / "openworld-stamp").read_text() == stamp():
        print(f"OpenCV: already built at {out}")
        return out
    work.mkdir(parents=True, exist_ok=True)
    archive = work / SOURCE
    if not archive.is_file() or sha256_file(archive) != SOURCE_SHA256:
        with urllib.request.urlopen(SOURCE_URL, timeout=600) as response, archive.open("wb") as handle:
            shutil.copyfileobj(response, handle)
        got = sha256_file(archive)
        if got != SOURCE_SHA256:
            archive.unlink()
            raise SystemExit(f"OpenCV source SHA-256 {got} is not the pin {SOURCE_SHA256}. Refusing.")
    source = work / "src"
    shutil.rmtree(source, ignore_errors=True)
    prefix = SOURCE.removesuffix(".tar.gz") + "/opencv/"
    with tarfile.open(archive) as tar:
        members = [m for m in tar.getmembers() if m.name.startswith(prefix)]
        for member in members:
            member.name = member.name[len(prefix) :]
        tar.extractall(source, members=[m for m in members if m.name], filter="data")
    if MLAS_COMMIT not in (source / "3rdparty/mlas/README.md").read_text():
        raise SystemExit(f"OpenCV's MLAS is not from ONNX Runtime {MLAS_COMMIT}. Update MLAS_COMMIT. Refusing.")
    shutil.rmtree(out, ignore_errors=True)
    build_dir = work / "build"
    shutil.rmtree(build_dir, ignore_errors=True)
    subprocess.run(["cmake", "-S", source, "-B", build_dir, "-G", "Ninja", f"-DCMAKE_INSTALL_PREFIX={out}", *OPTIONS], check=True)
    subprocess.run(["cmake", "--build", build_dir, "--parallel", str(jobs)], check=True)
    subprocess.run(["cmake", "--install", build_dir], check=True)
    (out / "openworld-stamp").write_text(stamp())
    print(f"OpenCV: built {out}")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default=str(ROOT / "third_party" / "opencv" / host_platform()))
    parser.add_argument("--work", default=str(ROOT / "third_party" / "opencv" / "work"))
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    build(Path(args.out), Path(args.work), args.jobs)


if __name__ == "__main__":
    main()
