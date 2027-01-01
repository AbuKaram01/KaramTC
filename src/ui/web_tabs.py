# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Articles and Telegram tabs inside the main window, and what only they need from it.

The window asks this class for the pages of the two tabs and for their entries in the menu (the settings dialog and
the history of each tab: Articles and Telegram have a settings dialog and a history each), and hands it the choice of
tab. The tabs
themselves are in ``web.gui.tabs``.

They are built the first time the user opens them, not at start-up: the program then starts as fast as before, and
the Telegram tab does not look at the network for people who never use it. When the packages a tab needs are not
installed, a page with the install commands takes its place.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable
from dataclasses import dataclass

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, Gtk

from tools import ARTICLES, TELEGRAM
from ui.history_dialog import HistoryDialog, HistoryRow
from ui.platform_support import windows_support
from ui.web_missing import ARTICLES_PACKAGES, TELEGRAM_PACKAGES, build_packages_missing_page
from web.core.history import ArticleHistory, HistoryEntry, TelegramHistory, TelegramHistoryEntry
from web.gui.browser_download import BrowserDownloads
from web.gui.preferences import ArticlesSettingsDialog, TelegramSettingsDialog
from web.gui.presentation import describe_history_entry
from web.gui.tabs.base import Host
from web.gui.telegram_presentation import describe_telegram_entry, telegram_entry_tooltip

TAB_IDS = (ARTICLES, TELEGRAM)

# The id of the desktop notification that tells the user a job is finished (a newer one replaces it).
_NOTIFICATION_ID = "job-finished"


@dataclass(frozen=True)
class _TabSpec:
    """What it takes to build one of the tabs, and what to say when it cannot be built."""

    module: str
    class_name: str
    icon: str
    missing_title: str
    missing_description: str
    packages: tuple[str, ...]
    running_body: str  # what to tell the user who quits while this tab works


_SPECS = {
    ARTICLES: _TabSpec(
        module="web.gui.tabs.articles_tab",
        class_name="ArticlesTab",
        icon="web-browser-symbolic",
        missing_title="The Articles tab needs a few more packages",
        missing_description=(
            "Saving web articles needs the trafilatura, httpx and playwright packages.\n"
            "Install them with one of the commands below, then check again."
        ),
        packages=ARTICLES_PACKAGES,
        running_body=(
            "Articles are still being saved. The ones already saved stay, and running again skips them "
            "\u2014 but quitting now stops the run partway."
        ),
    ),
    TELEGRAM: _TabSpec(
        module="web.gui.tabs.telegram_tab",
        class_name="TelegramTab",
        icon="mail-send-symbolic",
        missing_title="The Telegram tab needs one more package",
        missing_description=(
            "Saving Telegram channels needs the telethon package.\n"
            "Install it with one of the commands below, then check again."
        ),
        packages=TELEGRAM_PACKAGES,
        running_body=(
            "A Telegram channel is still being saved. What was saved stays, and the next run continues "
            "where this one stopped \u2014 but quitting now stops it partway."
        ),
    ),
}


def describe_article_job(entry: HistoryEntry) -> HistoryRow:
    shown = describe_history_entry(entry)
    return HistoryRow(
        shown.title, shown.subtitle, shown.icon_name, "\n".join([*entry.urls, entry.output_dir]),
        again_tooltip="Use these links again",
    )


def describe_channel_run(entry: TelegramHistoryEntry) -> HistoryRow:
    shown = describe_telegram_entry(entry)
    # The counts of a run and how it ended do not fit in one line.
    return HistoryRow(
        shown.title, shown.subtitle, shown.icon_name, telegram_entry_tooltip(entry), subtitle_lines=2,
        again_tooltip="Use these settings again",
    )


_HISTORY_TITLES = {ARTICLES: "Articles History", TELEGRAM: "Telegram History"}
_DESCRIBE = {ARTICLES: describe_article_job, TELEGRAM: describe_channel_run}
_CLEAR_BODY = {
    ARTICLES: "The list of finished jobs is removed. The saved articles are not touched.",
    TELEGRAM: "The list of finished runs is removed. What was saved from the channels is not touched.",
}


