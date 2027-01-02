# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Top-level GTK/Adwaita application class.

``OcrApp`` registers the application-wide actions and shortcuts and owns the single main window.
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk

from config import APP_ID, APP_NAME, TAGLINE, VERSION, WEBSITE
from providers import tesseract
from ui.histories import build_histories
from ui.main_window import OcrWindow
from web.config import separate_telegram_settings
from web.gui.browser_download import BrowserDownloads


class OcrApp(Adw.Application):
    """The Adw.Application of Textrium: opens the main window and handles the global actions.

    It also owns what outlives a single window or dialog: the Chromium download of the Articles tab and the history
    of each of the five tools.

    Attributes:
        browser_downloads: The Chromium download, which goes on when the dialog that started it is closed.
        histories: The history of each tool (by tool id): the jobs that ended.
    """

    def __init__(self):
        super().__init__(
            application_id=APP_ID,
            flags=Gio.ApplicationFlags.DEFAULT_FLAGS,
        )
        self.browser_downloads = BrowserDownloads()
        separate_telegram_settings()
        self.histories = build_histories()
        self.connect("activate", self._on_activate)
        self.connect("shutdown", self._on_shutdown)

        about_action = Gio.SimpleAction.new("about", None)
        about_action.connect("activate", self._on_about)
        self.add_action(about_action)

        quit_action = Gio.SimpleAction.new("quit", None)
        quit_action.connect("activate", lambda *_: self.quit())
        self.add_action(quit_action)
        self.set_accels_for_action("app.quit", ["<primary>q"])
        # What clicking a "job finished" notification runs: bring the window back.
        show_action = Gio.SimpleAction.new("show-window", None)
        show_action.connect("activate", lambda *_: self.activate())
        self.add_action(show_action)
        # What clicking the notification of a finished job runs: bring the window back with that tool shown.
        show_tool_action = Gio.SimpleAction.new("show-tool", GLib.VariantType.new("s"))
        show_tool_action.connect("activate", self._on_show_tool)
        self.add_action(show_tool_action)
        self.set_accels_for_action("win.current-settings", ["<primary>comma"])
        self.set_accels_for_action("win.current-history", ["<primary>h"])

    def _on_activate(self, app):
        # Launching the app again (for example by clicking its icon while it is already open) activates this same
        # process: bring the existing window forward instead of opening a second, independent one.
        window = app.get_active_window() or OcrWindow(application=app)
        window.present()

    def _on_show_tool(self, _action, parameter) -> None:
        window = self.get_active_window() or OcrWindow(application=self)
        if isinstance(window, OcrWindow):
            window.show_tool(parameter.get_string())
        else:
            window.present()

    def _on_shutdown(self, *_):
        # Quitting with Ctrl+Q closes no window, so the window never gets its close request:
        # save the window state here as well.
        for window in self.get_windows():
            if isinstance(window, OcrWindow):
                window.save_window_state()
        # Do not leave Tesseract processes running after the app has quit.
        tesseract.terminate_active_processes()

    def _on_about(self, *_):
        Adw.AboutDialog(
            application_name=APP_NAME,
            application_icon=APP_ID,
            version=VERSION,
            developer_name="AbuKaram01",
            developers=["AbuKaram01"],
            copyright="© 2026 AbuKaram01",
            comments=f"{TAGLINE}\n\nCopy text out of images, PDF files and recordings, and save web articles and "
                     "Telegram channels. Each tab is a tool of its own.",
            website=WEBSITE,
            issue_url=f"{WEBSITE}/issues",
            license_type=Gtk.License.AGPL_3_0,
        ).present(self.get_active_window())
