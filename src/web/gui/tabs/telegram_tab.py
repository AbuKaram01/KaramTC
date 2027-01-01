# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Telegram tab: sign in once, list the channels to save, and save them, each with its own settings."""

import threading
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from gi.repository import Adw, Gtk

import pending
from tools import TELEGRAM

from ...config import AppConfig, update_saved_config
from ...core.history import TelegramHistory, TelegramHistoryEntry
from ...telegram.auth import Account, current_account, sign_out
from ...telegram import SaveMode
from ...telegram.batch import BatchJob, JobResult
from ...telegram.channels import ChannelProfile, ChannelStore, same_channel, settings_for
from ...telegram.client import has_session, new_client
from ...telegram.credentials import Credentials, load_credentials
from ...telegram.formats import TypeSelection, join_types, split_types
from ...telegram.history import history_entry, profile_from_entry
from ...telegram.problems import describe_error
from ...telegram.runner import AsyncThread
from ..channel_form import ChannelDialog
from ..channel_list import ChannelRow
from ..dispatch import run_on_main_thread
from ..folders import choose_folder, saved_telegram_dir
from ..presentation import display_path
from ..telegram_login import TelegramLoginDialog
from ..telegram_presentation import batch_notification, finish_notification
from ..telegram_results import TelegramResults
from ..telegram_worker import BatchWorker
from .base import Host, show_start, show_stop, tab_page

_NO_CREDENTIALS = "Add your API ID and hash in Telegram Settings first."
_NO_CHANNELS = "Add a channel first."
_NONE_ON = "Turn on at least one channel first."


