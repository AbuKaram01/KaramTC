# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Telegram tab, its sign-in window, the Preferences group and the window's two tabs (needs GTK and a display)."""

import itertools
import time
from pathlib import Path
from datetime import date, datetime, timedelta, timezone
from datetime import time as day_time

import pytest

pytest.importorskip("gi")

import web.gui  # noqa: F401,E402  (pins the GTK versions)
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from config import APP_ID  # noqa: E402
from web.config import AppConfig, update_saved_config  # noqa: E402
from web.core.history import ArticleHistory, TelegramHistory, TelegramHistoryEntry, new_entry, new_telegram_entry  # noqa: E402
from ui.history_dialog import HistoryDialog, HistoryRow  # noqa: E402
from web.gui.presentation import describe_history_entry  # noqa: E402
from web.gui.telegram_presentation import describe_telegram_entry, telegram_entry_tooltip  # noqa: E402
from web.gui.channel_form import ChannelDialog, ChannelForm  # noqa: E402
from web.gui.channel_list import ChannelRow  # noqa: E402
from web.gui.date_row import DateRow  # noqa: E402
from web.gui.file_types import FileTypesDialog, FileTypesRow  # noqa: E402
from web.gui.tabs.base import Host  # noqa: E402
from web.gui.tabs.telegram_tab import TelegramTab  # noqa: E402
from web.gui.telegram_login import TelegramLoginDialog  # noqa: E402
from web.gui.telegram_results import TelegramResults  # noqa: E402
from ui.app import OcrApp  # noqa: E402
from ui.main_window import OcrWindow  # noqa: E402
from web.telegram import ArchiveEvent, ArchiveResult, ArchiveSettings, ArchiveStats, EventKind  # noqa: E402
from web.telegram import Outcome, SaveMode  # noqa: E402
from web.telegram.batch import BatchEvent, BatchEventKind, BatchJob, JobResult  # noqa: E402
from web.telegram.channels import ChannelStore, describe_profile, new_profile  # noqa: E402
from web.telegram.history import profile_from_entry  # noqa: E402
from web.telegram.client import session_files  # noqa: E402
from web.telegram.formats import ALL_FORMATS, GROUPS, TypeSelection  # noqa: E402
from web.telegram.period import CHOICES  # noqa: E402
from web.telegram.credentials import (  # noqa: E402
    Credentials,
    credentials_file,
    load_credentials,
    save_credentials,
)
from test_telegram_account import FakeAuthClient  # noqa: E402
from telegram_support import (  # noqa: E402
    FakeMessage,
    ManyChannelsClient,
    SignedInClient,
    document_media,
    photo_media,
)

if Gdk.Display.get_default() is None:
    pytest.skip("needs a display (run under xvfb-run)", allow_module_level=True)

Adw.init()
HASH = "0123456789abcdef0123456789abcdef"
_app_numbers = itertools.count(1)


def pump(condition=lambda: False, timeout=5.0):
    """Run the GTK main loop until ``condition()`` holds or ``timeout`` seconds pass; True when it holds."""
    end = time.monotonic() + timeout
    while not condition() and time.monotonic() < end:
        GLib.MainContext.default().iteration(False)
        time.sleep(0.005)
    return condition()


def walk(widget, kind):
    child = widget.get_first_child()
    while child is not None:
        if isinstance(child, kind):
            yield child
        yield from walk(child, kind)
        child = child.get_next_sibling()


def button_labelled(root, label):
    return next(button for button in walk(root, Gtk.Button) if button.get_label() == label)


def sign_in_for_real():
    """What a finished sign-in leaves on disk: the credentials and a session file."""
    save_credentials(Credentials(1234567, HASH))
    session_files()[0].parent.mkdir(parents=True, exist_ok=True)
    session_files()[0].write_bytes(b"session")


class Recorder:
    """What the tab asks of the window: toasts, desktop notifications and folders to open."""

    def __init__(self):
        self.toasts, self.finished, self.folders = [], [], []

    def host(self):
        return Host(self.toasts.append, lambda title, body: self.finished.append((title, body)), self.folders.append)


@pytest.fixture
def make_tab():
    """A Telegram tab in a window of its own, given a fake client; returns (tab, recorder)."""
    windows = []

    def make(client=None, history=None, on_recorded=lambda: None):
        recorder = Recorder()
        tab = TelegramTab(
            recorder.host(), client_factory=lambda credentials: client or SignedInClient(), history=history,
            on_history_recorded=on_recorded,
        )
        window = Adw.Window(content=tab, default_width=520, default_height=700)
        window.present()
        windows.append(window)
        return tab, recorder

    yield make
    for window in windows:
        window.destroy()


def account_text(tab):
    return tab._account_row.get_subtitle()


def add_channel(tab, channel="@news_channel", **settings):
    """Put a channel in the tab's list, the way the dialog does when the user presses Save."""
    profile = new_profile(channel, **settings)
    tab._on_saved(profile)
    return profile


def channel_rows(tab):
    return [row for row in tab._rows if isinstance(row, ChannelRow)]


# --- the account ---

def test_without_the_api_id_and_hash_the_tab_sends_the_user_to_the_settings(make_tab):
    tab, _recorder = make_tab()
    assert account_text(tab) == "Add your API ID and hash in Telegram Settings first."
    assert tab._account_button.get_label() == "Open Settings"


def test_with_the_api_id_and_hash_but_no_session_the_tab_offers_to_sign_in(make_tab):
    save_credentials(Credentials(1234567, HASH))
    tab, _recorder = make_tab()
    assert account_text(tab) == "Not signed in." and tab._account_button.get_label() == "Sign In…"


def test_a_saved_session_is_checked_and_the_account_is_named(make_tab):
    sign_in_for_real()
    tab, _recorder = make_tab()
    assert pump(lambda: account_text(tab).startswith("Signed in as"))
    assert account_text(tab) == "Signed in as Ali Karam (@ali)" and tab._account_button.get_label() == "Sign Out"


def test_a_saved_session_that_telegram_no_longer_accepts_counts_as_not_signed_in(make_tab):
    sign_in_for_real()
    tab, _recorder = make_tab(SignedInClient(authorized=False))
    assert pump(lambda: account_text(tab) == "Not signed in.")
    assert tab._account_button.get_label() == "Sign In…"


def test_when_telegram_cannot_be_reached_the_session_is_kept_and_the_user_can_still_sign_out(make_tab):
    sign_in_for_real()
    client = SignedInClient()

    async def offline():
        raise ConnectionError("no network")

    client.connect = offline
    tab, _recorder = make_tab(client)
    assert pump(lambda: "Could not reach Telegram" in account_text(tab))
    assert tab._account_button.get_label() == "Sign Out" and session_files()[0].exists()


def test_signing_out_forgets_the_session_on_this_computer(make_tab):
    sign_in_for_real()
    client = SignedInClient()
    tab, _recorder = make_tab(client)
    assert pump(lambda: account_text(tab).startswith("Signed in as"))
    tab._sign_out()
    assert pump(lambda: account_text(tab) == "Not signed in.")
    assert client.logged_out and not session_files()[0].exists()


# --- starting a run ---

def test_start_without_the_api_id_and_hash_says_what_to_do(make_tab):
    tab, recorder = make_tab()
    add_channel(tab)
    tab._action_button.emit("clicked")
    assert recorder.toasts == ["Add your API ID and hash in Telegram Settings first."]
    assert not tab.running


def test_start_without_a_session_asks_the_user_to_sign_in_first(make_tab):
    save_credentials(Credentials(1234567, HASH))
    tab, recorder = make_tab()
    add_channel(tab)
    tab._action_button.emit("clicked")
    assert recorder.toasts == ["Sign in to Telegram first."] and not tab.running
    assert pump(lambda: isinstance(tab.get_root().get_visible_dialog(), TelegramLoginDialog))


def test_the_folder_of_the_archives_is_remembered(make_tab, tmp_path):
    tab, _recorder = make_tab()
    tab._on_folder_chosen(tmp_path)
    assert AppConfig.load().telegram_output_dir == str(tmp_path)
    again, _recorder = make_tab()
    assert again._output_dir == tmp_path


# --- the time period ---

CUSTOM_INDEX = [choice.key for choice in CHOICES].index("custom")
WEEK_INDEX = [choice.key for choice in CHOICES].index("week")


def local_midnight(day):
    """What the tab means by the start of a day: midnight on the clock of this computer, in UTC."""
    return datetime.combine(day, day_time.min).astimezone(timezone.utc)


# --- the date row ---

def test_a_date_row_shows_its_day_and_tells_when_the_user_picks_another():
    picked = []
    row = DateRow("From", date(2026, 1, 3), picked.append)
    assert row.date == date(2026, 1, 3) and row._button.get_label() == "2026-01-03"
    row._calendar.select_day(GLib.DateTime.new_local(2026, 1, 9, 0, 0, 0))
    row._calendar.emit("day-selected")  # what a click on a day in the calendar does
    assert row.date == date(2026, 1, 9) and row._button.get_label() == "2026-01-09" and picked == [date(2026, 1, 9)]
    row._calendar.emit("day-selected")  # the same day again (moving through the months does this): nothing new
    assert picked == [date(2026, 1, 9)]


def test_setting_the_day_of_a_date_row_moves_the_calendar_and_is_not_a_choice_of_the_user():
    picked = []
    row = DateRow("To", date(2026, 1, 3), picked.append)
    row.set_date(date(2026, 2, 14))
    chosen = row._calendar.get_date()
    assert (chosen.get_year(), chosen.get_month(), chosen.get_day_of_month()) == (2026, 2, 14)
    assert row.date == date(2026, 2, 14) and row._button.get_label() == "2026-02-14" and picked == []


# --- the file types ---

def format_named(label):
    return next(format_ for format_ in ALL_FORMATS if format_.label == label)


def dialog_row(dialog, label):
    """The row, the box to tick and the format of one line of the list."""
    return next((row, check, format_) for _group, row, check, format_ in dialog._format_rows if format_.label == label)


