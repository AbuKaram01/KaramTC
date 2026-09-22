# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The script that CI runs inside a container of each distribution to install a package and check it (and the CI job
that runs it) must agree with what the packages really install and with what the program needs."""

import re
import subprocess
from pathlib import Path

from packaging_support import needs_bash

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "packaging" / "check-installed.sh"
BUILD = ROOT / "packaging" / "build.sh"
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"

# The name a pip package is imported by, where it is not the name of the package.
IMPORT_NAMES = {"faster-whisper": "faster_whisper"}


@needs_bash
def test_the_script_is_valid_bash():
    done = subprocess.run(["bash", "-n", str(SCRIPT)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


@needs_bash
def test_the_script_refuses_to_run_without_a_package_instead_of_touching_the_machine():
    done = subprocess.run(["bash", str(SCRIPT), "deb", "/there/is/no/such.deb"], capture_output=True, text=True)
    assert done.returncode == 2
    assert "no package" in done.stderr
    done = subprocess.run(["bash", str(SCRIPT), "zip", "x"], capture_output=True, text=True)
    assert done.returncode == 2 and "Usage" in done.stderr


def test_every_file_the_script_expects_is_one_the_packages_install():
    script = SCRIPT.read_text(encoding="utf-8")
    build = BUILD.read_text(encoding="utf-8")
    for path in re.findall(r"/opt/textrium/[\w/]+\.py", script):
        assert (ROOT / "src" / path.removeprefix("/opt/textrium/")).is_file(), path   # copied from src/ by build.sh
    for path in ("/usr/bin/textrium", "/usr/lib/textrium/setup-venv"):
        assert path in script
        assert f'"$payload{path}"' in build, path                                     # put there by build.sh
    assert "/opt/textrium/venv/bin/python3" in script


def test_the_script_imports_every_library_that_the_install_script_puts_in_the_private_environment():
    """A library added to setup-venv (and so to the packages) has to be checked here too, or nothing looks at it."""
    setup = (ROOT / "packaging" / "textrium-setup-venv").read_text(encoding="utf-8")
    script = SCRIPT.read_text(encoding="utf-8")
    pip_packages = re.findall(r'"([A-Za-z0-9_.-]+)>=', setup)
    assert {"faster-whisper", "av", "trafilatura", "httpx", "playwright", "telethon"} <= set(pip_packages)
    for package in pip_packages:
        name = IMPORT_NAMES.get(package, package)
        assert name in script, f"{name} is installed by setup-venv but not imported by check-installed.sh"


def test_the_workflow_runs_the_script_on_a_deb_and_on_an_rpm_distribution():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "packaging/check-installed.sh" in text
    formats = set(re.findall(r"format: (deb|rpm)", text))
    assert formats == {"deb", "rpm"}
    # The ones that are not experimental are what the project claims to support: Ubuntu's LTS, Debian's stable and
    # Fedora (the newest one, and the one before it).
    assert re.search(r"name: ubuntu-24\.04.*experimental: false", text)
    assert re.search(r"name: fedora-44.*experimental: false", text)
    assert re.search(r"name: fedora-latest.*experimental: false", text)
    assert re.search(r"name: debian-13.*experimental: false", text)    # it passed its first run


def test_a_distribution_without_the_speech_engine_is_allowed_only_where_the_matrix_says_so():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "TEXTRIUM_CHECK_ALLOW_NO_SPEECH=${{ matrix.allow_no_speech }}" in text
    allowed = re.findall(r"name: (\S+),.*allow_no_speech: 1", text)
    # Only the newest Fedora: Ubuntu, Debian and the Fedora before it have to install the speech engine.
    assert allowed == ["fedora-latest"]
    assert "TEXTRIUM_CHECK_ALLOW_NO_SPEECH" in SCRIPT.read_text(encoding="utf-8")
