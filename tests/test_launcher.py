# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The launcher the packages install as /usr/bin/textrium, run with its /opt/textrium paths moved into a temp folder."""

import os
import subprocess

from packaging_support import ROOT, make_executable, needs_bash

PRINTER = """#!/bin/sh
echo "ARGS=$*"
echo "LD=${LD_LIBRARY_PATH-unset}"
echo "BYTECODE=$PYTHONDONTWRITEBYTECODE"
"""


def run_launcher(tmp_path, *arguments, with_venv=True, nvidia_folders=False, ld_library_path=None):
    """Run the launcher; ``python3`` (the environment's or, without one, the system's) only prints what it got."""
    app = tmp_path / "opt" / "textrium"
    app.mkdir(parents=True)
    text = (ROOT / "packaging" / "textrium-launcher").read_text(encoding="utf-8").replace("/opt/textrium", str(app))
    launcher = make_executable(tmp_path / "textrium", text)
    system_bin = tmp_path / "system-bin"
    system_bin.mkdir()
    make_executable(system_bin / "python3", PRINTER.replace("ARGS=", "SYSTEM ARGS="))
    if with_venv:
        (app / "venv" / "bin").mkdir(parents=True)
        make_executable(app / "venv" / "bin" / "python3", PRINTER)
    if nvidia_folders:
        for name in ("cublas", "cudnn"):
            (app / "venv" / "lib" / "python3.13" / "site-packages" / "nvidia" / name / "lib").mkdir(parents=True)
    env = {**os.environ, "PATH": f"{system_bin}:{os.environ['PATH']}"}
    env.pop("LD_LIBRARY_PATH", None)
    if ld_library_path:
        env["LD_LIBRARY_PATH"] = ld_library_path
    result = subprocess.run([str(launcher), *arguments], env=env, capture_output=True, text=True, check=True)
    return app, dict(line.split("=", 1) for line in result.stdout.splitlines())


@needs_bash
def test_the_launcher_runs_the_app_with_the_environments_python_and_does_not_write_bytecode(tmp_path):
    app, out = run_launcher(tmp_path, "--some-option")
    assert out["ARGS"] == f"{app}/main.py --some-option"
    assert out["BYTECODE"] == "1"


@needs_bash
def test_without_an_environment_the_launcher_falls_back_to_the_system_python(tmp_path):
    """The environment is optional: when its setup failed, everything but the Audio/Video tab must still work."""
    app, out = run_launcher(tmp_path, with_venv=False)
    assert out["SYSTEM ARGS"] == f"{app}/main.py"


@needs_bash
def test_the_cuda_libraries_in_the_environment_go_on_ld_library_path_before_python_starts(tmp_path):
    app, out = run_launcher(tmp_path, nvidia_folders=True, ld_library_path="/already/there")
    folders = out["LD"].split(":")
    site = f"{app}/venv/lib/python3.13/site-packages/nvidia"
    assert f"{site}/cublas/lib" in folders and f"{site}/cudnn/lib" in folders
    assert folders[-1] == "/already/there"


@needs_bash
def test_without_nvidia_libraries_ld_library_path_is_left_alone(tmp_path):
    _app, out = run_launcher(tmp_path)
    assert out["LD"] == "unset"


@needs_bash
def test_an_existing_ld_library_path_is_kept_when_there_are_no_nvidia_libraries(tmp_path):
    _app, out = run_launcher(tmp_path, ld_library_path="/already/there")
    assert out["LD"] == "/already/there"
