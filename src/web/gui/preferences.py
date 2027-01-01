# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Articles and Telegram Settings dialog: the browser, the pauses of a run, Telegram, notifications and the history.

Every change is saved to the settings file immediately, so the dialog has no "Apply" step.
"""

from gi.repository import Adw

from ..config import MAX_HISTORY_LIMIT, MIN_HISTORY_LIMIT, AppConfig, update_saved_config
from ..core.history import ArticleHistory, TelegramHistory
from ..telegram.credentials import Credentials, clear_credentials, load_credentials, save_credentials
from .browser_download import BrowserDownloads, BrowserRow
from .widgets import confirm_clear_history

_MAX_DELAY_SECONDS = 30


def _switch_row(title: str, subtitle: str, active: bool, setting: str) -> Adw.SwitchRow:
    """A switch that saves ``setting`` as soon as it is flipped."""
    row = Adw.SwitchRow(title=title, subtitle=subtitle, active=active)
    row.connect("notify::active", lambda switch, _param: update_saved_config(**{setting: switch.get_active()}))
    return row


def _spin_row(title: str, subtitle: str, value: float, bounds: tuple[float, float, float], setting: str,
              digits: int = 0) -> Adw.SpinRow:
    """A number box that saves ``setting`` as soon as it changes."""
    row = Adw.SpinRow.new_with_range(*bounds)
    row.set_title(title)
    row.set_subtitle(subtitle)
    row.set_digits(digits)
    row.set_value(value)
    convert = float if digits else int
    row.connect("notify::value", lambda spin, _param: update_saved_config(**{setting: convert(spin.get_value())}))
    return row


class PreferencesDialog(Adw.PreferencesDialog):
    """Where the user changes how the Articles and Telegram tabs behave.

    Args:
        downloads: The application's browser download manager, so a download goes on when this dialog is closed.
        articles_history: The history of the Articles tool (for its "Clear" button).
        telegram_history: The history of the Telegram tool (for its "Clear" button).
    """

    def __init__(
        self, downloads: BrowserDownloads, articles_history: ArticleHistory, telegram_history: TelegramHistory,
    ) -> None:
        super().__init__(title="Articles and Telegram Settings", search_enabled=False)
        self._articles_history = articles_history
        self._telegram_history = telegram_history
        config = AppConfig.load()

        page = Adw.PreferencesPage()
        self.add(page)
        # The browser comes first: it is the one setting a run can depend on, and the welcome guide points here.
        page.add(self._browser_group(config, downloads))
        page.add(self._articles_group(config))
        page.add(self._telegram_group())
        page.add(self._notifications_group(config))
        page.add(self._history_group(config))

    def _telegram_group(self) -> Adw.PreferencesGroup:
        """The API ID and hash that Telegram gives every user (free, at my.telegram.org): needed to sign in."""
        group = Adw.PreferencesGroup(
            title="Telegram",
            description="Telegram gives every user an API ID and hash for free: sign in at my.telegram.org and open "
                        "API development tools. They stay on this computer.",
        )
        saved = load_credentials()
        self._api_id = Adw.EntryRow(title="API ID")
        self._api_hash = Adw.PasswordEntryRow(title="API hash")
        if saved is not None:
            self._api_id.set_text(str(saved.api_id))
            self._api_hash.set_text(saved.api_hash)
        for row in (self._api_id, self._api_hash):
            row.set_show_apply_button(True)  # after the text is set, so that setting it does not offer to apply
            row.connect("apply", lambda _row: self._save_credentials())
            row.connect("changed", lambda changed: changed.remove_css_class("error"))
            group.add(row)
        return group

    def _save_credentials(self) -> None:
        """Save the API ID and hash once both are there (and forget them when both are emptied)."""
        api_id, api_hash = self._api_id.get_text().strip(), self._api_hash.get_text().strip()
        if not api_id and not api_hash:
            clear_credentials()
            self.add_toast(Adw.Toast(title="The Telegram API ID and hash were removed."))
            return
        if not api_id or not api_hash:
            return  # the other one is still to be typed
        try:
            credentials = Credentials.parse(api_id, api_hash)
        except ValueError as error:
            (self._api_id if "API ID" in str(error) else self._api_hash).add_css_class("error")
            self.add_toast(Adw.Toast(title=str(error)))
            return
        save_credentials(credentials)
        self.add_toast(Adw.Toast(title="Saved. Now sign in from the Telegram tab."))

    def _browser_group(self, config: AppConfig, downloads: BrowserDownloads) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup(
            title="Browser",
            description="Pages that only show their content after JavaScript runs are read with a real browser.",
        )
        group.add(_switch_row(
            "Use a real browser for JavaScript pages", "Slower, and only used when a page needs it",
            config.use_browser_fallback, "use_browser_fallback",
        ))
        self._browser_row = BrowserRow(downloads, self.add_toast_text)
        self.connect("closed", lambda _dialog: self._browser_row.detach())
        group.add(self._browser_row)
        return group

    def _articles_group(self, config: AppConfig) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup(title="Articles", description="How a run behaves.")
        group.add(_spin_row(
            "Pause between requests (seconds)", "Be kind to the sites you read",
            config.request_delay_seconds, (0, _MAX_DELAY_SECONDS, 0.5), "request_delay_seconds", digits=1,
        ))
        group.add(_switch_row(
            "Follow the site's robots.txt", "Skip pages the site asks bots not to visit",
            config.respect_robots, "respect_robots",
        ))
        return group

    def _notifications_group(self, config: AppConfig) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup(title="Notifications")
        group.add(_switch_row(
            "Notify me when it finishes", "A desktop notification, only when Textrium is not in front",
            config.notify_when_done, "notify_when_done",
        ))
        return group

    def _history_group(self, config: AppConfig) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup(
            title="History",
            description="Each tool keeps its own list of the jobs that ended: Menu > Articles History and "
                        "Menu > Telegram History.",
        )
        group.add(_switch_row(
            "Keep a history of finished jobs", "Lets you run a job again, or open its folder",
            config.history_enabled, "history_enabled",
        ))
        group.add(_spin_row(
            "Jobs to keep", "The oldest are removed first",
            config.history_keep, (MIN_HISTORY_LIMIT, MAX_HISTORY_LIMIT, 10), "history_limit",
        ))
        for title, history, done, body in (
            ("Clear the Articles history", self._articles_history, "Articles history cleared.",
             "The list of finished jobs is removed. The saved articles are not touched."),
            ("Clear the Telegram history", self._telegram_history, "Telegram history cleared.",
             "The list of finished runs is removed. What was saved from the channels is not touched."),
        ):
            clear = Adw.ActionRow(title=title, subtitle="Removes the list only, never what was saved", activatable=True)
            clear.connect(
                "activated", lambda _row, history=history, done=done, body=body: confirm_clear_history(
                    self, lambda: self._clear_history(history, done), body,
                ),
            )
            group.add(clear)
        return group

    def add_toast_text(self, message: str) -> None:
        """Show a short message at the bottom of the dialog."""
        self.add_toast(Adw.Toast(title=message))

    def _clear_history(self, history, done: str) -> None:
        history.clear()
        self.add_toast_text(done)