def test_the_list_has_a_group_for_every_kind_and_a_line_for_every_format_with_nothing_ticked():
    dialog = FileTypesDialog(TypeSelection(), lambda: None)
    assert [group.get_title() for group in dialog._groups] == [title for title, _formats in GROUPS]
    assert len(dialog._format_rows) == len(ALL_FORMATS)
    assert not any(check.get_active() or check.get_inconsistent() for _g, _r, check, _f in dialog._format_rows)
    assert not dialog._mine.get_visible()  # nothing of the user's own yet
    row, _check, _format = dialog_row(dialog, "JPEG (photos)")
    assert row.get_subtitle() == ".jpg  .jpeg"


def test_ticking_formats_chooses_them_all_and_tells_what_changed():
    told = []
    selection = TypeSelection()
    dialog = FileTypesDialog(selection, lambda: told.append(selection.selected))
    dialog_row(dialog, "PDF")[1].set_active(True)
    dialog_row(dialog, "JPEG (photos)")[1].set_active(True)
    assert selection.selected == frozenset({"pdf", "jpg", "jpeg"}) and len(told) == 2
    dialog_row(dialog, "PDF")[1].set_active(False)
    assert selection.selected == frozenset({"jpg", "jpeg"}) and told[-1] == frozenset({"jpg", "jpeg"})


def test_a_format_with_only_some_extensions_chosen_is_shown_partly_ticked_and_ticking_it_completes_it():
    selection = TypeSelection({"epub"})
    dialog = FileTypesDialog(selection, lambda: None)
    _row, check, format_ = dialog_row(dialog, "E-books")
    assert check.get_inconsistent() and not selection.is_checked(format_)
    check.set_active(True)
    assert selection.is_checked(format_) and not check.get_inconsistent()


def test_what_is_already_chosen_is_ticked_when_the_list_opens():
    dialog = FileTypesDialog(TypeSelection({"pdf", "mp4", "m4v"}), lambda: None)
    assert dialog_row(dialog, "PDF")[1].get_active() and dialog_row(dialog, "MP4")[1].get_active()
    assert not dialog_row(dialog, "MKV")[1].get_active()


def test_a_type_that_is_not_in_the_list_can_be_typed_and_stays_offered():
    told = []
    selection = TypeSelection()
    dialog = FileTypesDialog(selection, lambda: told.append(1))
    dialog._add.set_text("djvu, pdf")
    dialog._add.emit("apply")
    assert selection.selected == frozenset({"djvu", "pdf"}) and selection.extras == ("djvu",) and told == [1]
    assert dialog._mine.get_visible() and [row.get_title() for row, _n, _c in dialog._extra_rows] == [".djvu"]
    assert dialog._extra_rows[0][2].get_active() and dialog_row(dialog, "PDF")[1].get_active()
    assert dialog._add.get_text() == ""  # ready for the next one


def test_something_that_cannot_be_a_file_type_is_not_added_and_what_was_typed_stays_to_correct():
    told = []
    selection = TypeSelection()
    dialog = FileTypesDialog(selection, lambda: told.append(1))
    dialog._add.set_text("a/b")
    dialog._add.emit("apply")
    assert selection.selected == frozenset() and told == [] and dialog._add.get_text() == "a/b"


def test_an_added_type_can_be_unticked_and_removed():
    selection = TypeSelection({"djvu"})
    dialog = FileTypesDialog(selection, lambda: None)
    _row, name, check = dialog._extra_rows[0]
    check.set_active(False)
    assert selection.selected == frozenset() and selection.extras == ("djvu",)
    dialog._forget(name)
    assert selection.extras == () and dialog._extra_rows == [] and not dialog._mine.get_visible()


def test_clear_unticks_everything_so_every_kind_of_file_is_saved_again():
    told = []
    selection = TypeSelection({"pdf", "mp4", "m4v", "djvu"})
    dialog = FileTypesDialog(selection, lambda: told.append(1))
    dialog._clear()
    assert selection.selected == frozenset() and told == [1] and selection.extras == ("djvu",)
    assert not any(check.get_active() for _g, _r, check, _f in dialog._format_rows)
    assert not dialog._extra_rows[0][2].get_active()


def test_the_search_keeps_the_matching_formats_and_hides_the_groups_left_empty():
    dialog = FileTypesDialog(TypeSelection({"djvu"}), lambda: None)
    dialog._search.set_text("mp3")
    dialog._search.emit("search-changed")  # the entry says so a moment after the typing; here, at once
    assert [format_.label for _g, row, _c, format_ in dialog._format_rows if row.get_visible()] == ["MP3"]
    assert [group.get_title() for group in dialog._groups if group.get_visible()] == ["Audio"]
    assert not dialog._extra_rows[0][0].get_visible()  # ".djvu" is not what was searched for
    dialog._search.set_text("MP")  # any part of a name or of an extension, whatever the case
    dialog._search.emit("search-changed")
    visible = {format_.label for _g, row, _c, format_ in dialog._format_rows if row.get_visible()}
    assert {"MP3", "MP4", "Other images"} <= visible and "PDF" not in visible  # "Other images" has bmp
    dialog._search.set_text(".pdf")
    dialog._search.emit("search-changed")
    assert [format_.label for _g, row, _c, format_ in dialog._format_rows if row.get_visible()] == ["PDF"]
    dialog._search.set_text("")
    dialog._search.emit("search-changed")
    assert all(row.get_visible() for _g, row, _c, _f in dialog._format_rows) and dialog._extra_rows[0][0].get_visible()


def test_the_row_of_the_form_says_what_is_chosen_and_follows_the_list():
    told = []
    row = FileTypesRow(TypeSelection(), lambda: told.append(1))
    assert row.get_title() == "File types" and row.get_subtitle() == "All types" and row.selected == frozenset()
    row.selection.set_checked(format_named("MP3"), True)
    row._changed()  # what the list does after a tick
    assert row.get_subtitle() == "mp3" and told == [1] and row.selected == frozenset({"mp3"})


# --- the words ---

# --- the form of one channel ---

CUSTOM_INDEX = [choice.key for choice in CHOICES].index("custom")
WEEK_INDEX = [choice.key for choice in CHOICES].index("week")


def a_full_channel(**changes):
    base = {
        "mode": SaveMode.FILES, "period": "custom", "period_from": "2026-01-03", "period_to": "2026-01-09",
        "file_types": frozenset({"pdf", "djvu"}), "name_words": ("report", "invoice"),
        "text_words": ("sale", "free shipping"),
        "resume": False, "enabled": False,
    }
    return new_profile("@news_channel", **{**base, **changes})


def test_a_new_form_asks_for_everything_in_a_plain_way_and_hides_what_does_not_apply():
    form = ChannelForm(None, ())
    profile = form.profile()
    assert (profile.channel, profile.mode, profile.period, profile.resume, profile.enabled) == (
        "", SaveMode.BOTH, "all", True, True,
    )
    assert profile.file_types == frozenset() and profile.name_words == () and profile.text_words == ()
    assert not form._first_day.get_visible() and not form._last_day.get_visible()  # not a custom range
    assert form._text_filters.get_visible() and form._filters.get_visible()  # text and files
    assert profile.id and form.profile().id != ChannelForm(None, ()).profile().id  # every new channel is its own


def test_a_form_given_a_channel_shows_all_of_it_and_gives_it_back_unchanged():
    channel = a_full_channel()
    form = ChannelForm(channel, ())
    assert form.profile(enabled=False) == channel
    assert form._channel.get_text() == "@news_channel" and form._period.get_selected() == CUSTOM_INDEX
    assert form._first_day.get_visible() and (form._first_day.date, form._last_day.date) == (
        date(2026, 1, 3), date(2026, 1, 9),
    )
    assert form._file_types.get_subtitle() == "pdf, djvu" and form._words.get_text() == "sale, free shipping"
    assert form._name.get_text() == "report, invoice" and not form._resume.get_active()


def test_the_form_keeps_the_id_of_the_channel_it_edits_and_the_choice_to_start_it_or_not():
    channel = a_full_channel()
    form = ChannelForm(channel, ())
    form._channel.set_text("  @other_channel  ")
    changed = form.profile(enabled=True)
    assert changed.id == channel.id and changed.channel == "@other_channel" and changed.enabled


def test_what_to_save_decides_which_limits_are_asked_for():
    form = ChannelForm(None, ())
    form._mode.set_selected(1)  # text only
    assert form._text_filters.get_visible() and not form._filters.get_visible()
    assert form.profile().mode is SaveMode.TEXT
    form._mode.set_selected(2)  # files only
    assert not form._text_filters.get_visible() and form._filters.get_visible()
    assert form.profile().mode is SaveMode.FILES


def test_a_custom_range_shows_the_two_days_which_start_as_the_last_week():
    form = ChannelForm(None, ())
    form._period.set_selected(CUSTOM_INDEX)
    assert form._first_day.get_visible() and form._last_day.get_visible()
    assert form._last_day.date == date.today() and form._first_day.date == date.today() - timedelta(days=7)
    form._period.set_selected(WEEK_INDEX)
    assert not form._first_day.get_visible() and form.profile().period == "week"


def test_a_period_that_means_nothing_in_the_file_is_all_time():
    assert ChannelForm(new_profile("@news_channel", period="fortnight"), ())._selected_period() == "all"


def test_the_file_types_come_with_the_ones_the_user_added_and_tell_when_those_change():
    told = []
    form = ChannelForm(new_profile("@news_channel", file_types=frozenset({"djvu"})), {"fb3"}, told.append)
    assert form._file_types.selection.extras == ("djvu", "fb3")
    form._file_types.selection.add("epub, mobi")
    form._file_types._changed()  # what the list does after a change
    assert told == [form._file_types.selection] and form.profile().file_types == frozenset({"djvu", "epub", "mobi"})


