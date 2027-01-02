# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Telling the user that a job of a tool has ended, in the way that fits where the user is.

Five tools can run at once, so a job can end while the user is looking at another tool, or at another window. Each
tool therefore has a notification of its own (two jobs that end together must not replace each other) and:

* the user is looking at that very tool: nothing is said (the tool shows the result itself);
* the window is in front but shows another tool: a message at the bottom of the window, with a button that shows
  the tool;
* the window is not in front: a desktop notification (a toast on Windows); clicking it brings the window forward
  with that tool shown.

A notification is taken away as soon as the user comes back to the window.
"""

from __future__ import annotations

from collections.abc import Callable

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

from tools import TOOLS
from ui.platform_support import windows_support

# Where the notification was put, as ``JobNotifier.notify`` returns it.
NOT_SHOWN = "none"
IN_WINDOW = "window"
ON_DESKTOP = "desktop"

_APP_PREFIX = "Textrium: "
_MESSAGE_TIMEOUT_S = 8  # longer than an ordinary toast: the user was busy with another tool when it came


def notification_id(tool: str) -> str:
    """The id of the desktop notification of a tool: a newer one of the same tool replaces it, another tool's stays."""
    return f"job-finished-{tool}"


class JobNotifier:
    """Says that a job ended.

    Args:
        window: The main window (whether it is in front, and what the notification belongs to).
        current_tool: Returns the tool that the window shows now.
        show_message: Shows a message at the bottom of the window: the text, how long, and a (label, function) button.
        show_tool: Shows a tool in the window.
    """

    def __init__(
        self,
        window,
        current_tool: Callable[[], str],
        show_message: Callable[..., object],
        show_tool: Callable[[str], None],
    ) -> None:
        self._window = window
        self._current_tool = current_tool
        self._show_message = show_message
        self._show_tool = show_tool
        window.connect("notify::is-active", self._on_active_changed)

    def notify(self, tool: str, title: str, body: str) -> str:
        """Tell the user that a job of *tool* ended.

        Returns where it was told: ``NOT_SHOWN``, ``IN_WINDOW`` or ``ON_DESKTOP``.
        """
        if self._window.is_active():
            if self._current_tool() == tool:
                return NOT_SHOWN
            text = title.removeprefix(_APP_PREFIX)
            self._show_message(
                f"{text} \u2014 {body}" if body else text, _MESSAGE_TIMEOUT_S, ("Show", lambda: self._show_tool(tool)),
            )
            return IN_WINDOW
        return ON_DESKTOP if self._send_to_desktop(tool, title, body) else NOT_SHOWN

    def withdraw_all(self) -> None:
        """Take away the notifications that are still on the desktop."""
        application = self._window.get_application()
        if application is None:
            return
        for tool in TOOLS:
            application.withdraw_notification(notification_id(tool))

    def _send_to_desktop(self, tool: str, title: str, body: str) -> bool:
        # GLib has no notification backend on Windows, so a Windows toast is used there (it has no click action).
        windows = windows_support()
        if windows is not None and windows.send_toast(title, body):
            return True
        application = self._window.get_application()
        if application is None:
            return False
        notification = Gio.Notification.new(title)
        notification.set_body(body)
        # Clicking it brings the window forward with the tool that the job was of.
        notification.set_default_action_and_target("app.show-tool", GLib.Variant.new_string(tool))
        application.send_notification(notification_id(tool), notification)
        return True

    def _on_active_changed(self, window, _param) -> None:
        if window.is_active():
            self.withdraw_all()
