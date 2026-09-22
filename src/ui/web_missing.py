# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Page shown in place of the Articles or the Telegram tab when the packages that tab needs are not installed.

Like the page of the Audio/Video tab, it lists the pip commands that install them and a button to check again.
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from ui.widgets import centered_row, command_row, pill_button, scrolled_clamp, status_page

# The same bounds as requirements.txt and packaging/textrium-setup-venv (a test keeps the three in step).
ARTICLES_PACKAGES = ("trafilatura>=2.0.0,<3.0.0", "httpx>=0.27.0,<1.0.0", "playwright>=1.40.0,<2.0.0")
TELEGRAM_PACKAGES = ("telethon>=1.40.0,<2.0.0",)


def install_commands(packages: tuple[str, ...]) -> list[tuple[str, str]]:
    """Return (situation, shell command) pairs, one row per way of installing *packages*."""
    quoted = " ".join(f'"{package}"' for package in packages)
    return [
        ("From a source checkout", f".venv/bin/pip install {quoted}"),
        ("Installed from a package", "sudo /usr/lib/textrium/setup-venv"),
        ("Any Python environment", f"pip install {quoted}"),
    ]


def build_packages_missing_page(icon_name: str, title: str, description: str, packages: tuple[str, ...],
                                on_recheck) -> Gtk.ScrolledWindow:
    """Build the "packages are missing" page; *on_recheck* is called by its "Check again" button."""
    scroll, clamp = scrolled_clamp(maximum_size=580, tightening_threshold=400)
    content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
    clamp.set_child(content)

    content.append(status_page(icon_name, title, description))
    group = Adw.PreferencesGroup()
    group.set_title("Install commands")
    for situation, command in install_commands(packages):
        group.add(command_row(situation, command))
    content.append(group)
    content.append(centered_row(pill_button("Check again", "view-refresh-symbolic", lambda *_: on_recheck())))
    return scroll
