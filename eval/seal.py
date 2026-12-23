#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Encrypt a device's vectors for the trip between two jobs. Anyone signed in to GitHub can
download a public repository's artifacts, and vectors are face templates.

    seal.py check          the key is there and usable (run before hours of work)
    seal.py seal DIR FILE  DIR's files, compressed and encrypted, into FILE
    seal.py open FILE DIR  back again; refuses a changed file or another key

The key is the repository secret VECTORS_KEY, made once by `Fernet.generate_key()`.
"""

import io
import os
import sys
import tarfile
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken


def fernet():
    try:
        return Fernet(os.environ.get("VECTORS_KEY", ""))
    except ValueError:
        raise SystemExit("VECTORS_KEY is missing or is not a Fernet key. Refusing.") from None


def seal(folder: Path, file: Path):
    body = io.BytesIO()
    with tarfile.open(fileobj=body, mode="w:gz") as tar:
        for path in sorted(folder.iterdir()):
            tar.add(path, arcname=path.name)
    file.write_bytes(fernet().encrypt(body.getvalue()))


def unseal(file: Path, folder: Path):
    try:
        body = fernet().decrypt(file.read_bytes())
    except InvalidToken:
        raise SystemExit(f"{file} was changed, or was sealed with another key. Refusing.") from None
    with tarfile.open(fileobj=io.BytesIO(body), mode="r:gz") as tar:
        tar.extractall(folder, filter="data")


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["check"]:
            fernet()
        case ["seal", folder, file]:
            seal(Path(folder), Path(file))
        case ["open", file, folder]:
            unseal(Path(file), Path(folder))
        case _:
            raise SystemExit(__doc__)
