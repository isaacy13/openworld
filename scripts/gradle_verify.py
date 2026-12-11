#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check a freshly generated Gradle verification file against the committed one.

    python3 scripts/gradle_verify.py COMMITTED GENERATED

They agree when the configuration is the same, every artifact the build resolved is
committed, and every hash it resolved is one the committed file trusts (its `sha256` value or an
`also-trust` beside it). `also-trust` exists for one case: the Gradle plugin portal
serves its own copy of some plugin markers, with different bytes from Maven Central's,
and a runner uses the portal when Maven Central does not answer. Both copies are listed,
each by its full hash; nothing is trusted by name alone.
"""
import sys
import xml.etree.ElementTree as ET

NS = "{https://schema.gradle.org/dependency-verification}"


def read(path: str) -> tuple[str, dict[tuple[str, str, str, str], set[str]]]:
    root = ET.parse(path).getroot()
    config = root.find(f"{NS}configuration")
    canon = ET.tostring(config, encoding="unicode") if config is not None else ""
    canon = "".join(line.strip() for line in canon.splitlines())
    artifacts = {}
    for component in root.iter(f"{NS}component"):
        for artifact in component.findall(f"{NS}artifact"):
            key = (component.get("group"), component.get("name"), component.get("version"), artifact.get("name"))
            trusted = set()
            for sha in artifact.findall(f"{NS}sha256"):
                trusted.add(sha.get("value"))
                trusted.update(also.get("value") for also in sha.findall(f"{NS}also-trust"))
            artifacts[key] = trusted
    return canon, artifacts


def problems(committed: str, generated: str) -> list[str]:
    config_c, want = read(committed)
    config_g, got = read(generated)
    found = []
    if config_c != config_g:
        found.append("the <configuration> differs")
    for key in sorted(set(got) - set(want)):
        found.append(f"not committed: {':'.join(key)} {sorted(got[key])}")
    for key in sorted(set(want) & set(got)):
        extra = got[key] - want[key]
        if extra:
            found.append(f"untrusted hash for {':'.join(key)}: {sorted(extra)}")
    return found


def unused(committed: str, generated: str) -> list[str]:
    """Pins the build did not report. With a warm Gradle cache, Gradle reuses its parsed
    copy of some BOM metadata and does not hash the file again, so these can be in use.
    A pin for a file nobody reads lets nothing in, so this is a note, not a failure."""
    return [":".join(key) for key in sorted(set(read(committed)[1]) - set(read(generated)[1]))]


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    for key in unused(argv[1], argv[2]):
        print(f"note: committed, not reported by this build (cached metadata, or no longer used): {key}")
    found = problems(argv[1], argv[2])
    for line in found:
        print(line)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