def test_the_words_typed_are_read_as_lists_for_the_texts_and_for_the_file_names():
    form = ChannelForm(None, ())
    form._words.set_text("sale\u060c free shipping; sale")
    form._name.set_text("report, invoice")
    profile = form.profile()
    assert profile.text_words == ("sale", "free shipping") and profile.name_words == ("report", "invoice")
    form._words.set_text(" , ;")
    assert form.profile().text_words == ()


def test_a_channel_that_cannot_be_one_is_flagged_and_explained_and_typing_clears_the_flag():
    form = ChannelForm(None, ())
    form._channel.set_text("not a channel!")
    assert "does not look like" in form.problem() and form._channel.has_css_class("error")
    form._channel.set_text("@news_channel")
    assert not form._channel.has_css_class("error") and form.problem() is None


def test_a_custom_range_that_ends_before_it_starts_is_explained():
    form = ChannelForm(a_full_channel(), ())
    form._first_day.set_date(date(2026, 2, 9))
    assert form.problem() == "The first day is after the last day."
    form._first_day.set_date(date(2026, 1, 3))
    assert form.problem() is None
    form._period.set_selected(0)  # all time: the days do not count
    form._first_day.set_date(date(2026, 2, 9))
    assert form.problem() is None


# --- adding and editing a channel in its dialog ---

def test_the_dialog_says_whether_it_adds_a_channel_or_edits_one():
    assert ChannelDialog(None, (), lambda c: None, lambda c: None).get_title() == "Add Channel"
    assert ChannelDialog(a_full_channel(), (), lambda c: None, lambda c: None).get_title() == "Edit Channel"


def test_pressing_save_hands_over_the_channel_when_it_is_fine():
    saved = []
    dialog = ChannelDialog(None, (), lambda c: None, saved.append)
    dialog.form._channel.set_text("@news_channel")
    dialog.save_button.emit("clicked")
    assert [c.channel for c in saved] == ["@news_channel"] and saved[0].enabled


def test_a_channel_that_cannot_be_kept_is_not_handed_over_and_the_dialog_says_why():
    saved = []
    dialog = ChannelDialog(None, (), lambda c: None, saved.append)
    dialog.form._channel.set_text("nope")
    dialog.save()
    assert saved == [] and dialog.form._channel.has_css_class("error")
    refusing = ChannelDialog(None, (), lambda c: "That channel is already in the list.", saved.append)
    refusing.form._channel.set_text("@news_channel")
    refusing.save()
    assert saved == []


def test_editing_a_channel_keeps_its_id_and_whether_it_is_switched_on():
    saved = []
    channel = a_full_channel(enabled=False)
    dialog = ChannelDialog(channel, (), lambda c: None, saved.append)
    dialog.form._mode.set_selected(1)
    dialog.save()
    assert saved[0].id == channel.id and saved[0].enabled is False and saved[0].mode is SaveMode.TEXT


# --- the list of channels in the tab ---

def test_a_tab_without_channels_says_so_and_asks_to_add_one(make_tab):
    tab, _recorder = make_tab()
    assert tab.channels == [] and channel_rows(tab) == []
    assert tab._empty_row.get_title() == "No channels yet" and tab._empty_row.get_parent() is not None


def test_adding_a_channel_shows_it_with_what_is_saved_from_it_and_keeps_it_for_next_time(make_tab):
    tab, _recorder = make_tab()
    channel = add_channel(tab, "@news_channel", period="week", file_types=frozenset({"pdf"}))
    [row] = channel_rows(tab)
    assert row.get_title() == "@news_channel" and row.get_subtitle() == describe_profile(channel)
    assert row.get_subtitle() == "Text and files · Last 7 days · pdf" and tab._empty_row.get_parent() is None
    assert ChannelStore().load() == [channel]
    again, _recorder = make_tab()
    assert again.channels == [channel] and [r.get_title() for r in channel_rows(again)] == ["@news_channel"]


def test_the_channels_stay_in_the_order_they_were_added_and_editing_one_keeps_its_place(make_tab):
    tab, _recorder = make_tab()
    first, second, third = (add_channel(tab, name) for name in ("@first_channel", "@second_channel", "@third_channel"))
    tab._on_saved(second.with_(mode=SaveMode.TEXT))
    assert [c.channel for c in tab.channels] == ["@first_channel", "@second_channel", "@third_channel"]
    assert tab.channels[1].mode is SaveMode.TEXT and tab.channels[1].id == second.id
    assert [r.get_title() for r in channel_rows(tab)] == [c.channel for c in tab.channels]
    assert third.id == tab.channels[2].id and first.id == tab.channels[0].id


def test_the_same_channel_cannot_be_in_the_list_twice_however_it_is_written(make_tab):
    tab, _recorder = make_tab()
    existing = add_channel(tab, "@news_channel")
    assert tab._validate(new_profile("t.me/news_channel")) == "That channel is already in the list."
    assert tab._validate(new_profile("https://t.me/News_Channel")) is not None
    assert tab._validate(existing.with_(mode=SaveMode.TEXT)) is None  # editing itself is fine
    assert tab._validate(new_profile("@other_channel")) is None


def test_the_switch_of_a_channel_includes_it_or_not_and_is_remembered(make_tab):
    tab, _recorder = make_tab()
    add_channel(tab, "@first_channel")
    add_channel(tab, "@second_channel")
    rows = channel_rows(tab)
    assert all(row.switch.get_active() for row in rows)
    rows[1].switch.set_active(False)
    assert [c.enabled for c in tab.channels] == [True, False]
    assert [c.enabled for c in ChannelStore().load()] == [True, False]
    again, _recorder = make_tab()
    assert [row.switch.get_active() for row in channel_rows(again)] == [True, False]


def test_removing_a_channel_asks_first_and_takes_it_off_the_list_for_good(make_tab):
    tab, _recorder = make_tab()
    keep, gone = add_channel(tab, "@keep_channel"), add_channel(tab, "@gone_channel")
    channel_rows(tab)[1].remove_button.emit("clicked")
    assert pump(lambda: isinstance(tab.get_root().get_visible_dialog(), Adw.AlertDialog))
    dialog = tab.get_root().get_visible_dialog()
    assert "@gone_channel" in dialog.get_heading() and len(tab.channels) == 2  # nothing happened yet
    dialog.force_close()
    tab._remove(gone.id)
    assert tab.channels == [keep] and ChannelStore().load() == [keep] and len(channel_rows(tab)) == 1
    tab._remove(keep.id)
    assert tab.channels == [] and tab._empty_row.get_parent() is not None


def test_the_add_button_opens_the_dialog_and_saving_it_adds_the_channel(make_tab):
    tab, _recorder = make_tab()
    tab._add_button.emit("clicked")
    assert pump(lambda: isinstance(tab.get_root().get_visible_dialog(), ChannelDialog))
    dialog = tab.get_root().get_visible_dialog()
    assert dialog.get_title() == "Add Channel"
    dialog.form._channel.set_text("@brand_new")
    dialog.save()
    assert [c.channel for c in tab.channels] == ["@brand_new"]


def test_pressing_a_channel_opens_it_for_editing_and_saving_changes_it_in_place(make_tab):
    tab, _recorder = make_tab()
    channel = add_channel(tab, "@news_channel")
    channel_rows(tab)[0].emit("activated")
    assert pump(lambda: isinstance(tab.get_root().get_visible_dialog(), ChannelDialog))
    dialog = tab.get_root().get_visible_dialog()
    assert dialog.get_title() == "Edit Channel" and dialog.form._channel.get_text() == "@news_channel"
    dialog.form._mode.set_selected(1)
    dialog.save()
    assert [(c.id, c.mode) for c in tab.channels] == [(channel.id, SaveMode.TEXT)]


def test_the_file_types_the_user_added_are_kept_for_every_channel(make_tab):
    tab, _recorder = make_tab()
    tab._on_extras_changed(TypeSelection({"djvu"}, {"fb3"}))
    assert AppConfig.load().telegram_extra_types == "djvu,fb3"
    tab._open_dialog(None)
    assert pump(lambda: isinstance(tab.get_root().get_visible_dialog(), ChannelDialog))
    assert tab.get_root().get_visible_dialog().form._file_types.selection.extras == ("djvu", "fb3")


def test_a_list_that_cannot_be_saved_is_said_and_stays_in_the_tab(make_tab):
    class Refusing(ChannelStore):
        def save(self, profiles):
            raise OSError(28, "No space left on device")

    recorder = Recorder()
    tab = TelegramTab(recorder.host(), client_factory=lambda c: SignedInClient(), store=Refusing())
    window = Adw.Window(content=tab)
    window.present()
    tab._on_saved(new_profile("@news_channel"))
    assert "Could not save the list of channels: No space left on device" in recorder.toasts[-1]
    assert len(channel_rows(tab)) == 1
    window.destroy()


# --- a run, from the button to the files ---

def started_tab(make_tab, tmp_path, messages, settings=None, **client_options):
    """A tab signed in, saving to ``tmp_path``, with the channel ``@news_channel`` in its list."""
    sign_in_for_real()
    client = SignedInClient(messages)
    for name, value in client_options.items():
        setattr(client, name, value)
    tab, recorder = make_tab(client)
    assert pump(lambda: account_text(tab).startswith("Signed in as"))
    tab._on_folder_chosen(tmp_path)
    add_channel(tab, "@news_channel", **(settings or {}))
    return tab, recorder, client


def test_start_with_no_channel_in_the_list_says_to_add_one(make_tab, tmp_path):
    tab, recorder, _client = started_tab(make_tab, tmp_path, [])
    tab._remove(tab.channels[0].id)
    tab._action_button.emit("clicked")
    assert recorder.toasts[-1] == "Add a channel first." and not tab.running


def test_start_with_every_channel_switched_off_says_to_turn_one_on(make_tab, tmp_path):
    tab, recorder, _client = started_tab(make_tab, tmp_path, [], {"enabled": False})
    tab._action_button.emit("clicked")
    assert recorder.toasts[-1] == "Turn on at least one channel first." and not tab.running


