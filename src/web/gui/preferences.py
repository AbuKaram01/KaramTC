# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The settings dialogs of the Articles tool and of the Telegram tool.

Articles Settings: the browser, the pauses of a run, notifications and the history. Telegram Settings: the API ID
and hash, notifications and the history. Every change is saved to the settings file immediately, so the dialogs have
no "Apply" step.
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


def _notifications_group(config: AppConfig, setting: str) -> Adw.PreferencesGroup:
    group = Adw.PreferencesGroup(title="Notifications")
    group.add(_switch_row(
        "Notify me when it finishes",
        "Tells you when a job ends while you are looking at another tool or another window",
        getattr(config, setting), setting,
    ))
    return group


class _SettingsDialog(Adw.PreferencesDialog):
    """What the settings dialogs of the two tools have in common: the toasts, and the History group.

    Args:
        title: The title of the dialog.
        history: The history of the tool (for its "Clear" row).
    """

    def __init__(self, title: str, history: ArticleHistory | TelegramHistory) -> None:
        super().__init__(title=title, search_enabled=False)
        self._history = history

    def add_toast_text(self, message: str) -> None:
        """Show a short message at the bottom of the dialog."""
        self.add_toast(Adw.Toast(title=message))

    def _history_group(
        self, config: AppConfig, menu_entry: str, enabled_setting: str, limit_setting: str, keep: int,
        clear_body: str,
    ) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup(
            title="History", description=f"Menu > {menu_entry} lists the jobs of this tool that ended.",
        )
        group.add(_switch_row(
            "Keep a history of finished jobs", "Lets you run a job again, or open its folder",
            getattr(config, enabled_setting), enabled_setting,
        ))
        group.add(_spin_row(
            "Jobs to keep", "The oldest are removed first",
            keep, (MIN_HISTORY_LIMIT, MAX_HISTORY_LIMIT, 10), limit_setting,
        ))
        clear = Adw.ActionRow(
            title="Clear the history", subtitle="Removes the list only, never what was saved", activatable=True,
        )
        clear.connect(
            "activated", lambda _row: confirm_clear_history(self, self._clear_history, clear_body),
        )
        group.add(clear)
        return group

    def _clear_history(self) -> None:
        self._history.clear()
        self.add_toast_text("History cleared.")


class ArticlesSettingsDialog(_SettingsDialog):
    """Where the user changes how the Articles tab behaves.

    Args:
        downloads: The application's browser download manager, so a download goes on when this dialog is closed.
        history: The history of the Articles tool (for its "Clear" row).
    """

    def __init__(self, downloads: BrowserDownloads, history: ArticleHistory) -> None:
        super().__init__("Articles Settings", history)
        config = AppConfig.load()
        page = Adw.PreferencesPage()
        self.add(page)
        # The browser comes first: it is the one setting a run can depend on, and the welcome guide points here.
        page.add(self._browser_group(config, downloads))
        page.add(self._articles_group(config))
        page.add(_notifications_group(config, "notify_when_done"))
        page.add(self._history_group(
            config, "Articles History", "history_enabled", "history_limit", config.history_keep,
            "The list of finished jobs is removed. The saved articles are not touched.",
        ))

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


class TelegramSettingsDialog(_SettingsDialog):
    """Where the user changes how the Telegram tab behaves.

    Args:
        history: The history of the Telegram tool (for its "Clear" row).
    """

    def __init__(self, history: TelegramHistory) -> None:
        super().__init__("Telegram Settings", history)
        config = AppConfig.load()
        page = Adw.PreferencesPage()
        self.add(page)
        page.add(self._telegram_group())
        page.add(_notifications_group(config, "telegram_notify_when_done"))
        page.add(self._history_group(
            config, "Telegram History", "telegram_history_enabled", "telegram_history_limit",
            config.telegram_history_keep,
            "The list of finished runs is removed. What was saved from the channels is not touched.",
        ))

    def _telegram_group(self) -> Adw.PreferencesGroup:
        """The API ID and hash that Telegram gives every user (free, at my.telegram.org): needed to sign in."""
        group = Adw.PreferencesGroup(
            title="Telegram account",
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
