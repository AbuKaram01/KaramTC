# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""What every tab shares: how the window lets a tab reach it, how a tab's page is laid out, the Start/Stop button."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from gi.repository import Adw, Gtk

_CONTENT_MAX_WIDTH = 640


@dataclass(frozen=True)
class Host:
    """The few things a tab needs from the window around it."""

    notify: Callable[[str], None]  # a short message at the bottom of the window (a toast)
    notify_finished: Callable[[str, str], None]  # tells the user a job ended (title and text); the window chooses how
    open_folder: Callable[[str], None]


def tab_page(widgets: Iterable[Gtk.Widget]) -> Gtk.ScrolledWindow:
    """The widgets of a tab in one centred column that scrolls when the window is short."""
    content = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL, spacing=18, vexpand=True,
        margin_top=24, margin_bottom=24, margin_start=12, margin_end=12,
    )
    for widget in widgets:
        content.append(widget)
    return Gtk.ScrolledWindow(
        child=Adw.Clamp(child=content, maximum_size=_CONTENT_MAX_WIDTH),
        hscrollbar_policy=Gtk.PolicyType.NEVER,
    )


def show_start(button: Gtk.Button) -> None:
    _style(button, "Start", add="suggested-action", remove="destructive-action")


def show_stop(button: Gtk.Button) -> None:
    _style(button, "Stop", add="destructive-action", remove="suggested-action")


def _style(button: Gtk.Button, label: str, add: str, remove: str) -> None:
    button.set_label(label)
    button.set_sensitive(True)
    button.remove_css_class(remove)
    button.add_css_class(add)
    button.add_css_class("pill")