def test_a_run_saves_the_text_and_the_files_and_the_tab_shows_how_it_went(make_tab, tmp_path):
    messages = [
        FakeMessage(id=1, text="first", media=photo_media()),
        FakeMessage(id=2, text="second", media=document_media("report.pdf", size=30)),
    ]
    tab, recorder, _client = started_tab(make_tab, tmp_path, messages)
    tab._action_button.emit("clicked")
    assert tab.running and tab._action_button.get_label() == "Stop"
    assert not tab._channel_group.get_sensitive() and not tab._folder_group.get_sensitive()  # nothing to change now
    assert pump(lambda: not tab.running)
    folder = tmp_path / "news_channel"
    assert sorted(path.name for path in (folder / "files").iterdir()) == ["photo_1.jpg", "report.pdf"]
    assert "first" in (folder / "messages.txt").read_text(encoding="utf-8")
    assert tab._action_button.get_label() == "Start" and tab._channel_group.get_sensitive()
    assert tab._results.stats.files == 2 and tab._results.row_count == 2
    assert tab._results._status.get_text().startswith("Done · Messages 2 · Texts 2 · Files 2")
    assert tab._results._open_button.get_visible()
    tab._results._open_button.emit("clicked")
    assert recorder.folders == [str(folder)]


def test_a_text_only_run_shows_no_file_counts_and_makes_no_files_folder(make_tab, tmp_path):
    messages = [FakeMessage(id=1, text="hello", media=photo_media())]
    tab, _recorder, _client = started_tab(make_tab, tmp_path, messages, {"mode": SaveMode.TEXT})
    tab._action_button.emit("clicked")
    assert pump(lambda: not tab.running)
    assert "Files" not in tab._results._status.get_text() and not (tmp_path / "news_channel" / "files").exists()


def test_a_run_ends_with_a_desktop_notification_when_the_user_asked_for_one(make_tab, tmp_path):
    update_saved_config(telegram_notify_when_done=True)
    tab, recorder, _client = started_tab(make_tab, tmp_path, [FakeMessage(id=1, text="hello")])
    tab._action_button.emit("clicked")
    assert pump(lambda: not tab.running)
    assert recorder.finished == [("Textrium: Done", "Messages 1 · Texts 1 · Files 0 · Skipped 0 · Failed 0")]
    update_saved_config(telegram_notify_when_done=False)
    tab._action_button.emit("clicked")
    assert pump(lambda: not tab.running) and len(recorder.finished) == 1


def test_a_channel_telegram_does_not_know_ends_the_run_with_the_reason(make_tab, tmp_path):
    tab, _recorder, _client = started_tab(make_tab, tmp_path, [FakeMessage(id=1, text="hello")])
    tab._on_saved(tab.channels[0].with_(channel="@no_such_channel"))
    tab._action_button.emit("clicked")
    assert pump(lambda: not tab.running)
    status = tab._results._status.get_text()
    assert status.startswith("Stopped by an error") and "no channel called" in status


def test_a_channel_that_is_not_a_channel_is_reported_when_its_turn_comes(make_tab, tmp_path):
    tab, _recorder, _client = started_tab(make_tab, tmp_path, [FakeMessage(id=1, text="hello")])
    tab._on_saved(tab.channels[0].with_(channel="not a channel!"))
    tab._action_button.emit("clicked")
    assert pump(lambda: not tab.running)
    assert "does not look like" in tab._results._status.get_text()


def test_the_stop_button_ends_a_run_and_keeps_what_was_saved(make_tab, tmp_path):
    messages = [FakeMessage(id=n, text=f"message {n}", media=document_media(f"f{n}.pdf", size=5)) for n in range(1, 40)]
    tab, _recorder, client = started_tab(make_tab, tmp_path, messages, download_delay=0.05)
    tab._action_button.emit("clicked")
    assert pump(lambda: tab._results.stats.messages >= 1 or tab._results.stats.files >= 1)
    tab._action_button.emit("clicked")  # Stop
    assert not tab._action_button.get_sensitive() and tab._results._status.get_text() == "Stopping…"
    assert pump(lambda: not tab.running)
    assert tab._results._status.get_text().startswith("Stopped · ")
    assert not [p for p in (tmp_path / "news_channel" / "files").glob("*.part")]  # nothing half-downloaded


def test_closing_the_window_stops_a_run(make_tab, tmp_path):
    messages = [FakeMessage(id=n, media=document_media(f"f{n}.pdf", size=5)) for n in range(1, 40)]
    tab, _recorder, _client = started_tab(make_tab, tmp_path, messages, download_delay=0.05)
    tab._action_button.emit("clicked")
    tab.cancel()
    assert pump(lambda: not tab.running)


# --- what is chosen for a channel reaches its run ---

def test_a_run_saves_only_the_messages_of_the_chosen_days(make_tab, tmp_path):
    # Midday and the evening of the days around the range, so that the result is the same in every time zone.
    messages = [
        FakeMessage(id=1, text="too early", date=datetime(2026, 1, 8, 12, tzinfo=timezone.utc)),
        FakeMessage(id=2, text="inside", date=datetime(2026, 1, 10, 20, tzinfo=timezone.utc)),
        FakeMessage(id=3, text="too late", date=datetime(2026, 1, 13, 12, tzinfo=timezone.utc)),
    ]
    period = {"period": "custom", "period_from": "2026-01-10", "period_to": "2026-01-11"}
    tab, _recorder, _client = started_tab(make_tab, tmp_path, messages, period)
    tab._action_button.emit("clicked")
    assert pump(lambda: not tab.running)
    written = (tmp_path / "news_channel" / "messages.txt").read_text(encoding="utf-8")
    assert "inside" in written and "too early" not in written and "too late" not in written
    assert tab._results.stats.messages == 1


def test_a_run_saves_only_the_files_of_the_chosen_types(make_tab, tmp_path):
    messages = [
        FakeMessage(id=1, text="report", media=document_media("report.pdf", size=3)),
        FakeMessage(id=2, text="holiday", media=document_media("holiday.mp4", size=4)),
        FakeMessage(id=3, text="a book", media=document_media("book.epub", size=5)),
    ]
    tab, _recorder, _client = started_tab(make_tab, tmp_path, messages, {"file_types": frozenset({"pdf", "epub"})})
    tab._action_button.emit("clicked")
    assert pump(lambda: not tab.running)
    assert sorted(path.name for path in (tmp_path / "news_channel" / "files").iterdir()) == ["book.epub", "report.pdf"]


def test_a_run_saves_only_the_texts_with_the_words(make_tab, tmp_path):
    messages = [
        FakeMessage(id=1, text="Big SALE today"), FakeMessage(id=2, text="Nothing"), FakeMessage(id=3, text="sale"),
    ]
    only_sale = {"mode": SaveMode.TEXT, "text_words": ("sale",)}
    tab, _recorder, _client = started_tab(make_tab, tmp_path, messages, only_sale)
    tab._action_button.emit("clicked")
    assert pump(lambda: not tab.running)
    written = (tmp_path / "news_channel" / "messages.txt").read_text(encoding="utf-8")
    assert "Big SALE today" in written and "Nothing" not in written and tab._results.stats.texts == 2


# --- several channels, each with its own settings ---

def several_channels(make_tab, tmp_path, channels, settings, **client_options):
    """A tab with one channel in its list for every name of ``channels`` (``{name: messages}``)."""
    sign_in_for_real()
    client = ManyChannelsClient(channels)
    for name, value in client_options.items():
        setattr(client, name, value)
    tab, recorder = make_tab(client)
    assert pump(lambda: account_text(tab).startswith("Signed in as"))
    tab._on_folder_chosen(tmp_path)
    for name in channels:
        add_channel(tab, f"@{name}", **settings.get(name, {}))
    return tab, recorder, client


def two_channels():
    return {
        "first_channel": [
            FakeMessage(id=n, text=f"alpha {n}", media=document_media(f"a{n}.pdf", size=n)) for n in (1, 2)
        ],
        "second_channel": [
            FakeMessage(id=n, text=f"beta {n}", media=document_media(f"b{n}.mp3", size=n)) for n in (1, 2)
        ],
    }


def test_start_saves_every_channel_that_is_on_each_with_its_own_settings(make_tab, tmp_path):
    settings = {
        "first_channel": {"mode": SaveMode.TEXT, "text_words": ("alpha 2",)},
        "second_channel": {"mode": SaveMode.FILES},
    }
    tab, _recorder, client = several_channels(make_tab, tmp_path, two_channels(), settings)
    tab._action_button.emit("clicked")
    assert pump(lambda: not tab.running)
    first = (tmp_path / "first_channel" / "messages.txt").read_text(encoding="utf-8")
    assert "alpha 2" in first and "alpha 1" not in first and not (tmp_path / "first_channel" / "files").exists()
    assert sorted(p.name for p in (tmp_path / "second_channel" / "files").iterdir()) == ["b1.mp3", "b2.mp3"]
    assert client.opened == ["first_channel", "second_channel"]


def test_the_tab_says_which_channel_is_under_way_and_ends_with_a_line_for_each(make_tab, tmp_path):
    tab, _recorder, _client = several_channels(make_tab, tmp_path, two_channels(), {})
    seen = []
    original = tab._results.handle
    tab._results.handle = lambda event: (seen.append(tab._results._status.get_text()), original(event))[1]
    tab._action_button.emit("clicked")
    assert pump(lambda: not tab.running)
    assert any(text.startswith("Channel 1 of 2 · @first_channel · ") for text in seen)
    assert tab._results._status.get_text().startswith("2 channels: 2 done · Messages 4 · Texts 4 · Files 4")
    lines = [row for row in tab._results._rows if row.get_title() in ("@first_channel", "@second_channel")]
    assert len(lines) == 2 and all(row.get_subtitle().startswith("Done · ") for row in lines)
    assert not tab._results._open_button.get_visible()  # each channel has its own button


