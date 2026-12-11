"""The package is MIT-licensed, and every place that states the license agrees (TRUS-2754).

The LICENSE file, the pyproject license field, the trove classifier and the README
are read by different audiences (GitHub, PyPI, pip-licenses scanners, people), so a
change to one without the others publishes a contradictory license.
"""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - older interpreters
    tomllib = pytest.importorskip("tomli")


def _project():
    with open(ROOT / "pyproject.toml", "rb") as f:
        return tomllib.load(f)["project"]


def test_license_file_is_mit():
    text = (ROOT / "LICENSE").read_text()
    assert text.startswith("MIT License\n")
    assert "Permission is hereby granted, free of charge" in text
    assert "Copyright (c) 2026 TrustModel" in text


def test_pyproject_license_field_is_mit():
    assert _project()["license"] == {"text": "MIT"}


def test_classifiers_name_mit_and_nothing_else():
    license_classifiers = [c for c in _project()["classifiers"] if c.startswith("License ::")]
    assert license_classifiers == ["License :: OSI Approved :: MIT License"]


def test_sdist_ships_the_license_file():
    sdist = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["hatch"]["build"]["targets"]["sdist"]
    assert "/LICENSE" in sdist["include"]


def test_no_proprietary_wording_left():
    for name in ("LICENSE", "pyproject.toml", "README.md"):
        assert "proprietary license" not in (ROOT / name).read_text().lower(), name
