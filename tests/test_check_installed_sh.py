# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The script that CI runs inside a container of each distribution to install a package and check it (and the CI job
that runs it) must agree with what the packages really install and with what the program needs."""

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "packaging" / "check-installed.sh"
BUILD = ROOT / "packaging" / "build.sh"
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"

# The name a pip package is imported by, where it is not the name of the package.
IMPORT_NAMES = {"faster-whisper": "faster_whisper"}


def test_the_script_is_valid_bash():
    done = subprocess.run(["bash", "-n", str(SCRIPT)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def test_the_script_refuses_to_run_without_a_package_instead_of_touching_the_machine():
    done = subprocess.run(["bash", str(SCRIPT), "deb", "/there/is/no/such.deb"], capture_output=True, text=True)
    assert done.returncode == 2
    assert "no package" in done.stderr
    done = subprocess.run(["bash", str(SCRIPT), "zip", "x"], capture_output=True, text=True)
    assert done.returncode == 2 and "Usage" in done.stderr


def test_every_file_the_script_expects_is_one_the_packages_install():
    script = SCRIPT.read_text(encoding="utf-8")
    build = BUILD.read_text(encoding="utf-8")
    for path in re.findall(r"/opt/karamtc/[\w/]+\.py", script):
        assert (ROOT / "src" / path.removeprefix("/opt/karamtc/")).is_file(), path   # copied from src/ by build.sh
    for path in ("/usr/bin/karamtc", "/usr/lib/karamtc/setup-venv"):
        assert path in script
        assert f'"$payload{path}"' in build, path                                     # put there by build.sh
    assert "/opt/karamtc/venv/bin/python3" in script


def test_the_script_imports_every_library_that_the_install_script_puts_in_the_private_environment():
    """A library added to setup-venv (and so to the packages) has to be checked here too, or nothing looks at it."""
    setup = (ROOT / "packaging" / "karamtc-setup-venv").read_text(encoding="utf-8")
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
    # The one that is not experimental is what the project claims to support: Ubuntu's LTS and Fedora.
    assert re.search(r"name: ubuntu-24\.04.*experimental: false", text)
    assert re.search(r"name: fedora.*experimental: false", text)