def test_each_channels_line_opens_the_folder_of_that_channel(make_tab, tmp_path):
    tab, recorder, _client = several_channels(make_tab, tmp_path, two_channels(), {})
    tab._action_button.emit("clicked")
    assert pump(lambda: not tab.running)
    by_title = {row.get_title(): row for row in tab._results._rows if row.get_title().startswith("@")}
    for title in ("@second_channel", "@first_channel"):
        button = next(walk(by_title[title], Gtk.Button))
        button.emit("clicked")
    assert recorder.folders == [str(tmp_path / "second_channel"), str(tmp_path / "first_channel")]


def test_the_rows_of_a_file_say_which_channel_they_belong_to_when_there_are_several(make_tab, tmp_path):
    tab, _recorder, _client = several_channels(make_tab, tmp_path, two_channels(), {})
    tab._action_button.emit("clicked")
    assert pump(lambda: not tab.running)
    files = [row for row in tab._results._rows if row.get_title().endswith((".pdf", ".mp3"))]
    assert len(files) == 4 and all(row.get_subtitle().startswith("@") for row in files)


def test_only_the_channels_that_are_on_are_saved_and_the_one_pressed_runs_even_when_off(make_tab, tmp_path):
    channels = {**two_channels(), "third_channel": two_channels()["first_channel"]}
    tab, _recorder, client = several_channels(make_tab, tmp_path, channels, {})
    tab._set_enabled(tab.channels[1].id, False)
    tab._action_button.emit("clicked")
    assert pump(lambda: not tab.running)
    assert client.opened == ["first_channel", "third_channel"]
    channel_rows(tab)[1].run_button.emit("clicked")  # the one that is off, by its own button
    assert tab.running and pump(lambda: not tab.running)
    assert client.opened[-1] == "second_channel" and len(client.opened) == 3


def test_a_channel_that_fails_does_not_stop_the_others_and_the_tab_says_how_many_did(make_tab, tmp_path):
    channels = two_channels()
    tab, _recorder, client = several_channels(make_tab, tmp_path, channels, {})
    tab._on_saved(tab.channels[0].with_(channel="@missing_channel"))
    tab._action_button.emit("clicked")
    assert pump(lambda: not tab.running)
    assert tab._results._status.get_text().startswith("2 channels: 1 done, 1 failed")
    failed = next(row for row in tab._results._rows if row.get_title() == "@missing_channel")
    assert "no channel called" in failed.get_subtitle()
    assert sorted(p.name for p in (tmp_path / "second_channel" / "files").iterdir()) == ["b1.mp3", "b2.mp3"]


def test_stopping_a_run_of_several_channels_leaves_the_rest_not_started(make_tab, tmp_path):
    channels = {name: [FakeMessage(id=n, text="x", media=document_media(f"f{n}.pdf", size=5)) for n in range(1, 30)]
                for name in ("first_channel", "second_channel", "third_channel")}
    tab, _recorder, client = several_channels(make_tab, tmp_path, channels, {}, download_delay=0.05)
    tab._action_button.emit("clicked")
    assert pump(lambda: tab._results.stats.files >= 1)
    tab._action_button.emit("clicked")  # Stop
    assert pump(lambda: not tab.running)
    assert client.opened == ["first_channel"]
    assert tab._results._status.get_text().startswith("3 channels: 1 stopped, 2 not started")
    waiting = [r for r in tab._results._rows if r.get_title() in ("@second_channel", "@third_channel")]
    assert len(waiting) == 2 and all(row.get_subtitle() == "Not started" for row in waiting)


def test_the_notification_of_a_run_of_several_channels_says_how_they_ended(make_tab, tmp_path):
    update_saved_config(telegram_notify_when_done=True)
    tab, recorder, _client = several_channels(make_tab, tmp_path, two_channels(), {})
    tab._action_button.emit("clicked")
    assert pump(lambda: not tab.running)
    body = "Messages 4 · Texts 4 · Files 4 · Skipped 0 · Failed 0"
    assert recorder.finished == [("Textrium: 2 channels: 2 done", body)]


def test_a_channel_goes_on_from_where_it_stopped_whatever_the_others_do(make_tab, tmp_path):
    tab, _recorder, _client = several_channels(make_tab, tmp_path, two_channels(), {})
    tab._action_button.emit("clicked")
    assert pump(lambda: not tab.running)
    tab._action_button.emit("clicked")  # again: nothing is new
    assert pump(lambda: not tab.running)
    assert tab._results.stats.files == 0 and tab._results.stats.texts == 0


# --- the results ---

def fake_job(label="@news_channel", mode=SaveMode.BOTH, folder="/tmp/x/news_channel"):
    settings = ArchiveSettings(label, mode, Path(folder) / "messages.txt", Path(folder) / "files")
    return BatchJob("id", label, lambda: settings), settings


def test_the_results_list_keeps_only_the_latest_rows_and_the_counts_are_always_current():
    results = TelegramResults(on_open_folder=lambda folder: None)
    job, settings = fake_job(mode=SaveMode.FILES)
    results.start(1)
    results.handle(BatchEvent(BatchEventKind.STARTED, 0, 1, job, settings))
    for number in range(1, 351):
        event = ArchiveEvent(EventKind.SAVED, f"file{number}.pdf", "1.0 KB", ArchiveStats(files=number))
        results.handle(BatchEvent(BatchEventKind.EVENT, 0, 1, job, settings, event=event))
    progress = ArchiveEvent(EventKind.PROGRESS, stats=ArchiveStats(messages=500, files=350))
    results.handle(BatchEvent(BatchEventKind.EVENT, 0, 1, job, settings, event=progress))
    assert results.row_count == 300 and results.stats.messages == 500
    assert "Messages 500" in results._status.get_text() and "Files 350" in results._status.get_text()


def test_starting_again_clears_the_old_rows_and_counts():
    results = TelegramResults(on_open_folder=lambda folder: None)
    job, settings = fake_job()
    results.start(1)
    failure = ArchiveEvent(EventKind.FAILED, "a.pdf", "disk full", ArchiveStats(failed=1))
    results.handle(BatchEvent(BatchEventKind.EVENT, 0, 1, job, settings, event=failure))
    assert results.row_count == 1 and results.stats.failed == 1
    results.start(3)
    assert results.row_count == 0 and results.stats == ArchiveStats()


def test_the_counts_of_several_channels_are_added_up():
    results = TelegramResults(on_open_folder=lambda folder: None)
    first, first_settings = fake_job("@first_channel")
    second, second_settings = fake_job("@second_channel", folder="/tmp/x/second_channel")
    results.start(2)
    for index, (job, settings, count) in enumerate(((first, first_settings, 3), (second, second_settings, 5))):
        results.handle(BatchEvent(BatchEventKind.STARTED, index, 2, job, settings))
        assert results._status.get_text().startswith(f"Channel {index + 1} of 2 · {job.label} · ")
        stats = ArchiveStats(messages=count, texts=count)
        progress = ArchiveEvent(EventKind.PROGRESS, stats=stats)
        results.handle(BatchEvent(BatchEventKind.EVENT, index, 2, job, settings, event=progress))
        assert results.stats.messages == sum((3, 5)[: index + 1])
        done = ArchiveResult(Outcome.DONE, stats)
        results.handle(BatchEvent(BatchEventKind.FINISHED, index, 2, job, settings, result=done))
    assert results.stats.texts == 8 and results.row_count == 2


def test_a_channel_that_never_said_how_it_ended_gets_its_line_when_the_run_is_over():
    results = TelegramResults(on_open_folder=lambda folder: None)
    job, _settings = fake_job("@first_channel")
    other, _other_settings = fake_job("@second_channel")
    results.start(2)
    failed = ArchiveResult(Outcome.FAILED, ArchiveStats(), "You are not signed in to Telegram.")
    results.finish([JobResult(job, failed, True), JobResult(other, failed, True)])
    assert results.row_count == 2 and results._status.get_text().startswith("2 channels: 2 failed")
    assert not results._spinner.get_visible()

# --- signing in ---

@pytest.fixture
def make_login():
    dialogs = []

    def make(client, signed_in):
        window = Adw.Window(default_width=520, default_height=700)
        window.present()
        dialog = TelegramLoginDialog(Credentials(1234567, HASH), signed_in, client_factory=lambda: client)
        dialog.present(window)
        dialogs.append((window, dialog))
        return dialog

    yield make
    for window, dialog in dialogs:
        dialog.force_close()
        window.destroy()


def visible_page(dialog):
    return dialog._stack.get_visible_child_name()


def test_signing_in_goes_from_the_phone_to_the_code_and_then_is_done(make_login):
    accounts = []
    client = FakeAuthClient()
    dialog = make_login(client, accounts.append)
    assert visible_page(dialog) == "phone"
    dialog._phone.set_text("+20 100 123 4567")
    button_labelled(dialog, "Send Code").emit("clicked")
    assert pump(lambda: visible_page(dialog) == "code")
    dialog._code.set_text("12345")
    button_labelled(dialog, "Sign In").emit("clicked")
    assert pump(lambda: len(accounts) == 1)
    assert accounts[0].name == "Ali Karam" and ("send_code", "+201001234567") in client.calls


def test_an_account_with_a_password_gets_a_third_step(make_login):
    accounts = []
    dialog = make_login(FakeAuthClient(password_needed=True), accounts.append)
    dialog._phone.set_text("+201001234567")
    dialog._send_code()
    assert pump(lambda: visible_page(dialog) == "code")
    dialog._code.set_text("12345")
    dialog._enter_code()
    assert pump(lambda: visible_page(dialog) == "password")
    dialog._password.set_text("secret")
    dialog._enter_password()
    assert pump(lambda: len(accounts) == 1)


def test_a_wrong_code_is_explained_and_can_be_corrected(make_login):
    accounts = []
    dialog = make_login(FakeAuthClient(), accounts.append)
    dialog._phone.set_text("+201001234567")
    dialog._send_code()
    assert pump(lambda: visible_page(dialog) == "code")
    dialog._code.set_text("00000")
    dialog._enter_code()
    assert pump(lambda: dialog._error.get_visible())
    assert "code is not right" in dialog._error.get_text() and accounts == [] and visible_page(dialog) == "code"
    dialog._code.set_text("12345")
    dialog._enter_code()
    assert pump(lambda: len(accounts) == 1)


