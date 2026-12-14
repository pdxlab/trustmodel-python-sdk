"""The package is MIT-licensed, and every place that states the license agrees (TRUS-2754).

The LICENSE file, the pyproject license field, the trove classifier and the README
are read by different audiences (GitHub, PyPI, pip-licenses scanners, people), so a
change to one without the others publishes a contradictory license.

3.10.0 and earlier shipped under the proprietary license, so the first MIT build
must carry a new version number, named in the CHANGELOG.
"""

import configparser
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FIRST_MIT_RELEASE = "3.10.1"

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - older interpreters
    tomllib = pytest.importorskip("tomli")


def _pyproject():
    with open(ROOT / "pyproject.toml", "rb") as f:
        return tomllib.load(f)


def _project():
    return _pyproject()["project"]


def _version_tuple(version):
    return tuple(int(part) for part in version.split("."))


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
    sdist = _pyproject()["tool"]["hatch"]["build"]["targets"]["sdist"]
    assert "/LICENSE" in sdist["include"]


def test_no_proprietary_wording_left():
    for name in ("LICENSE", "pyproject.toml", "README.md"):
        assert "proprietary license" not in (ROOT / name).read_text().lower(), name


def test_mit_build_is_not_a_published_proprietary_version():
    # 3.10.0 is on PyPI under the proprietary license; an MIT build must not reuse it.
    version = _project()["version"]
    assert _version_tuple(version) >= _version_tuple(FIRST_MIT_RELEASE)


def test_version_files_agree():
    cfg = configparser.ConfigParser()
    cfg.read(ROOT / ".bumpversion.cfg")
    assert cfg["bumpversion"]["current_version"] == _project()["version"]


def test_changelog_names_the_first_mit_release():
    changelog = (ROOT / "CHANGELOG.md").read_text()
    section = re.search(
        rf"^## \[{re.escape(FIRST_MIT_RELEASE)}\].*?(?=^## \[)", changelog, re.M | re.S
    )
    assert section, f"CHANGELOG.md has no ## [{FIRST_MIT_RELEASE}] section"
    assert "MIT" in section.group(0)
