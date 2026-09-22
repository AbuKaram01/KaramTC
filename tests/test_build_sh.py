# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""packaging/build.sh, run with the machine's real dpkg-deb and rpmbuild (each part is skipped without its tool).

Nothing is installed: the packages are only built and then looked into. makepkg is replaced by a stand-in that
fails, so the Arch packages (covered in test_build_arch.py) are never attempted here.
"""

import os
import shutil
import subprocess

import pytest

import config
from packaging_support import ROOT, make_executable, needs_bash

needs_dpkg = pytest.mark.skipif(shutil.which("dpkg-deb") is None, reason="dpkg-deb is not available")
needs_rpm = pytest.mark.skipif(
    shutil.which("rpmbuild") is None or shutil.which("rpm") is None, reason="rpmbuild and rpm are not available",
)
VARIANTS = [("textrium", "cpu", "textrium-cuda"), ("textrium-cuda", "cuda", "textrium")]


@pytest.fixture(scope="module")
def dist(tmp_path_factory):
    """The packaging/dist folder of a copy of the project after build.sh ran."""
    base = tmp_path_factory.mktemp("build-sh")
    project = base / "project"
    shutil.copytree(
        ROOT, project,
        ignore=shutil.ignore_patterns(".git", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache", "dist", "work"),
    )
    stubs = base / "stubs"
    stubs.mkdir()
    make_executable(stubs / "makepkg", "#!/bin/sh\nexit 1\n")
    env = {**os.environ, "PATH": f"{stubs}:{os.environ['PATH']}"}
    result = subprocess.run(
        ["bash", str(project / "packaging" / "build.sh")], env=env, capture_output=True, text=True, cwd=project,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return project / "packaging" / "dist"


@needs_bash
@needs_dpkg
@pytest.mark.parametrize("name, variant, other", VARIANTS)
def test_the_deb_of_each_variant_is_an_amd64_package_that_conflicts_with_the_other(dist, name, variant, other):
    deb = dist / f"{name}_{config.VERSION}_amd64.deb"
    field = lambda key: subprocess.run(  # noqa: E731
        ["dpkg-deb", "--field", str(deb), key], capture_output=True, text=True, check=True,
    ).stdout.strip()
    assert field("Package") == name and field("Architecture") == "amd64" and field("Conflicts") == other
    assert "python3-venv" in field("Depends") and "python3-pip" in field("Depends")


@needs_bash
@needs_dpkg
@pytest.mark.parametrize("name, variant, other", VARIANTS)
def test_the_deb_carries_the_app_the_launcher_the_setup_script_and_the_variant(dist, name, variant, other, tmp_path):
    deb = dist / f"{name}_{config.VERSION}_amd64.deb"
    subprocess.run(["dpkg-deb", "--raw-extract", str(deb), str(tmp_path)], check=True)

    assert (tmp_path / "opt/textrium/variant").read_text() == variant + "\n"
    for file in ("main.py", "ui/app.py", "ui/media_tab/missing_engine.py", "providers/registry.py",
                 "web/__init__.py", "web/gui/tabs/articles_tab.py", "web/telegram/archiver.py"):
        assert (tmp_path / "opt/textrium" / file).is_file(), file
    assert not list(tmp_path.rglob("__pycache__"))
    assert (tmp_path / "usr/bin/textrium").stat().st_mode & 0o111
    assert (tmp_path / "usr/lib/textrium/setup-venv").stat().st_mode & 0o111
    entry = (tmp_path / "usr/share/applications/io.github.AbuKaram01.Textrium.desktop").read_text()
    assert "Exec=textrium\n" in entry


@needs_bash
@needs_dpkg
def test_the_deb_installs_the_speech_engine_without_ever_failing_the_install(dist, tmp_path):
    subprocess.run(["dpkg-deb", "--raw-extract", str(dist / f"textrium_{config.VERSION}_amd64.deb"), str(tmp_path)],
                   check=True)
    postinst = (tmp_path / "DEBIAN/postinst").read_text()
    assert postinst.startswith("#!/bin/sh\nset -e\n") and "if ! /usr/lib/textrium/setup-venv; then" in postinst
    assert postinst.rstrip().endswith("exit 0")
    subprocess.run(["sh", "-n", str(tmp_path / "DEBIAN/postinst")], check=True)
    postrm = (tmp_path / "DEBIAN/postrm").read_text()
    assert "rm -rf /opt/textrium" in postrm  # The environment was made at install time, so dpkg never tracked it.
    subprocess.run(["sh", "-n", str(tmp_path / "DEBIAN/postrm")], check=True)


@needs_bash
@needs_rpm
@pytest.mark.parametrize("name, variant, other", VARIANTS)
def test_the_rpm_of_each_variant_is_an_x86_64_package_that_conflicts_with_the_other(dist, name, variant, other, tmp_path):
    rpm = dist / f"{name}-{config.VERSION}-1.x86_64.rpm"
    query = lambda *arguments: subprocess.run(  # noqa: E731
        ["rpm", "--define", f"_dbpath {tmp_path}", "-qp", *arguments, str(rpm)],
        capture_output=True, text=True, check=True,
    ).stdout
    assert query("--queryformat", "%{NAME} %{ARCH}") == f"{name} x86_64"
    assert other in query("--conflicts")
    files = query("-l")
    assert "/usr/lib/textrium/setup-venv" in files and "/opt/textrium/variant" in files and "/usr/bin/textrium" in files
    assert "if ! /usr/lib/textrium/setup-venv; then" in query("--scripts")
    requires = query("--requires")
    # What GTK cannot be imported without. The typelib of cairo is in gobject-introspection, which Fedora 44 does
    # not install by itself with python3-gobject (Fedora 45 does): the rpm has to say so, or it works on one and
    # not on the other.
    for needed in ("python3-gobject", "gobject-introspection", "gtk4", "libadwaita"):
        assert needed in requires, needed
