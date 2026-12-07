"""requirements.lock agrees with the range files, and the image installs it.

The Dockerfile installs only the lock, so a package added to a requirements
file and not to the lock would simply never reach the image. This is the check
that makes that a red test instead of an ImportError in production.
"""

from __future__ import annotations

import pathlib
import re

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version

ROOT = pathlib.Path(__file__).resolve().parents[1]
RANGE_FILES = ["requirements.txt", "apps/dining/requirements.txt", "apps/kitchen/requirements.txt",
               "apps/city/requirements.txt", "apps/career/requirements.txt"]
# What the lock is resolved for: the image (Dockerfile `FROM python:3.15-slim`).
IMAGE_ENV = {"python_version": "3.15", "python_full_version": "3.15.2", "sys_platform": "linux",
             "platform_system": "Linux", "platform_machine": "x86_64", "os_name": "posix",
             "implementation_name": "cpython", "platform_python_implementation": "CPython"}


def _locked():
    pins = {}
    text = (ROOT / "requirements.lock").read_text()
    for line in text.splitlines():
        match = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([^ \\;]+)", line)
        if match:
            pins[canonicalize_name(match.group(1))] = Version(match.group(2))
    return pins, text


def _ranges():
    for name in RANGE_FILES:
        for raw in (ROOT / name).read_text().splitlines():
            line = raw.split("#", 1)[0].strip()
            if line and not line.startswith("-"):
                yield name, Requirement(line)


def test_every_requirement_is_pinned_within_its_range():
    pins, _ = _locked()
    problems = []
    for source, requirement in _ranges():
        if requirement.marker is not None and not requirement.marker.evaluate(IMAGE_ENV):
            continue
        version = pins.get(canonicalize_name(requirement.name))
        if version is None:
            problems.append("{} ({}) is not in requirements.lock".format(requirement.name, source))
        elif not requirement.specifier.contains(version, prereleases=True):
            problems.append("{}=={} is outside {}{} ({})".format(
                requirement.name, version, requirement.name, requirement.specifier, source))
    assert not problems, "regenerate with scripts/lock-requirements.sh: " + "; ".join(problems)


def test_every_pin_has_a_hash():
    _, text = _locked()
    blocks = re.split(r"\n(?=[A-Za-z0-9])", text)
    unhashed = [b.split("==")[0] for b in blocks
                if re.match(r"^[A-Za-z0-9]", b) and "--hash=sha256:" not in b]
    assert not unhashed


def test_the_image_installs_the_lock_with_hashes():
    dockerfile = (ROOT / "Dockerfile").read_text()
    assert "COPY requirements.lock" in dockerfile
    assert re.search(r"pip install [^\n]*--require-hashes -r requirements\.lock", dockerfile)
