#!/usr/bin/env python3
"""Check that a dist/ directory holds exactly the files TestPyPI serves for a version.

Usage: verify_testpypi_digests.py VERSION DIST_DIR

TRUS-2639. Used twice:
- release.yml, integration-test: what TestPyPI serves (and the integration test
  installs) must be byte-identical to what this run built. With skip-existing,
  a re-run keeps an earlier upload, so a rebuild that differs would otherwise
  be released untested.
- publish-production.yml, verify-assets: the files publish-prod uploads to PyPI
  must be the ones that were tested on TestPyPI, not a fresh build.

Tests: verify_testpypi_digests_test.py (run in CI by ci.yml, release-workflow-selftest).

Fails closed: an unreachable TestPyPI, a missing or extra file, or any sha256
mismatch exits non-zero. Standard library only.
"""

import hashlib
import json
import re
import sys
import urllib.request
from pathlib import Path

PROJECT = "trustmodel"
# Used with fullmatch: with match(), "$" also accepts a trailing newline.
VERSION_RE = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")


def testpypi_digests(version: str) -> dict:
    url = f"https://test.pypi.org/pypi/{PROJECT}/{version}/json"
    with urllib.request.urlopen(url, timeout=30) as resp:
        data = json.load(resp)
    return {f["filename"]: f["digests"]["sha256"] for f in data["urls"]}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main(argv: list) -> int:
    if len(argv) != 3:
        print(f"usage: {argv[0]} VERSION DIST_DIR", file=sys.stderr)
        return 2
    version, dist = argv[1], Path(argv[2])
    if not VERSION_RE.fullmatch(version):
        print(f"::error::version must be X.Y.Z, got {version!r}")
        return 2

    try:
        expected = testpypi_digests(version)
    except Exception as e:  # fail closed: no listing means nothing was verified
        print(f"::error::could not read TestPyPI's file list for {PROJECT} {version}: {e}")
        return 1
    if not expected:
        print(f"::error::TestPyPI lists no files for {PROJECT} {version}")
        return 1

    local = {p.name: p for p in sorted(dist.iterdir()) if p.is_file()} if dist.is_dir() else {}
    failed = False
    for name in sorted(set(expected) | set(local)):
        if name not in local:
            print(f"  MISSING  {name}: on TestPyPI, not in {dist}/")
            failed = True
        elif name not in expected:
            print(f"  EXTRA    {name}: in {dist}/, not on TestPyPI")
            failed = True
        elif sha256(local[name]) != expected[name]:
            print(f"  DIFFERS  {name}: sha256 {sha256(local[name])} != TestPyPI {expected[name]}")
            failed = True
        else:
            print(f"  ok       {name}  sha256 {expected[name]}")

    if failed:
        print(f"::error::{dist}/ does not match the files TestPyPI serves for {PROJECT} {version}")
        return 1
    print(f"{dist}/ matches TestPyPI for {PROJECT} {version}.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