class TelegramTab(Adw.Bin):
    """Saves the messages and files of the channels in its list, one after the other.

    ``client_factory`` makes the Telegram client from the credentials; tests pass a fake one, and a ``store`` that
    keeps the list somewhere else. Every channel that ends is recorded in ``history`` (when there is one and the user
    keeps a history), and ``on_history_recorded`` is told when something was.
    """

    def __init__(
        self,
        host: Host,
        client_factory: Callable[[Credentials], object] = new_client,
        store: ChannelStore | None = None,
        history: TelegramHistory | None = None,
        on_history_recorded: Callable[[], None] = lambda: None,
    ):
        super().__init__()
        self._host = host
        self._client_factory = client_factory
        self._store = store or ChannelStore()
        self._history = history
        self._on_history_recorded = on_history_recorded
        self._running: dict[str, ChannelProfile] = {}  # the channels of the run under way, as they were at its start
        self._channels: list[ChannelProfile] = self._store.load()
        self._worker: BatchWorker | None = None
        self._busy_account = False
        self._account_check = 0  # which check of the account is the latest: an older answer is ignored
        config = AppConfig.load()
        self._output_dir = saved_telegram_dir(config)

        self._account_row = Adw.ActionRow(title="Telegram account", use_markup=False)
        self._account_button = Gtk.Button(valign=Gtk.Align.CENTER)
        self._account_button.connect("clicked", lambda _button: self._account_action())
        self._account_row.add_suffix(self._account_button)
        self._account_action: Callable[[], None] = lambda: None

        self._channel_group = Adw.PreferencesGroup(title="Channels")
        self._add_button = Gtk.Button(css_classes=["flat"], valign=Gtk.Align.CENTER)
        self._add_button.set_child(Adw.ButtonContent(icon_name="list-add-symbolic", label="Add Channel"))
        self._add_button.connect("clicked", lambda _button: self._open_dialog(None))
        self._channel_group.set_header_suffix(self._add_button)
        self._empty_row = Adw.ActionRow(
            title="No channels yet", subtitle="Press Add Channel to choose one to save.", use_markup=False,
            sensitive=False,
        )
        self._rows: list[Adw.ActionRow] = []

        self._folder = Adw.ActionRow(title="Save to", use_markup=False)
        self._folder.add_suffix(self._folder_button())
        self._show_folder()
        self._folder_group = _group(self._folder)

        self._form = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self._form.append(_group(self._account_row))
        self._form.append(self._channel_group)
        self._form.append(self._folder_group)

        self._results = TelegramResults(on_open_folder=self._open_folder)
        self._action_button = Gtk.Button(halign=Gtk.Align.CENTER)
        self._action_button.connect("clicked", lambda _button: self._on_action_clicked())
        show_start(self._action_button)
        self.set_child(tab_page([self._form, self._action_button, self._results]))

        self._rebuild_channels()
        self.refresh_account()

    @property
    def running(self) -> bool:
        return self._worker is not None

    @property
    def channels(self) -> list[ChannelProfile]:
        """The channels in the list, in order."""
        return list(self._channels)

    def restore_interrupted(self, job: dict) -> bool:
        """Whether a run that a power cut (or a quit) ended can be gone on with: there is nothing to put back here.

        The channels stay in the list and each one remembers how far it got, so Start goes on from there.
        """
        return self._worker is None and bool(self._channels)

    def cancel(self) -> None:
        """Stop the archive that is running, if any (used when the window is closed)."""
        if self._worker is not None:
            self._worker.cancel()

    # --- The account ---

    def refresh_account(self) -> None:
        """Look at the credentials and the session and say who is signed in.

        Call it after the Telegram Settings changed.
        """
        if self._worker is not None or self._busy_account:
            return
        credentials = load_credentials()
        if credentials is None:
            self._show_account(_NO_CREDENTIALS, "Open Settings", lambda: self.activate_action("win.telegram-settings", None))
        elif not has_session():
            self._show_account("Not signed in.", "Sign In…", self._sign_in)
        else:
            self._show_account("Checking your account…", None, None)
            self._account_check += 1
            self._check_account(credentials, self._account_check)

    def _check_account(self, credentials: Credentials, check: int) -> None:
        runner = AsyncThread()

        async def ask():
            return await current_account(self._client_factory(credentials))

        runner.submit(ask()).add_done_callback(
            lambda future: run_on_main_thread(self._account_checked, check, future, runner)
        )

    def _account_checked(self, check: int, future, runner: AsyncThread) -> None:
        threading.Thread(target=runner.close, name="telegram-check-close", daemon=True).start()
        if check != self._account_check:
            return
        try:
            account = future.result()
        except Exception as error:  # noqa: BLE001 - offline, say: the saved session may still be fine
            reason = describe_error(error)
            self._show_account(f"Signed in. (Could not check right now: {reason})", "Sign Out", self._confirm_sign_out)
            return
        if account is None:
            self._show_account("Not signed in.", "Sign In…", self._sign_in)
        else:
            self._show_signed_in(account)

    def _show_signed_in(self, account: Account) -> None:
        who = f"{account.name} ({account.detail})" if account.detail else account.name
        self._show_account(f"Signed in as {who}", "Sign Out", self._confirm_sign_out)

    def _show_account(self, text: str, button: str | None, action: Callable[[], None] | None) -> None:
        self._account_row.set_subtitle(text)
        self._account_button.set_visible(button is not None)
        if button is not None:
            self._account_button.set_label(button)
            self._account_action = action

    def _sign_in(self) -> None:
        credentials = load_credentials()
        if credentials is None:
            self._host.notify(_NO_CREDENTIALS)
            return
        TelegramLoginDialog(
            credentials, self._show_signed_in, client_factory=lambda: self._client_factory(credentials),
        ).present(self.get_root())

    def _confirm_sign_out(self) -> None:
        dialog = Adw.AlertDialog(
            heading="Sign out of Telegram?",
            body="Textrium forgets this account on this computer. The archives you saved stay where they are.",
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("sign-out", "Sign Out")
        dialog.set_response_appearance("sign-out", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.connect("response", lambda _dialog, response: self._sign_out() if response == "sign-out" else None)
        dialog.present(self.get_root())

    def _sign_out(self) -> None:
        credentials = load_credentials()
        if credentials is None:
            return
        self._busy_account = True
        self._show_account("Signing out…", None, None)
        runner = AsyncThread()

        async def leave():
            await sign_out(self._client_factory(credentials))

        runner.submit(leave()).add_done_callback(lambda future: run_on_main_thread(self._signed_out, runner))

    def _signed_out(self, runner: AsyncThread) -> None:
        threading.Thread(target=runner.close, name="telegram-signout-close", daemon=True).start()
        self._busy_account = False
        self.refresh_account()

    # --- The channels ---

    def _rebuild_channels(self) -> None:
        """Show the list as it is now."""
        for row in self._rows:
            self._channel_group.remove(row)
        self._rows.clear()
        if not self._channels:
            self._rows.append(self._empty_row)
        else:
            for profile in self._channels:
                self._rows.append(ChannelRow(
                    profile, self._edit_channel, self._start_one, self._set_enabled, self._confirm_remove,
                ))
        for row in self._rows:
            self._channel_group.add(row)

    def _save_channels(self) -> None:
        try:
            self._store.save(self._channels)
        except OSError as error:
            self._host.notify(f"Could not save the list of channels: {error.strerror or error}")

    def _find(self, profile_id: str) -> ChannelProfile | None:
        return next((profile for profile in self._channels if profile.id == profile_id), None)

    def _open_dialog(self, profile: ChannelProfile | None) -> None:
        extras = split_types(AppConfig.load().telegram_extra_types)
        ChannelDialog(
            profile, extras, self._validate, self._on_saved, self._on_extras_changed,
        ).present(self.get_root())

    def _validate(self, candidate: ChannelProfile) -> str | None:
        """Why a channel cannot be kept in the list: the same channel twice would write into one folder."""
        if any(other.id != candidate.id and same_channel(other.channel, candidate.channel) for other in self._channels):
            return "That channel is already in the list."
        return None

    def _on_saved(self, profile: ChannelProfile) -> None:
        if self._find(profile.id) is None:
            self._channels.append(profile)
        else:
            self._channels = [profile if other.id == profile.id else other for other in self._channels]
        self._save_channels()
        self._rebuild_channels()

    def _on_extras_changed(self, selection: TypeSelection) -> None:
        update_saved_config(telegram_extra_types=join_types(selection.extras))

    def _edit_channel(self, profile_id: str) -> None:
        profile = self._find(profile_id)
        if profile is not None:
            self._open_dialog(profile)

    def _set_enabled(self, profile_id: str, enabled: bool) -> None:
        profile = self._find(profile_id)
        if profile is not None and profile.enabled != enabled:
            self._channels = [p.with_(enabled=enabled) if p.id == profile_id else p for p in self._channels]
            self._save_channels()

    def _confirm_remove(self, profile_id: str) -> None:
        profile = self._find(profile_id)
        if profile is None:
            return
        dialog = Adw.AlertDialog(
            heading=f"Remove {profile.channel}?",
            body="It is taken off the list. What was saved stays where it is.",
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("remove", "Remove")
        dialog.set_response_appearance("remove", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.connect("response", lambda _dialog, response: self._remove(profile_id) if response == "remove" else None)
        dialog.present(self.get_root())

    def _remove(self, profile_id: str) -> None:
        self._channels = [profile for profile in self._channels if profile.id != profile_id]
        self._save_channels()
        self._rebuild_channels()

    # --- The folder ---

    def _folder_button(self) -> Gtk.Button:
        button = Gtk.Button(
            icon_name="folder-open-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Choose a folder",
            css_classes=["flat"],
        )
        button.connect(
            "clicked", lambda _button: choose_folder(self, self._on_folder_chosen, "Save Telegram Archives To"),
        )
        return button

    def _on_folder_chosen(self, folder: Path) -> None:
        self._output_dir = folder
        self._show_folder()
        update_saved_config(telegram_output_dir=str(folder))

    def _show_folder(self) -> None:
        self._folder.set_subtitle(display_path(self._output_dir, Path.home()))

    # --- Running an archive ---

    def _on_action_clicked(self) -> None:
        if self._worker is None:
            self._start([profile for profile in self._channels if profile.enabled], _NONE_ON)
        else:
            self._stop()

    def _start_one(self, profile_id: str) -> None:
        """Save only this channel now, whether or not it is switched on for Start."""
        profile = self._find(profile_id)
        if profile is not None and self._worker is None:
            self._start([profile], _NONE_ON)

    def _start(self, profiles: list[ChannelProfile], nothing: str) -> None:
        credentials = load_credentials()
        if credentials is None:
            self._host.notify(_NO_CREDENTIALS)
            return
        if not has_session():
            self._host.notify("Sign in to Telegram first.")
            self._sign_in()
            return
        if not self._channels:
            self._host.notify(_NO_CHANNELS)
            return
        if not profiles:
            self._host.notify(nothing)
            return
        folder = self._output_dir
        jobs = [BatchJob(profile.id, profile.channel, self._preparer(profile, folder)) for profile in profiles]
        self._running = {profile.id: profile for profile in profiles}
        # Noted for as long as the run lasts: a note still there at the next start means a power cut (or a quit)
        # ended it. Each channel keeps how far it got, so pressing Start goes on from there.
        pending.begin(TELEGRAM, {"channels": [profile.channel for profile in profiles]})
        self._lock(True)
        self._results.start(len(jobs))
        show_stop(self._action_button)
        self._worker = BatchWorker(
            credentials, jobs, self._results.handle, self._on_finished, client_factory=self._client_factory,
        )
        self._worker.start()

    @staticmethod
    def _preparer(profile: ChannelProfile, folder: Path):
        """What makes the settings of ``profile`` when the channel's turn comes (a period counts back from then)."""

        def prepare():
            return settings_for(profile, folder, datetime.now(timezone.utc))

        return prepare

    def _lock(self, locked: bool) -> None:
        """While a run is under way the list and the folder cannot be changed."""
        self._channel_group.set_sensitive(not locked)
        self._folder_group.set_sensitive(not locked)

    def _stop(self) -> None:
        self._worker.cancel()
        self._action_button.set_sensitive(False)
        self._results.show_stopping()

    def _on_finished(self, results: list[JobResult]) -> None:
        self._worker = None
        pending.finish(TELEGRAM)
        self._lock(False)
        show_start(self._action_button)
        self._results.finish(results)
        self._record_in_history(results)
        if AppConfig.load().telegram_notify_when_done:
            if len(results) == 1:
                mode = results[0].settings.mode if results[0].settings is not None else SaveMode.BOTH
                self._host.notify_finished(*finish_notification(results[0].result, mode))
            else:
                self._host.notify_finished(*batch_notification(results))
        self.refresh_account()  # a failure may have ended the session

    def _record_in_history(self, results: list[JobResult]) -> None:
        """Keep a line of the history for each channel that did something, if the user keeps a history."""
        config = AppConfig.load()
        if self._history is None or not config.telegram_history_enabled:
            return
        recorded = False
        for job in results:
            profile = self._running.get(job.job.profile_id)
            entry = history_entry(profile, job) if profile is not None else None
            if entry is not None:
                self._history.add(entry, config.telegram_history_keep)
                recorded = True
        if recorded:
            self._on_history_recorded()

    def use_history_entry(self, entry: TelegramHistoryEntry) -> bool:
        """Open the channel of an entry of the history with the settings it was run with: for editing when the channel
        is in the list already, for adding when it is not. Not while a run is under way."""
        if self._worker is not None:
            self._host.notify("Wait for the current job to finish.")
            return False
        profile = profile_from_entry(entry)
        listed = next((other for other in self._channels if same_channel(other.channel, profile.channel)), None)
        if listed is not None:
            profile = profile.with_(id=listed.id, channel=listed.channel, enabled=listed.enabled)
        self._open_dialog(profile)
        return True

    def _open_folder(self, folder: str) -> None:
        self._host.open_folder(folder)


def _group(*rows: Gtk.Widget) -> Adw.PreferencesGroup:
    group = Adw.PreferencesGroup()
    for row in rows:
        group.add(row)
    return group