def test_a_wrong_password_is_explained(make_login):
    dialog = make_login(FakeAuthClient(password_needed=True), lambda account: None)
    dialog._phone.set_text("+201001234567")
    dialog._send_code()
    assert pump(lambda: visible_page(dialog) == "code")
    dialog._code.set_text("12345")
    dialog._enter_code()
    assert pump(lambda: visible_page(dialog) == "password")
    dialog._password.set_text("wrong")
    dialog._enter_password()
    assert pump(lambda: dialog._error.get_visible()) and "password is not right" in dialog._error.get_text()


def test_empty_fields_are_asked_for_before_telegram_is_bothered(make_login):
    client = FakeAuthClient()
    dialog = make_login(client, lambda account: None)
    dialog._send_code()
    assert dialog._error.get_text() == "Enter your phone number." and client.calls == []
    dialog._show("code")
    dialog._enter_code()
    assert dialog._error.get_text() == "Enter the code Telegram sent you."
    dialog._show("password")
    dialog._enter_password()
    assert dialog._error.get_text() == "Enter the password."


def test_while_a_step_runs_the_buttons_wait_and_a_slow_answer_is_not_lost(make_login):
    client = FakeAuthClient()
    original = client.send_code_request

    async def slow(phone):
        import asyncio

        await asyncio.sleep(0.2)
        return await original(phone)

    client.send_code_request = slow
    dialog = make_login(client, lambda account: None)
    dialog._phone.set_text("+201001234567")
    dialog._send_code()
    assert not button_labelled(dialog, "Send Code").get_sensitive() and dialog._spinner.get_visible()
    assert pump(lambda: visible_page(dialog) == "code") and button_labelled(dialog, "Sign In").get_sensitive()


def test_the_phone_can_be_changed_after_asking_for_the_code(make_login):
    dialog = make_login(FakeAuthClient(), lambda account: None)
    dialog._phone.set_text("+201001234567")
    dialog._send_code()
    assert pump(lambda: visible_page(dialog) == "code")
    button_labelled(dialog, "Use Another Number").emit("clicked")
    assert visible_page(dialog) == "phone" and not dialog._error.get_visible()


# --- Preferences ---

def preferences_dialog():
    from web.gui.browser_download import BrowserDownloads
    from web.gui.preferences import TelegramSettingsDialog

    return TelegramSettingsDialog(TelegramHistory())


def test_valid_credentials_typed_in_preferences_are_saved():
    dialog = preferences_dialog()
    dialog._api_id.set_text("1234567")
    dialog._api_hash.set_text(HASH.upper())
    dialog._save_credentials()
    assert load_credentials() == Credentials(1234567, HASH)


@pytest.mark.parametrize(
    ("api_id", "api_hash", "flagged"),
    [("abc", HASH, "id"), ("123", "tooshort", "hash"), ("0", HASH, "id")],
)
def test_wrong_credentials_are_flagged_and_not_saved(api_id, api_hash, flagged):
    dialog = preferences_dialog()
    dialog._api_id.set_text(api_id)
    dialog._api_hash.set_text(api_hash)
    dialog._save_credentials()
    row = dialog._api_id if flagged == "id" else dialog._api_hash
    assert row.has_css_class("error") and load_credentials() is None
    row.set_text(row.get_text() + "1")  # typing again clears the flag
    assert not row.has_css_class("error")


def test_nothing_is_saved_until_both_the_id_and_the_hash_are_typed():
    dialog = preferences_dialog()
    dialog._api_id.set_text("1234567")
    dialog._save_credentials()
    assert not credentials_file().exists()


def test_emptying_both_fields_removes_the_saved_credentials():
    save_credentials(Credentials(42, HASH))
    dialog = preferences_dialog()
    assert dialog._api_id.get_text() == "42" and dialog._api_hash.get_text() == HASH
    dialog._api_id.set_text("")
    dialog._api_hash.set_text("")
    dialog._save_credentials()
    assert load_credentials() is None


# --- the window and its two web tabs ---

ARTICLES_TAB, TELEGRAM_TAB = "articles", "telegram"


@pytest.fixture
def make_window():
    created = []

    def make():
        app = OcrApp()
        # Its own names: another test file takes "...Test1" and so on, and a session bus (CI has one) refuses a
        # second application at the same path.
        app.set_application_id(f"{APP_ID}.WebTabsTest{next(_app_numbers)}")
        app.set_flags(Gio.ApplicationFlags.NON_UNIQUE)
        assert app.register(None)
        window = OcrWindow(application=app)
        window.present()
        created.append(window)
        return app, window

    yield make
    for window in created:
        if window._state_save_id:
            GLib.source_remove(window._state_save_id)
        window.destroy()


def visible_tab(window):
    return window._tab_stack.get_visible_child_name()


def test_the_window_has_an_articles_tab_and_a_telegram_tab_after_the_three_others(make_window):
    _app, window = make_window()
    assert list(window._tab_buttons) == ["pdf", "image", "media", ARTICLES_TAB, TELEGRAM_TAB]
    labels = [window._tab_contents[tab].get_label() for tab in (ARTICLES_TAB, TELEGRAM_TAB)]
    assert labels == ["Articles", "Telegram"]


def test_the_two_web_tabs_are_built_only_when_they_are_first_opened(make_window):
    _app, window = make_window()
    assert (window._web.articles_tab, window._web.telegram_tab) == (None, None)
    window._select_tab(ARTICLES_TAB)
    assert window._web.articles_tab is not None and window._web.telegram_tab is None
    assert window._tab_stack.get_child_by_name(ARTICLES_TAB).get_child() is window._web.articles_tab
    window._select_tab(TELEGRAM_TAB)
    assert window._web.telegram_tab is not None
    assert window._tab_stack.get_child_by_name(TELEGRAM_TAB).get_child() is window._web.telegram_tab
    articles = window._web.articles_tab
    window._select_tab("pdf")
    window._select_tab(ARTICLES_TAB)
    assert window._web.articles_tab is articles                    # built once


def test_the_telegram_tab_does_not_look_at_the_account_until_it_is_opened(make_window, monkeypatch):
    save_credentials(Credentials(1234567, HASH))
    looked = []
    monkeypatch.setattr(TelegramTab, "refresh_account", lambda self: looked.append(self))
    _app, window = make_window()
    assert looked == []                                        # a signed-in user who only reads PDFs is left alone
    window._select_tab(TELEGRAM_TAB)
    assert len(looked) >= 1


def test_the_tab_that_was_open_is_remembered_for_the_next_start(make_window):
    _app, window = make_window()
    window._select_tab(TELEGRAM_TAB)
    _app, again = make_window()
    assert visible_tab(again) == TELEGRAM_TAB
    assert again._web.telegram_tab is not None                     # a remembered web tab is built at start-up


def test_a_saved_tab_that_does_not_exist_falls_back_to_the_first_tab(make_window):
    import settings

    settings.set("last_tab", "nonsense")
    _app, window = make_window()
    assert visible_tab(window) == "pdf"


def test_using_an_entry_of_the_history_shows_the_articles_tab(make_window, tmp_path):
    _app, window = make_window()
    window._select_tab(TELEGRAM_TAB)
    entry = new_entry(("https://a.com/1", "https://b.com/2"), str(tmp_path), 2, 0, 0, "done")
    assert window._web.use_history_entry(entry) is True
    assert visible_tab(window) == ARTICLES_TAB
    assert window._web.articles_tab._form.links == ("https://a.com/1", "https://b.com/2")


def test_using_a_channels_run_from_the_history_shows_the_telegram_tab_with_the_channel_open(make_window):
    _app, window = make_window()
    assert visible_tab(window) == "pdf"
    entry = new_telegram_entry("@news_channel", "/data/news_channel", "done", (3, 2, 1, 0, 0), {"mode": "text"})
    assert window._web.use_history_entry(entry) is True
    assert visible_tab(window) == TELEGRAM_TAB
    assert pump(lambda: isinstance(window.get_visible_dialog(), ChannelDialog))
    dialog = window.get_visible_dialog()
    assert dialog.get_title() == "Add Channel" and dialog.form._channel.get_text() == "@news_channel"
    assert dialog.form.profile().mode is SaveMode.TEXT


def test_the_window_gives_each_web_tab_its_own_history(make_window):
    app, window = make_window()
    window._select_tab(TELEGRAM_TAB)
    assert window._web.telegram_tab._history is app.histories[TELEGRAM_TAB]
    window._select_tab(ARTICLES_TAB)
    assert window._web.articles_tab._history is app.histories[ARTICLES_TAB]
    assert app.histories[TELEGRAM_TAB] is not app.histories[ARTICLES_TAB]
    assert isinstance(app.histories[TELEGRAM_TAB], TelegramHistory) and isinstance(app.histories[ARTICLES_TAB], ArticleHistory)


def test_a_web_tab_tells_its_own_history_dialog_when_it_grows_and_not_the_other(make_window):
    _app, window = make_window()
    window._select_tab(TELEGRAM_TAB)
    window._web.open_history(TELEGRAM_TAB)
    refreshed = []
    dialog = window._web._history_dialogs[TELEGRAM_TAB]
    dialog.refresh = lambda: refreshed.append(TELEGRAM_TAB)
    window._web._refresh_history_dialog(TELEGRAM_TAB)
    window._web._refresh_history_dialog(ARTICLES_TAB)          # that one is not open
    assert refreshed == [TELEGRAM_TAB]