class WebTabs:
    """The pages of the Articles and Telegram tabs, built when they are first needed, and what belongs to them.

    Attributes:
        histories: The history of each tab (the jobs of article links; the runs of channels), by tab id.
    """

    def __init__(
        self,
        window: Adw.ApplicationWindow,
        show_toast: Callable[[str], None],
        select_tab: Callable[[str], None],
    ):
        """
        Args:
            window: The main window: what dialogs are shown over, and what a notification brings forward.
            show_toast: Shows a short message at the bottom of the window.
            select_tab: Shows the tab with that id.
        """
        self._window = window
        self._show_toast = show_toast
        self._select_tab = select_tab
        # What the tabs share with the application. A window made without the application (a test) makes its own.
        application = window.get_application()
        histories = getattr(application, "histories", None) or {}
        self.histories = {
            ARTICLES: histories.get(ARTICLES) or ArticleHistory(),
            TELEGRAM: histories.get(TELEGRAM) or TelegramHistory(),
        }
        self._browser_downloads = getattr(application, "browser_downloads", None) or BrowserDownloads()
        self._tabs: dict[str, object | None] = {tab: None for tab in TAB_IDS}
        self._slots = {tab: Adw.Bin() for tab in TAB_IDS}
        self._settings_dialogs: dict[str, Adw.PreferencesDialog | None] = {tab: None for tab in TAB_IDS}
        self._history_dialogs: dict[str, HistoryDialog | None] = {tab: None for tab in TAB_IDS}

    # --- The tabs ---

    @property
    def articles_tab(self):
        """The Articles tab, or None while it has not been built (or its packages are missing)."""
        return self._tabs[ARTICLES]

    @property
    def telegram_tab(self):
        """The Telegram tab, or None while it has not been built (or its packages are missing)."""
        return self._tabs[TELEGRAM]

    def page(self, tab: str) -> Adw.Bin:
        """Return the page that holds the tab with this id, to put in the stack of the window."""
        return self._slots[tab]

    def open(self, tab: str) -> None:
        """Make ready the tab the window is about to show: build it if needed, and look at the Telegram account."""
        built = self.ensure(tab)
        if tab == TELEGRAM and built is not None:
            built.refresh_account()

    def ensure(self, tab: str):
        """Build the tab if that has not been done yet, and return it.

        Returns None when the packages the tab needs are missing: its page then shows how to install them.
        """
        if self._tabs[tab] is not None:
            return self._tabs[tab]
        spec = _SPECS[tab]
        try:
            tab_class = getattr(importlib.import_module(spec.module), spec.class_name)
        except ImportError:
            self._slots[tab].set_child(build_packages_missing_page(
                spec.icon, spec.missing_title, spec.missing_description, spec.packages,
                lambda: self._recheck(tab),
            ))
            return None
        host = Host(self._show_toast, self._notify_finished, self._open_folder)
        built = tab_class(
            host, history=self.histories[tab], on_history_recorded=lambda: self._refresh_history_dialog(tab),
        )
        self._tabs[tab] = built
        self._slots[tab].set_child(built)
        return built

    def _recheck(self, tab: str) -> None:
        """Try again after the user installed the missing packages."""
        importlib.invalidate_caches()
        if self.ensure(tab) is None:
            self._show_toast("Those packages are still missing")
        elif tab == TELEGRAM:
            self.telegram_tab.refresh_account()

    # --- Quitting ---

    def running_job(self) -> str | None:
        """Return what to tell the user about the job of these tabs that quitting would interrupt, or None."""
        for tab, spec in _SPECS.items():
            built = self._tabs[tab]
            if built is not None and built.running:
                return spec.running_body
        return None

    def cancel(self) -> None:
        """Ask every running job to stop."""
        for built in self._tabs.values():
            if built is not None:
                built.cancel()

    # --- Settings and history ---

    def open_settings(self, tab: str) -> None:
        """Open the settings of this tab (Articles or Telegram); one that is already open stays."""
        if self._settings_dialogs[tab] is not None:
            return
        if tab == ARTICLES:
            dialog = ArticlesSettingsDialog(self._browser_downloads, self.histories[ARTICLES])
        else:
            dialog = TelegramSettingsDialog(self.histories[TELEGRAM])
        dialog.connect("closed", lambda _dialog: self._on_settings_closed(tab))
        self._settings_dialogs[tab] = dialog
        dialog.present(self._window)

    def _on_settings_closed(self, tab: str) -> None:
        self._settings_dialogs[tab] = None
        if tab == TELEGRAM and self.telegram_tab is not None:
            self.telegram_tab.refresh_account()  # the API ID and hash may have changed

    def open_history(self, tab: str) -> None:
        """Open the history of this tab (Articles or Telegram); one that is already open stays."""
        if self._history_dialogs[tab] is not None:
            return
        dialog = HistoryDialog(
            _HISTORY_TITLES[tab], self.histories[tab], _DESCRIBE[tab], self.use_history_entry, self._open_folder,
            clear_body=_CLEAR_BODY[tab],
        )
        dialog.connect("closed", lambda _dialog: self._history_dialogs.__setitem__(tab, None))
        self._history_dialogs[tab] = dialog
        dialog.present(self._window)

    def _refresh_history_dialog(self, tab: str) -> None:
        dialog = self._history_dialogs[tab]
        if dialog is not None:
            dialog.refresh()

    def use_history_entry(self, entry: HistoryEntry | TelegramHistoryEntry) -> bool:
        """Put an entry of the history of Articles or Telegram back where it came from, and show that tab.

        The links of an article job go back into the Articles tab, a channel into the Telegram tab as one to add
        or edit. Returns False when that could not be done.
        """
        tab_id = TELEGRAM if isinstance(entry, TelegramHistoryEntry) else ARTICLES
        tab = self.ensure(tab_id)
        if tab is None:
            self._show_toast("That tab needs its packages first")
            return False
        if not tab.use_history_entry(entry):
            return False
        self._select_tab(tab_id)
        return True

    # --- What the tabs ask of the window ---

    def _notify_finished(self, title: str, body: str) -> None:
        """Tell the user, with a desktop notification, that a job ended while the window is not in front."""
        if self._window.is_active():
            return
        # GLib has no notification backend on Windows, so a Windows toast is used there.
        windows = windows_support()
        if windows is not None and windows.send_toast(title, body):
            return
        notification = Gio.Notification.new(title)
        notification.set_body(body)
        # Clicking the notification brings the window forward.
        notification.set_default_action("app.show-window")
        application = self._window.get_application()
        if application is not None:
            application.send_notification(_NOTIFICATION_ID, notification)

    def _open_folder(self, folder: str) -> None:
        Gtk.show_uri(self._window, Gio.File.new_for_path(folder).get_uri(), 0)
