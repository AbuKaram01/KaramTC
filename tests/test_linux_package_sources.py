# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Linux packages carry only some of the source files (no winsupport.py, which is for Windows). The program has
to start from just those, so that nothing in it quietly depends on a file that the packages leave out."""

import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ROOT / "src"


def packaged_entries(text: str, root_variable: str) -> set[str]:
    """The names below src/ that a packaging script copies: ``"$root/src/ui"`` gives ``ui``."""
    return set(re.findall(rf'"\${root_variable}/src/([\w.]+)"', text))


def test_the_arch_package_and_the_deb_and_rpm_packages_copy_the_same_sources():
    arch = packaged_entries((ROOT / "packaging/arch/PKGBUILD").read_text(encoding="utf-8"), "root")
    deb = packaged_entries((ROOT / "packaging/build.sh").read_text(encoding="utf-8"), "PROJECT_ROOT")
    assert arch == deb
    assert {"main.py", "config.py", "settings.py", "core", "providers", "ui", "web"} <= arch


def test_every_source_folder_of_the_program_travels_in_the_linux_packages():
    packaged = packaged_entries((ROOT / "packaging/build.sh").read_text(encoding="utf-8"), "PROJECT_ROOT")
    folders = {
        path.name for path in SOURCES.iterdir()
        if path.is_dir() and not path.name.startswith(".") and path.name != "__pycache__"
    }
    assert folders <= packaged, folders - packaged


def test_every_module_beside_main_py_travels_in_the_linux_packages_but_the_windows_one():
    packaged = packaged_entries((ROOT / "packaging/build.sh").read_text(encoding="utf-8"), "PROJECT_ROOT")
    modules = {path.name for path in SOURCES.glob("*.py")} - {"winsupport.py"}
    assert modules <= packaged, modules - packaged


def test_the_program_imports_from_only_what_the_linux_packages_carry(tmp_path):
    pytest.importorskip("gi")
    packaged = packaged_entries((ROOT / "packaging/build.sh").read_text(encoding="utf-8"), "PROJECT_ROOT")
    for name in packaged:
        source = SOURCES / name
        if source.is_dir():
            subprocess.run(["cp", "-r", str(source), str(tmp_path / name)], check=True)
        else:
            (tmp_path / name).write_bytes(source.read_bytes())
    assert not (tmp_path / "winsupport.py").exists()

    program = (
        "import sys; sys.path.insert(0, '.')\n"
        "import gi\n"
        "gi.require_version('Gtk', '4.0'); gi.require_version('Adw', '1')\n"
        "import ui.app, ui.main_window, web.gui.tabs.articles_tab, web.gui.tabs.telegram_tab\n"
    )
    done = subprocess.run([sys.executable, "-c", program], cwd=tmp_path, capture_output=True, text=True)
    if "No module named" in done.stderr and re.search(r"No module named '(trafilatura|httpx|telethon)", done.stderr):
        pytest.skip("the packages of the web tabs are not installed here")
    assert done.returncode == 0, done.stderr