@pytest.mark.parametrize("tool, title", [
    ("articles", "Articles History"), ("telegram", "Telegram History"),
])
def test_the_history_menu_entry_of_a_web_tool_opens_its_history_once(make_window, tool, title):
    _app, window = make_window()
    window.lookup_action(f"{tool}-history").activate(None)
    assert pump(lambda: isinstance(window.get_visible_dialog(), HistoryDialog))
    dialog = window.get_visible_dialog()
    assert dialog.get_title() == title
    window.lookup_action(f"{tool}-history").activate(None)
    assert window._web._history_dialogs[tool] is dialog             # the menu does not open a second copy
    pump(timeout=0.7)                                          # a dialog that is still opening ignores close()
    dialog.close()
    assert pump(lambda: window._web._history_dialogs[tool] is None)


@pytest.mark.parametrize("tool, title", [("articles", "Articles Settings"), ("telegram", "Telegram Settings")])
def test_the_settings_menu_entry_of_a_web_tab_opens_its_dialog_once(make_window, tool, title):
    app, window = make_window()
    window.lookup_action(f"{tool}-settings").activate(None)
    assert pump(lambda: isinstance(window.get_visible_dialog(), Adw.PreferencesDialog))
    dialog = window.get_visible_dialog()
    assert dialog.get_title() == title
    window.lookup_action(f"{tool}-settings").activate(None)
    assert window._web._settings_dialogs[tool] is dialog
    pump(timeout=0.7)                                          # a dialog that is still opening ignores close()
    dialog.close()
    assert pump(lambda: window._web._settings_dialogs[tool] is None)


def test_the_telegram_tab_opens_the_settings_when_there_are_no_credentials(make_window):
    _app, window = make_window()
    window._select_tab(TELEGRAM_TAB)
    tab = window._web.telegram_tab
    assert tab._account_row.get_subtitle() == "Add your API ID and hash in Telegram Settings first."
    assert tab._account_button.get_label() == "Open Settings"
    tab._account_button.emit("clicked")
    assert pump(lambda: window._web._settings_dialogs["telegram"] is not None)


def test_changing_the_credentials_in_the_settings_is_noticed_by_the_telegram_tab(make_window):
    _app, window = make_window()
    window._select_tab(TELEGRAM_TAB)
    tab = window._web.telegram_tab
    assert tab._account_row.get_subtitle() == "Add your API ID and hash in Telegram Settings first."
    save_credentials(Credentials(1234567, HASH))
    window._web._on_settings_closed(TELEGRAM_TAB)
    assert tab._account_row.get_subtitle() == "Not signed in."


def test_quitting_while_a_web_job_runs_asks_first(make_window, monkeypatch):
    _app, window = make_window()
    window._select_tab(ARTICLES_TAB)
    window._select_tab(TELEGRAM_TAB)
    assert window._running_job() is None
    assert window._on_close_request() is False                 # nothing runs: the window closes

    monkeypatch.setattr(type(window._web.articles_tab), "running", property(lambda self: True))
    heading, body = window._running_job()
    assert heading == "Job still running" and "Articles are still being saved" in body
    assert window._on_close_request() is True                  # held until the dialog is answered
    assert pump(lambda: isinstance(window.get_visible_dialog(), Adw.AlertDialog))

    monkeypatch.setattr(type(window._web.articles_tab), "running", property(lambda self: False))
    monkeypatch.setattr(type(window._web.telegram_tab), "running", property(lambda self: True))
    heading, body = window._running_job()
    assert heading == "Job still running" and "Telegram channel is still being saved" in body


def test_confirming_the_quit_stops_both_web_jobs_before_the_application_quits(make_window, monkeypatch):
    app, window = make_window()
    window._select_tab(ARTICLES_TAB)
    window._select_tab(TELEGRAM_TAB)
    calls = []
    monkeypatch.setattr(type(window._web.articles_tab), "cancel", lambda self: calls.append("articles"))
    monkeypatch.setattr(type(window._web.telegram_tab), "cancel", lambda self: calls.append("telegram"))
    monkeypatch.setattr(app, "quit", lambda: calls.append("quit"))
    window._quit()
    assert calls == ["articles", "telegram", "quit"]


def test_a_finished_web_job_is_told_by_a_desktop_notification_only_when_the_window_is_not_in_front(
    make_window, monkeypatch,
):
    app, window = make_window()
    sent = []
    monkeypatch.setattr(app, "send_notification", lambda notification_id, notification: sent.append(notification_id))
    window._select_tab(ARTICLES_TAB)
    monkeypatch.setattr(window, "is_active", lambda: True)
    window._notify_finished(ARTICLES_TAB, "Textrium: Done", "Saved 1")
    assert sent == []                                   # the user is looking at it
    monkeypatch.setattr(window, "is_active", lambda: False)
    window._notify_finished(ARTICLES_TAB, "Textrium: Done", "Saved 1")
    assert sent == ["job-finished-articles"]
    assert app.lookup_action("show-tool") is not None   # what a click on the notification runs


def test_a_web_tab_whose_packages_are_missing_shows_the_install_page_and_works_after_a_check(
    make_window, monkeypatch,
):
    import builtins

    real_import = builtins.__import__

    def without_telethon(name, *args, **kwargs):
        if name == "telethon" or name.startswith("telethon."):
            raise ImportError("No module named 'telethon'")
        return real_import(name, *args, **kwargs)

    import sys

    for loaded in [name for name in sys.modules if name == "telethon" or name.startswith("telethon.")
                   or name.startswith("web.gui.tabs.telegram_tab") or name.startswith("web.telegram.client")]:
        monkeypatch.delitem(sys.modules, loaded)
    monkeypatch.setattr(builtins, "__import__", without_telethon)
    _app, window = make_window()
    window._select_tab(TELEGRAM_TAB)
    assert window._web.telegram_tab is None
    page = window._tab_stack.get_child_by_name(TELEGRAM_TAB).get_child()
    texts = [label.get_label() for label in walk(page, Gtk.Label)]
    assert any("telethon" in text for text in texts)
    assert window._web.use_history_entry(
        new_telegram_entry("@news_channel", "/data/news_channel", "done", (3, 2, 1, 0, 0), {"mode": "text"})
    ) is False                                                 # no tab to put the channel in: said, not crashed

    monkeypatch.setattr(builtins, "__import__", real_import)   # the user installed the package
    window._web._recheck(TELEGRAM_TAB)
    assert window._web.telegram_tab is not None
    assert window._tab_stack.get_child_by_name(TELEGRAM_TAB).get_child() is window._web.telegram_tab


# --- the words the tab shows ---

def test_the_welcome_guide_tells_about_the_web_tabs():
    from ui.welcome import _FEATURES, _SETUP_STEPS

    assert [title for _icon, title, _text in _FEATURES][2:4] == ["Web articles", "Telegram channels"]
    assert any("Telegram account" == title for _icon, title, _text in _SETUP_STEPS)


def test_what_each_event_shows_in_the_results_list():
    from web.gui.telegram_presentation import describe_archive_event

    saved = describe_archive_event(ArchiveEvent(EventKind.SAVED, "report.pdf", "1.5 MB"))
    failed = describe_archive_event(ArchiveEvent(EventKind.FAILED, "x.mp4", "Could not write the file: disk full"))
    notice = describe_archive_event(ArchiveEvent(EventKind.NOTICE, "Telegram asked to wait 30 seconds."))
    assert (saved.title, saved.subtitle, saved.icon_name) == ("report.pdf", "1.5 MB", "object-select-symbolic")
    assert failed.icon_name == "dialog-warning-symbolic" and "disk full" in failed.subtitle
    assert notice.title.startswith("Telegram asked to wait")
    assert describe_archive_event(ArchiveEvent(EventKind.PROGRESS)) is None  # counts only: no row


@pytest.mark.parametrize(
    ("mode", "shown"),
    [
        (SaveMode.BOTH, "Messages 40 · Texts 38 · Files 5 · Skipped 2 · Failed 1"),
        (SaveMode.TEXT, "Messages 40 · Texts 38"),
        (SaveMode.FILES, "Messages 40 · Files 5 · Skipped 2 · Failed 1"),
    ],
)
def test_the_counts_name_only_what_the_mode_saves(mode, shown):
    from web.gui.telegram_presentation import summarize_stats

    assert summarize_stats(ArchiveStats(messages=40, texts=38, files=5, skipped=2, failed=1), mode) == shown


def test_how_a_run_ended_is_told_in_one_line_and_in_the_notification():
    from web.gui.telegram_presentation import finish_headline, finish_notification
    from web.telegram import ArchiveResult, Outcome

    stats = ArchiveStats(messages=3, texts=3)
    done = ArchiveResult(Outcome.DONE, stats)
    stopped = ArchiveResult(Outcome.STOPPED, stats)
    failed = ArchiveResult(Outcome.FAILED, stats, "Could not reach Telegram. Check the internet connection.")
    assert [finish_headline(result) for result in (done, stopped)] == ["Done", "Stopped"]
    assert finish_headline(failed) == "Stopped by an error: Could not reach Telegram. Check the internet connection."
    assert finish_notification(done, SaveMode.TEXT) == ("Textrium: Done", "Messages 3 · Texts 3")


# --- the history of the runs of channels ---

def entry_of(channel="@news_channel", outcome="done", counts=(10, 4, 3, 1, 0), **settings):
    return new_telegram_entry(channel, "/data/news_channel", outcome, counts, {"mode": "both", **settings})


def test_a_channels_run_reads_in_the_history_with_the_channel_the_counts_and_how_it_ended():
    row = describe_telegram_entry(entry_of(counts=(10, 4, 3, 1, 0)))
    assert row.title == "@news_channel" and row.icon_name == "mail-send-symbolic"
    assert row.subtitle.endswith("Messages 10 · Texts 4 · Files 3 · Skipped 1 · Failed 0")
    assert describe_telegram_entry(entry_of(outcome="stopped")).subtitle.endswith(" · Stopped")
    assert describe_telegram_entry(entry_of(outcome="error")).subtitle.endswith(" · Stopped by an error")


