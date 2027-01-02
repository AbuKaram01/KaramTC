# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The notification that tells the user a job ended: who is told, where, and what each tool's switch does.

These tests open the real window. They need GTK 4, libadwaita and a display (run them with `xvfb-run -a pytest` on a
headless machine) and are skipped without them.
"""
import itertools
import time

import pytest

import settings
from tools import ARTICLES, IMAGE, MEDIA, PDF, TELEGRAM, TOOLS


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "_config_dir", lambda: str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    settings._unsaved.clear()
    yield
    settings._unsaved.clear()


_app_numbers = itertools.count(1)


@pytest.fixture
def make_window(monkeypatch):
    """A function that opens the real window. It returns (application, window, messages, desktop).

    *messages* collects what the window showed at its bottom: (text, timeout, button label, button function).
    *desktop* collects the ids of the desktop notifications that were sent, and *withdrawn* those that were taken away.
    """
    gi = pytest.importorskip("gi", reason="the window tests need PyGObject")
    try:
        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Adw, Gdk, Gio
    except (ValueError, ImportError, RuntimeError):
        pytest.skip("GTK 4 or libadwaita is not available")
    if Gdk.Display.get_default() is None:
        pytest.skip("no display available")
    Adw.init()
    from config import APP_ID
    from ui import dialogs
    from ui.app import OcrApp
    from ui.main_window import OcrWindow

    messages, opened = [], []
    real_show_toast = dialogs.show_toast

    def spy(overlay, message, timeout=3, button=None):
        messages.append((message, timeout, button[0] if button else None, button[1] if button else None))
        return real_show_toast(overlay, message, timeout, button)

    monkeypatch.setattr(dialogs, "show_toast", spy)

    def make():
        app = OcrApp()
        app.set_application_id(f"{APP_ID}.NotificationsTest{next(_app_numbers)}")
        app.set_flags(Gio.ApplicationFlags.NON_UNIQUE)
        assert app.register(None)
        desktop, withdrawn = [], []
        monkeypatch.setattr(app, "send_notification", lambda notification_id, notification: desktop.append(notification_id))
        monkeypatch.setattr(app, "withdraw_notification", withdrawn.append)
        window = OcrWindow(application=app)
        window.present()
        opened.append(window)
        return app, window, messages, desktop, withdrawn

    yield make
    from gi.repository import GLib
    for window in opened:
        if window._state_save_id:
            GLib.source_remove(window._state_save_id)
        window.destroy()


def in_front(window, monkeypatch, front):
    monkeypatch.setattr(window, "is_active", lambda: front)


# --- Who is told, and where ---

def test_nobody_is_told_about_a_job_of_the_tool_the_user_is_looking_at(make_window, monkeypatch):
    _app, window, messages, desktop, _withdrawn = make_window()
    window._select_tab(PDF)
    in_front(window, monkeypatch, True)
    window._notify_finished(PDF, "Textrium: PDF extraction finished", "book.pdf")
    assert messages == [] and desktop == []


def test_a_job_that_ends_in_another_tool_is_told_in_the_window_with_a_button_that_shows_it(make_window, monkeypatch):
    _app, window, messages, desktop, _withdrawn = make_window()
    window._select_tab(PDF)
    in_front(window, monkeypatch, True)
    window._notify_finished(MEDIA, "Textrium: Transcription finished", "talk.mp3 \u00b7 12 segments")
    assert desktop == []
    text, timeout, label, show = messages[-1]
    assert text == "Transcription finished \u2014 talk.mp3 \u00b7 12 segments"      # without the name of the program
    assert label == "Show" and timeout > 3                                           # long enough to be noticed
    show()
    assert window._current_tab == MEDIA


def test_a_message_without_a_text_is_just_the_headline(make_window, monkeypatch):
    _app, window, messages, _desktop, _withdrawn = make_window()
    window._select_tab(PDF)
    in_front(window, monkeypatch, True)
    window._notify_finished(IMAGE, "Textrium: No text found in the image", "")
    assert messages[-1][0] == "No text found in the image"


def test_a_job_that_ends_while_the_window_is_not_in_front_is_told_on_the_desktop(make_window, monkeypatch):
    _app, window, messages, desktop, _withdrawn = make_window()
    in_front(window, monkeypatch, False)
    window._notify_finished(PDF, "Textrium: PDF extraction finished", "book.pdf")
    assert desktop == ["job-finished-pdf"] and messages == []


def test_every_tool_has_a_notification_of_its_own_so_that_two_jobs_ending_together_both_show(make_window, monkeypatch):
    _app, window, _messages, desktop, _withdrawn = make_window()
    in_front(window, monkeypatch, False)
    for tool in TOOLS:
        window._notify_finished(tool, "Textrium: Done", "text")
    assert desktop == [f"job-finished-{tool}" for tool in (PDF, IMAGE, MEDIA, ARTICLES, TELEGRAM)]
    assert len(set(desktop)) == 5


def test_a_second_job_of_the_same_tool_replaces_the_first_notification(make_window, monkeypatch):
    _app, window, _messages, desktop, _withdrawn = make_window()
    in_front(window, monkeypatch, False)
    window._notify_finished(PDF, "Textrium: one", "")
    window._notify_finished(PDF, "Textrium: two", "")
    assert desktop == ["job-finished-pdf", "job-finished-pdf"]


def test_on_windows_the_toast_is_used_and_no_gio_notification_is_sent(make_window, monkeypatch):
    from ui import notifications

    _app, window, _messages, desktop, _withdrawn = make_window()
    in_front(window, monkeypatch, False)
    toasts = []

    class FakeWindows:
        @staticmethod
        def send_toast(title, body):
            toasts.append((title, body))
            return True

    monkeypatch.setattr(notifications, "windows_support", lambda: FakeWindows)
    assert window._notifier.notify(MEDIA, "Textrium: Done", "talk.mp3") == notifications.ON_DESKTOP
    assert toasts == [("Textrium: Done", "talk.mp3")] and desktop == []


def test_where_the_windows_toast_cannot_be_raised_the_gio_notification_is_used(make_window, monkeypatch):
    from ui import notifications

    _app, window, _messages, desktop, _withdrawn = make_window()
    in_front(window, monkeypatch, False)

    class BrokenWindows:
        @staticmethod
        def send_toast(title, body):
            return False

    monkeypatch.setattr(notifications, "windows_support", lambda: BrokenWindows)
    window._notify_finished(MEDIA, "Textrium: Done", "talk.mp3")
    assert desktop == ["job-finished-media"]


# --- Clicking the notification, and coming back ---

def test_a_click_on_the_notification_shows_the_tool_the_job_was_of(make_window):
    from gi.repository import GLib

    app, window, _messages, _desktop, _withdrawn = make_window()
    window._select_tab(PDF)
    app.lookup_action("show-tool").activate(GLib.Variant.new_string(MEDIA))
    assert window._current_tab == MEDIA


def test_a_click_on_an_old_notification_of_an_unknown_tool_changes_nothing_and_does_not_fail(make_window):
    from gi.repository import GLib

    app, window, _messages, _desktop, _withdrawn = make_window()
    window._select_tab(IMAGE)
    app.lookup_action("show-tool").activate(GLib.Variant.new_string("no-such-tool"))
    assert window._current_tab == IMAGE


def test_the_notifications_are_taken_away_when_the_user_comes_back_to_the_window(make_window, monkeypatch):
    _app, window, _messages, _desktop, withdrawn = make_window()
    in_front(window, monkeypatch, False)
    window.notify("is-active")
    assert withdrawn == []                                   # leaving the window takes nothing away
    in_front(window, monkeypatch, True)
    window.notify("is-active")
    assert withdrawn == [f"job-finished-{tool}" for tool in TOOLS]


# --- The switch of each tool ---

def test_every_tool_tells_by_default_and_the_local_tools_have_a_switch_of_their_own():
    from ui import saved_settings

    assert all(saved_settings.notify_when_done(tool) for tool in (PDF, IMAGE, MEDIA))
    settings.set(saved_settings.notify_key(IMAGE), False)
    assert saved_settings.notify_when_done(IMAGE) is False
    assert saved_settings.notify_when_done(PDF) and saved_settings.notify_when_done(MEDIA)   # the others are not touched


def _switch_rows(dialog):
    from gi.repository import Adw

    found, stack = [], [dialog.get_visible_page()]
    while stack:
        widget = stack.pop()
        if isinstance(widget, Adw.SwitchRow):
            found.append(widget)
        child = widget.get_first_child()
        while child is not None:
            stack.append(child)
            child = child.get_next_sibling()
    return found


def _notify_row(dialog):
    return next(row for row in _switch_rows(dialog) if row.get_title() == "Notify me when it finishes")


@pytest.mark.parametrize("tool", [PDF, IMAGE])
def test_the_ocr_settings_of_a_tool_have_the_switch_and_it_is_saved(make_window, tool):
    from ui import saved_settings
    from ui.ocr_settings.dialog import OcrSettingsDialog

    make_window()                                                  # libadwaita needs to be initialised
    row = _notify_row(OcrSettingsDialog(tool))
    assert row.get_active() is True
    row.set_active(False)
    assert saved_settings.notify_when_done(tool) is False
    other = IMAGE if tool == PDF else PDF
    assert saved_settings.notify_when_done(other) is True          # the other tool keeps its own choice
    assert _notify_row(OcrSettingsDialog(tool)).get_active() is False


def test_the_audio_video_settings_have_the_switch_and_it_is_saved(make_window):
    from ui import saved_settings
    from ui.speech_settings.dialog import SpeechSettingsDialog

    make_window()
    row = _notify_row(SpeechSettingsDialog())
    assert row.get_active() is True
    row.set_active(False)
    assert saved_settings.notify_when_done(MEDIA) is False and saved_settings.notify_when_done(PDF) is True


# --- What each tool says when its job ends ---

def _collect(window, monkeypatch):
    told = []
    monkeypatch.setattr(window._notifier, "notify", lambda tool, title, body: told.append((tool, title, body)))
    return told


def test_a_pdf_extraction_that_ends_tells_the_user_with_the_book_and_what_was_done(make_window, monkeypatch, tmp_path):
    from core.book.job import BookResult

    _app, window, *_ = make_window()
    told = _collect(window, monkeypatch)
    tab = window._pdf_tab
    tab._job = (str(tmp_path / "Old Book.pdf"), str(tmp_path))
    tab._on_book_done(BookResult(str(tmp_path / "a.txt"), None, 12, 3, 90.0, failed_pages={2: "unreadable"}), str(tmp_path))
    assert told == [(PDF, "Textrium: PDF extraction finished", "Old Book.pdf \u00b7 12 pages \u00b7 3 via OCR \u00b7 1 unreadable")]


def test_a_failed_pdf_extraction_is_told_too(make_window, monkeypatch, tmp_path):
    from ui import dialogs

    _app, window, *_ = make_window()
    told = _collect(window, monkeypatch)
    monkeypatch.setattr(dialogs, "show_message_dialog", lambda *args, **kwargs: None)
    tab = window._pdf_tab
    tab._job = (str(tmp_path / "book.pdf"), str(tmp_path))
    tab._on_book_error("the file is locked")
    assert told == [(PDF, "Textrium: PDF extraction failed", "book.pdf \u00b7 the file is locked")]


def test_a_pdf_extraction_that_the_user_stopped_is_not_announced(make_window, monkeypatch, tmp_path):
    _app, window, *_ = make_window()
    told = _collect(window, monkeypatch)
    tab = window._pdf_tab
    tab._job = (str(tmp_path / "book.pdf"), str(tmp_path))
    tab._on_book_cancelled()
    assert told == []


def test_a_tool_with_its_switch_off_says_nothing(make_window, monkeypatch, tmp_path):
    from core.book.job import BookResult
    from ui import saved_settings

    _app, window, *_ = make_window()
    told = _collect(window, monkeypatch)
    settings.set(saved_settings.notify_key(PDF), False)
    tab = window._pdf_tab
    tab._job = (str(tmp_path / "book.pdf"), str(tmp_path))
    tab._on_book_done(BookResult(str(tmp_path / "a.txt"), None, 1, 0, None), str(tmp_path))
    assert told == []


def test_a_transcription_that_ends_tells_the_user_with_the_recording_and_its_length(make_window, monkeypatch, tmp_path):
    from core.media.job import MediaResult

    _app, window, *_ = make_window()
    told = _collect(window, monkeypatch)
    tab = window._media_tab
    tab._job = (str(tmp_path / "talk.mp3"), str(tmp_path / "talk.txt"))
    tab._on_done(MediaResult(str(tmp_path / "talk.txt"), "hello", "en", 0.99, 75.0, 12))
    (tool, title, body), = told
    assert (tool, title) == (MEDIA, "Textrium: Transcription finished")
    assert body.startswith("talk.mp3 \u00b7 ") and "12 segments" in body


def test_a_failed_transcription_is_told_and_a_stopped_one_is_not(make_window, monkeypatch, tmp_path):
    from ui import dialogs

    _app, window, *_ = make_window()
    told = _collect(window, monkeypatch)
    monkeypatch.setattr(dialogs, "show_message_dialog", lambda *args, **kwargs: None)
    tab = window._media_tab
    tab._job = (str(tmp_path / "talk.mp3"), str(tmp_path / "talk.txt"))
    tab._on_cancelled()
    assert told == []
    tab._job = (str(tmp_path / "talk.mp3"), str(tmp_path / "talk.txt"))
    tab._on_error("no speech engine")
    assert told == [(MEDIA, "Textrium: Transcription failed", "talk.mp3 \u00b7 no speech engine")]


def test_an_image_whose_text_is_ready_tells_the_user_with_the_image_and_the_word_count(make_window, monkeypatch, tmp_path):
    from providers.ocr_types import OcrResult

    _app, window, *_ = make_window()
    told = _collect(window, monkeypatch)
    tab = window._image_tab
    tab._image_path = tab._job_image = str(tmp_path / "scan.png")
    tab._extracting = True
    tab._on_ocr_done(OcrResult(text="three little words", confidence=90.0, pdf_bytes=None), None)
    assert told == [(IMAGE, "Textrium: Image text ready", "scan.png \u00b7 3 words \u00b7 confidence 90%")]


def test_an_image_without_text_and_a_failed_reading_are_told_and_the_switch_silences_them(
        make_window, monkeypatch, tmp_path):
    from providers.ocr_types import OcrResult
    from ui import dialogs, saved_settings

    _app, window, *_ = make_window()
    told = _collect(window, monkeypatch)
    monkeypatch.setattr(dialogs, "show_error_dialog", lambda *args, **kwargs: None)
    tab = window._image_tab

    def end(result, error):
        tab._image_path = tab._job_image = str(tmp_path / "scan.png")
        tab._extracting = True
        tab._on_ocr_done(result, error)

    end(OcrResult(text="", confidence=None, pdf_bytes=None), None)
    end(None, "tesseract crashed")
    assert told == [(IMAGE, "Textrium: No text found in the image", "scan.png"),
                    (IMAGE, "Textrium: Reading the image failed", "scan.png \u00b7 tesseract crashed")]
    settings.set(saved_settings.notify_key(IMAGE), False)
    end(None, "tesseract crashed")
    assert len(told) == 2


def test_the_two_web_tools_are_told_as_their_own_tools(make_window, monkeypatch, tmp_path):
    pytest.importorskip("trafilatura")
    pytest.importorskip("telethon")
    _app, window, *_ = make_window()
    told = _collect(window, monkeypatch)
    articles, telegram = window._web.ensure(ARTICLES), window._web.ensure(TELEGRAM)
    articles._host.notify_finished("Textrium: Done", "Saved 2")
    telegram._host.notify_finished("Textrium: Done", "Saved 5")
    assert told == [(ARTICLES, "Textrium: Done", "Saved 2"), (TELEGRAM, "Textrium: Done", "Saved 5")]
