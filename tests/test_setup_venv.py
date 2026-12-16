# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The script that makes the private virtual environment of the packages (and what the pacman hook asks of it).

It is run against a stand-in python that only records what it is asked, so nothing is downloaded.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from packaging_support import ROOT, make_executable, needs_bash

SCRIPT = ROOT / "packaging" / "karamtc-setup-venv"
WEB = "trafilatura>=2.0.0,<3.0.0 httpx>=0.27.0,<1.0.0 playwright>=1.40.0,<2.0.0 telethon>=1.40.0,<2.0.0"
SPEECH = f"pip install --quiet faster-whisper>=1.1.0,<2.0.0 av>=11.0.0,<19.0.0 {WEB}"
NVIDIA = "nvidia-cublas-cu12 nvidia-cudnn-cu12==9.*"


def fake_python(directory: Path, log: Path, version: str = "3.13") -> Path:
    """A python3 that answers the version question and 'creates' a venv whose pip only logs its calls."""
    bin_dir = directory / "bin"
    bin_dir.mkdir(exist_ok=True)
    make_executable(bin_dir / "python3", f"""#!/bin/sh
case "$1" in
    -c) echo {version}; exit 0 ;;
    -m) # python3 -m venv --system-site-packages DIR
        DIR="$4"
        echo "python3 -m venv $DIR" >> "{log}"
        mkdir -p "$DIR/bin"
        printf 'home = /usr/bin\\nversion = {version}.1\\n' > "$DIR/pyvenv.cfg"
        cat > "$DIR/bin/pip" <<'PIP'
#!/bin/sh
echo "pip $*" >> "{log}"
[ -z "$FAKE_PIP_FAILS" ] || exit 1
PIP
        chmod +x "$DIR/bin/pip" ;;
esac
""")
    return bin_dir


def run_setup(tmp_path, *arguments, variant=None, version="3.13", pip_fails=False, check=True):
    """Run karamtc-setup-venv against the stand-in python; return the calls it made, the folder and the result."""
    log = tmp_path / "calls.log"
    log.write_text("")  # Only this run's calls.
    bin_dir = fake_python(tmp_path, log, version)
    app_dir = tmp_path / "opt"
    app_dir.mkdir(exist_ok=True)
    if variant:
        (app_dir / "variant").write_text(variant + "\n")
    env = {**os.environ, "KARAMTC_APP_DIR": str(app_dir), "KARAMTC_PYTHON": str(bin_dir / "python3")}
    if pip_fails:
        env["FAKE_PIP_FAILS"] = "1"
    result = subprocess.run(["sh", str(SCRIPT), *arguments], check=check, env=env, capture_output=True, text=True)
    return log.read_text(encoding="utf-8").splitlines(), app_dir, result


@needs_bash
def test_the_cpu_variant_installs_the_speech_engine_and_the_packages_of_the_web_tabs(tmp_path):
    calls, app_dir, _ = run_setup(tmp_path, variant="cpu")
    assert calls[0] == f"python3 -m venv {app_dir}/venv"
    assert "install --upgrade pip" in calls[1]
    assert calls[2] == SPEECH and len(calls) == 3


@needs_bash
def test_the_cuda_variant_also_installs_nvidias_cublas_and_cudnn(tmp_path):
    calls, _app_dir, _ = run_setup(tmp_path, variant="cuda")
    assert calls[-1] == f"{SPEECH} {NVIDIA}"
    assert len(calls) == 3  # One pip call for everything.


@needs_bash
def test_without_a_variant_file_the_cpu_build_is_used(tmp_path):
    calls, _app_dir, _ = run_setup(tmp_path)
    assert calls[-1] == SPEECH


@needs_bash
def test_the_environment_can_see_the_systems_packages(tmp_path):
    """PyMuPDF, Pillow and PyGObject come from the distribution, so the venv must not hide them."""
    text = SCRIPT.read_text(encoding="utf-8")
    assert '-m venv --system-site-packages "$VENV_DIR"' in text


@needs_bash
def test_an_existing_environment_of_the_same_python_is_reused_not_recreated(tmp_path):
    run_setup(tmp_path, variant="cpu")
    calls, _app_dir, _ = run_setup(tmp_path, variant="cpu")
    assert not any(call.startswith("python3 -m venv") for call in calls)


@needs_bash
def test_an_environment_made_by_another_python_is_recreated(tmp_path):
    run_setup(tmp_path, variant="cpu", version="3.13")
    calls, app_dir, _ = run_setup(tmp_path, variant="cpu", version="3.14")
    assert f"python3 -m venv {app_dir}/venv" in calls
    assert (app_dir / "venv" / "pyvenv.cfg").read_text().count("version = 3.14") == 1


@needs_bash
def test_the_python_hook_does_nothing_without_an_environment_or_when_python_did_not_change(tmp_path):
    calls, _app_dir, _ = run_setup(tmp_path, "--if-python-changed", variant="cpu")
    assert calls == []  # No environment yet: nothing to rebuild.

    run_setup(tmp_path, variant="cpu", version="3.13")
    calls, _app_dir, _ = run_setup(tmp_path, "--if-python-changed", variant="cpu", version="3.13")
    assert calls == []  # Same minor version.


@needs_bash
def test_the_python_hook_rebuilds_the_environment_after_a_new_minor_version(tmp_path):
    run_setup(tmp_path, variant="cuda", version="3.13")
    calls, app_dir, _ = run_setup(tmp_path, "--if-python-changed", variant="cuda", version="3.14")
    assert f"python3 -m venv {app_dir}/venv" in calls
    assert calls[-1] == f"{SPEECH} {NVIDIA}"


@needs_bash
def test_a_failing_pip_makes_the_script_fail_so_the_installers_can_warn(tmp_path):
    _calls, _app_dir, result = run_setup(tmp_path, variant="cpu", pip_fails=True, check=False)
    assert result.returncode != 0
    assert "is ready" not in result.stdout


def test_the_packages_have_the_bounds_of_requirements_txt():
    """The script and requirements.txt name the same versions of the packages, so they are bumped together."""
    script = SCRIPT.read_text(encoding="utf-8")
    requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    for name in ("faster-whisper", "av", "trafilatura", "httpx", "playwright", "telethon"):
        in_script = re.search(rf'"({re.escape(name)}>=[^"]+)"', script).group(1)
        assert re.search(rf"^{re.escape(in_script)}$", requirements, re.MULTILINE), in_script


def test_the_install_page_of_the_web_tabs_names_the_bounds_of_requirements_txt():
    """The page that says how to install what the Articles and Telegram tabs need is not a third set of versions."""
    pytest.importorskip("gi")
    sys.path.insert(0, str(ROOT / "src"))
    from ui.web_missing import ARTICLES_PACKAGES, TELEGRAM_PACKAGES

    requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    for package in (*ARTICLES_PACKAGES, *TELEGRAM_PACKAGES):
        assert re.search(rf"^{re.escape(package)}$", requirements, re.MULTILINE), package