def test_the_counts_of_a_run_are_the_ones_its_mode_saves():
    text = describe_telegram_entry(entry_of(mode="text", counts=(10, 4, 0, 0, 0)))
    assert "Files" not in text.subtitle and "Texts 4" in text.subtitle
    files = describe_telegram_entry(entry_of(mode="files", counts=(10, 0, 3, 1, 0)))
    assert "Texts" not in files.subtitle and "Files 3" in files.subtitle


def test_the_mouse_over_a_channels_run_shows_the_channel_how_it_was_set_up_and_its_folder():
    entry = entry_of(period="week", file_types=["pdf"], text_words=["sale"])
    assert telegram_entry_tooltip(entry).splitlines() == [
        "@news_channel", "Text and files · Last 7 days · pdf · words: sale", "/data/news_channel",
    ]


def test_the_two_histories_word_their_rows_each_in_its_own_way(tmp_path):
    from ui.web_tabs import describe_article_job, describe_channel_run

    articles = ArticleHistory(tmp_path / "articles.json")
    telegram = TelegramHistory(tmp_path / "telegram.json")
    articles.add(new_entry(("https://a.com/1",), "/data/articles", 1, 0, 0, "done"), 10)
    telegram.add(entry_of(), 10)
    channel_dialog = HistoryDialog("Telegram History", telegram, describe_channel_run, lambda e: True, print)
    article_dialog = HistoryDialog("Articles History", articles, describe_article_job, lambda e: True, print)
    [channel_row], [article_row] = channel_dialog._rows, article_dialog._rows
    assert channel_row.get_title() == "@news_channel" and article_row.get_title() == "https://a.com/1"
    channel_tips = [button.get_tooltip_text() for button in walk(channel_row, Gtk.Button)]
    article_tips = [button.get_tooltip_text() for button in walk(article_row, Gtk.Button)]
    assert "Use these settings again" in channel_tips and "Use these links again" in article_tips
    assert channel_row.get_subtitle_lines() == 2  # the counts and how it ended do not fit in one line
    assert channel_row.get_tooltip_text().splitlines()[0] == "@news_channel"


def test_the_buttons_of_a_channels_row_use_it_again_open_its_folder_and_forget_it(tmp_path):
    from ui.web_tabs import describe_channel_run

    store = TelegramHistory(tmp_path / "telegram.json")
    entry = entry_of()
    store.add(entry, 10)
    used, opened = [], []
    dialog = HistoryDialog("Telegram History", store, describe_channel_run, lambda e: used.append(e) or True, opened.append)
    [row] = dialog._rows
    by_tip = {button.get_tooltip_text(): button for button in walk(row, Gtk.Button)}
    by_tip["Use these settings again"].emit("clicked")
    assert used == [entry]
    open_tip = next(tip for tip in by_tip if tip and "folder" in tip.lower())
    by_tip[open_tip].emit("clicked")
    assert opened == ["/data/news_channel"]
    by_tip[next(tip for tip in by_tip if tip and tip.startswith("Remove"))].emit("clicked")
    assert store.entries() == []


def a_history_tab(make_tab, tmp_path, channels, settings=None, **client_options):
    """A signed-in tab with a history to record in; returns it with the tab, the history and what it was told."""
    history = TelegramHistory(tmp_path / "telegram.json")
    told = []
    sign_in_for_real()
    client = ManyChannelsClient(channels)
    for name, value in client_options.items():
        setattr(client, name, value)
    tab, recorder = make_tab(client, history, lambda: told.append(1))
    assert pump(lambda: account_text(tab).startswith("Signed in as"))
    tab._on_folder_chosen(tmp_path / "saved")
    for name in channels:
        add_channel(tab, f"@{name}", **(settings or {}).get(name, {}))
    return tab, history, told


def test_every_channel_that_did_something_is_recorded_with_how_it_was_set_up(make_tab, tmp_path):
    channels = two_channels()
    settings = {"first_channel": {"mode": SaveMode.TEXT, "period": "all", "text_words": ("alpha",)}}
    tab, history, told = a_history_tab(make_tab, tmp_path, channels, settings)
    tab._action_button.emit("clicked")
    assert pump(lambda: not tab.running)
    newest, older = history.entries()
    assert (older.channel, newest.channel) == ("@first_channel", "@second_channel")  # the last one is the newest
    assert older.settings["mode"] == "text" and older.settings["text_words"] == ["alpha"]
    assert (older.messages, older.texts, older.files) == (2, 2, 0) and older.outcome == "done"
    assert older.output_dir == str(tmp_path / "saved" / "first_channel") and told == [1]  # told once for the run


def test_a_channel_that_found_nothing_to_do_is_not_recorded(make_tab, tmp_path):
    tab, history, told = a_history_tab(make_tab, tmp_path, two_channels(), {
        "first_channel": {"period": "custom", "period_from": "2020-01-01", "period_to": "2020-01-02"},
        "second_channel": {"period": "custom", "period_from": "2020-01-01", "period_to": "2020-01-02"},
    })
    tab._action_button.emit("clicked")
    assert pump(lambda: not tab.running)
    assert history.entries() == [] and told == []


def test_a_channel_that_failed_before_counting_anything_is_not_recorded_but_the_others_are(make_tab, tmp_path):
    tab, history, _told = a_history_tab(make_tab, tmp_path, two_channels())
    tab._on_saved(tab.channels[0].with_(channel="@missing_channel"))
    tab._action_button.emit("clicked")
    assert pump(lambda: not tab.running)
    assert [entry.channel for entry in history.entries()] == ["@second_channel"]


def test_a_run_that_was_stopped_is_recorded_as_stopped(make_tab, tmp_path):
    many = [FakeMessage(id=n, text="x", media=document_media(f"f{n}.pdf", size=5)) for n in range(1, 30)]
    channels = {"first_channel": many}
    tab, history, _told = a_history_tab(make_tab, tmp_path, channels, download_delay=0.05)
    tab._action_button.emit("clicked")
    assert pump(lambda: tab._results.stats.files >= 1)
    tab._action_button.emit("clicked")  # Stop
    assert pump(lambda: not tab.running)
    assert [entry.outcome for entry in history.entries()] == ["stopped"]


def test_nothing_is_recorded_when_the_user_keeps_no_history_and_the_limit_is_kept(make_tab, tmp_path):
    update_saved_config(telegram_history_enabled=False)
    tab, history, told = a_history_tab(make_tab, tmp_path, two_channels())
    tab._action_button.emit("clicked")
    assert pump(lambda: not tab.running)
    assert history.entries() == [] and told == []
    update_saved_config(telegram_history_enabled=True, telegram_history_limit=10)  # the smallest history there can be
    for number in range(10):
        history.add(new_telegram_entry(f"@old_{number}", "/data/old", "done", (1, 1, 0, 0, 0), {}), 10)
    for channel in tab.channels:
        tab._on_saved(channel.with_(resume=False))  # save it all again: the first run already did what there was
    tab._action_button.emit("clicked")
    assert pump(lambda: not tab.running)
    kept = history.entries()
    assert len(kept) == 10  # the two channels took the place of the two oldest runs of this tool's own history
    assert all(isinstance(entry, TelegramHistoryEntry) for entry in kept)
    assert {entry.channel for entry in kept[:2]} == {"@first_channel", "@second_channel"}


def test_a_tab_without_a_history_runs_all_the_same(make_tab, tmp_path):
    tab, _recorder, _client = started_tab(make_tab, tmp_path, [FakeMessage(id=1, text="hello")])
    tab._action_button.emit("clicked")
    assert pump(lambda: not tab.running) and tab._results.stats.texts == 1


def test_using_a_run_again_adds_its_channel_with_the_settings_it_had(make_tab):
    tab, _recorder = make_tab()
    entry = entry_of("@brand_new", period="week", file_types=["pdf"], text_words=["sale"], resume=False)
    assert tab.use_history_entry(entry) is True
    assert pump(lambda: isinstance(tab.get_root().get_visible_dialog(), ChannelDialog))
    dialog = tab.get_root().get_visible_dialog()
    assert dialog.get_title() == "Add Channel"  # it is not in the list yet
    shown, wanted = dialog.form.profile(), profile_from_entry(entry)
    assert (shown.channel, shown.mode, shown.period, shown.file_types, shown.text_words, shown.resume) == (
        wanted.channel, wanted.mode, wanted.period, wanted.file_types, wanted.text_words, wanted.resume,
    )
    assert shown.id and shown.enabled  # a channel of its own, switched on
    dialog.save()
    assert [(c.channel, c.period, c.resume) for c in tab.channels] == [("@brand_new", "week", False)]


def test_using_a_run_again_edits_the_channel_that_is_in_the_list_and_keeps_its_place_and_switch(make_tab):
    tab, _recorder = make_tab()
    first = add_channel(tab, "@first_channel", enabled=False)
    add_channel(tab, "@news_channel", mode=SaveMode.TEXT)
    entry = entry_of("t.me/first_channel", period="month", mode="files")  # another way of writing the same channel
    assert tab.use_history_entry(entry)
    assert pump(lambda: isinstance(tab.get_root().get_visible_dialog(), ChannelDialog))
    dialog = tab.get_root().get_visible_dialog()
    assert dialog.get_title() == "Edit Channel" and dialog.form._channel.get_text() == "@first_channel"
    dialog.save()
    assert [c.id for c in tab.channels][0] == first.id and tab.channels[0].period == "month"
    assert tab.channels[0].mode is SaveMode.FILES and tab.channels[0].enabled is False and len(tab.channels) == 2


def test_a_run_cannot_be_used_again_while_another_is_under_way(make_tab, tmp_path):
    messages = [FakeMessage(id=n, media=document_media(f"f{n}.pdf", size=5)) for n in range(1, 40)]
    tab, recorder, _client = started_tab(make_tab, tmp_path, messages, download_delay=0.05)
    tab._action_button.emit("clicked")
    assert tab.running and tab.use_history_entry(entry_of()) is False
    assert recorder.toasts[-1] == "Wait for the current job to finish."
    tab.cancel()
    assert pump(lambda: not tab.running)

