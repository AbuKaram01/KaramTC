# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Linux packaging files: the PKGBUILD, the install hooks, the desktop entry and the build scripts.

These are static checks on text and on shell syntax. The scripts that do the work are run in test_install_arch.py and
test_build_arch.py.
"""

import re
import subprocess

import pytest

import config
from packaging_support import APP_ID, ARCH, ROOT, make_executable, needs_bash

SHELL_SCRIPTS = [
    ROOT / "packaging" / "build.sh",
    ROOT / "packaging" / "build-arch.sh",
    ROOT / "scripts" / "install-debian.sh",
    ROOT / "scripts" / "install-arch.sh",
    ROOT / "packaging" / "textrium-setup-venv",
    ROOT / "packaging" / "textrium-launcher",
]


def pkgbuild_value(name):
    """The value of ``name`` in packaging/arch/PKGBUILD, without its quotes, or None."""
    match = re.search(rf"^{name}=(.+)$", (ARCH / "PKGBUILD").read_text(encoding="utf-8"), re.MULTILINE)
    return match.group(1).strip("'\"") if match else None


def test_the_pkgbuild_version_matches_the_app_version():
    assert pkgbuild_value("pkgver") == config.VERSION


def test_the_pkgbuild_builds_a_cpu_and_a_cuda_package_that_conflict():
    text = (ARCH / "PKGBUILD").read_text(encoding="utf-8")
    assert "pkgname=('textrium' 'textrium-cuda')" in text
    assert "arch=('x86_64')" in text  # The speech engine's wheels are built for one architecture.
    assert "conflicts=('textrium-cuda')" in text and "conflicts=('textrium')" in text
    assert "depends=(\"${_depends[@]}\" 'nvidia-utils')" in text
    assert text.count("install=textrium.install") == 2


def test_the_pkgbuild_builds_from_a_release_style_tarball_so_it_can_go_to_the_aur():
    """GitHub names the folder inside a release archive after the repository (Textrium-0.1.0, not textrium-0.1.0)."""
    text = (ARCH / "PKGBUILD").read_text(encoding="utf-8")
    assert '_srcdir="Textrium-$pkgver"' in text
    assert "/archive/v$pkgver.tar.gz" in text and "sha256sums=('SKIP')" in text
    assert "$startdir/.." not in text  # No reaching into the local checkout.


def test_the_pkgbuild_depends_on_what_the_app_needs_at_run_time():
    text = (ARCH / "PKGBUILD").read_text(encoding="utf-8")
    for package in ("python", "python-gobject", "gtk4", "libadwaita", "librsvg", "adwaita-icon-theme",
                    "python-pymupdf", "python-pillow", "tesseract", "tesseract-data-eng",
                    "tesseract-data-ara", "tesseract-data-osd"):
        assert re.search(rf"^\s*'{re.escape(package)}[>=<']", text, re.MULTILINE), package


def test_the_pkgbuild_requires_the_libadwaita_version_the_app_checks_for_at_start_up():
    main = (ROOT / "src" / "main.py").read_text(encoding="utf-8")
    major, minor = re.search(r"MIN_LIBADWAITA = \((\d+), (\d+)\)", main).groups()
    assert f"'libadwaita>={major}.{minor}'" in (ARCH / "PKGBUILD").read_text(encoding="utf-8")


def test_the_install_script_never_aborts_the_transaction_and_points_at_the_setup_script():
    content = (ARCH / "textrium.install").read_text(encoding="utf-8")
    assert "post_install()" in content and "post_upgrade()" in content and "post_remove()" in content
    assert "if ! /usr/lib/textrium/setup-venv" in content
    assert "rm -rf /opt/textrium" in content


def test_the_hook_rebuilds_the_environment_after_a_python_upgrade():
    hook = (ARCH / "textrium.hook").read_text(encoding="utf-8")
    assert "Target = python" in hook and "Exec = /usr/lib/textrium/setup-venv --if-python-changed" in hook


@needs_bash
def test_a_failed_setup_only_warns_and_says_how_to_run_it_again(tmp_path):
    failing = make_executable(tmp_path / "setup-venv", "#!/bin/sh\nexit 1\n")
    script = (ARCH / "textrium.install").read_text(encoding="utf-8").replace("/usr/lib/textrium/setup-venv", str(failing))
    (tmp_path / "textrium.install").write_text(script, encoding="utf-8")
    result = subprocess.run(
        ["bash", "-c", f'source "{tmp_path / "textrium.install"}"; post_install'],
        capture_output=True, text=True, check=True,  # post_install must succeed even when the setup fails
    )
    assert "not everything" in result.stdout and str(failing) in result.stdout
    assert "Audio/Video" not in result.stdout  # the setup script itself says which tab; this only says to run it again


@needs_bash
@pytest.mark.parametrize("script", SHELL_SCRIPTS, ids=lambda path: path.name)
def test_every_shell_script_parses(script):
    assert script.exists()
    subprocess.run(["bash", "-n", str(script)], check=True)


@needs_bash
def test_the_pkgbuild_parses_and_defines_both_package_functions():
    result = subprocess.run(
        ["bash", "-c", f'source "{ARCH / "PKGBUILD"}"; declare -F package_textrium package_textrium-cuda check'],
        capture_output=True, text=True, check=True,
    )
    assert result.stdout.split() == ["package_textrium", "package_textrium-cuda", "check"]


def test_the_desktop_entry_has_the_placeholder_the_installers_fill_in_and_the_app_icon():
    entry = (ROOT / "data" / f"{APP_ID}.desktop").read_text(encoding="utf-8")
    assert "Exec=textrium-exec-placeholder" in entry and f"Icon={APP_ID}" in entry


def test_the_license_file_is_present():
    assert "GNU AFFERO GENERAL PUBLIC LICENSE" in (ROOT / "LICENSE").read_text(encoding="utf-8")


def test_the_build_scripts_read_the_version_from_the_app_and_do_not_delete_each_others_packages():
    """build.sh and build-arch.sh share packaging/dist; neither may wipe the whole folder."""
    for script in ("build.sh", "build-arch.sh"):
        text = (ROOT / "packaging" / script).read_text(encoding="utf-8")
        assert "src/config.py" in text, script
        assert 'rm -rf "$OUT_DIR"' not in text and 'rm -rf "$WORK_DIR" "$OUT_DIR"' not in text, script


def test_the_deb_and_rpm_are_x86_64_packages_built_in_a_cpu_and_a_cuda_variant():
    """The speech engine's wheels are built per architecture, so no package is `all`/`noarch` any more."""
    text = (ROOT / "packaging" / "build.sh").read_text(encoding="utf-8")
    assert "for variant in cpu cuda" in text
    assert "Architecture: amd64" in text and "Architecture: all" not in text
    assert "${pkg_name}_${VERSION}_amd64.deb" in text and "${pkg_name}-${VERSION}-1.x86_64.rpm" in text
    assert "BuildArch:      x86_64" in text and "noarch" not in text
    assert "Conflicts: $conflicts_pkg" in text and "Conflicts:      $conflicts_pkg" in text
    assert "arch=('x86_64')" in (ARCH / "PKGBUILD").read_text(encoding="utf-8")


def test_build_sh_leaves_the_arch_package_to_build_arch_sh():
    text = (ROOT / "packaging" / "build.sh").read_text(encoding="utf-8")
    assert "packaging/build-arch.sh" in text
    assert "makepkg -f" not in text  # No second, hand-rolled makepkg run.
    assert not (ROOT / "packaging" / "PKGBUILD").exists()  # The PKGBUILD lives in packaging/arch/.
