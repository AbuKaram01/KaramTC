# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""What a power cut (or a quit in the middle of a job) leaves, and what the window puts back at the next start.

Every tool notes its job on the disk while it runs and takes the note away when the job ends in any way the program
saw. These tests leave such notes, open the real window and check what each tool shows again. They need GTK 4,
libadwaita and a display (run them with `xvfb-run -a pytest` on a headless machine) and are skipped without them.
"""
import itertools
import time
import wave

import pytest

import pending
import settings
from tools import ARTICLES, IMAGE, MEDIA, PDF, TELEGRAM


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "_config_dir", lambda: str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    settings._unsaved.clear()
    yield
    settings._unsaved.clear()


_app_numbers = itertools.count(1)


def pump(condition=lambda: False, timeout=3.0):
    from gi.repository import GLib
    end = time.monotonic() + timeout
    while not condition() and time.monotonic() < end:
        GLib.MainContext.default().iteration(False)
        time.sleep(0.01)
    return condition()


@pytest.fixture
def open_window(monkeypatch):
    """A function that opens the real application window *now*: the notes to put back are left before it is called.

    It returns (window, toasts), the toasts being what the window showed: (message, button label) pairs, with the
    function the button calls.
    """
    gi = pytest.importorskip("gi", reason="the window tests need PyGObject")
    try:
        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Adw, Gdk, Gio, GLib
    except (ValueError, ImportError, RuntimeError):
        pytest.skip("GTK 4 or libadwaita is not available")
    if Gdk.Display.get_default() is None:
        pytest.skip("no display available")
    Adw.init()
    from config import APP_ID
    from ui import dialogs
    from ui.app import OcrApp
    from ui.main_window import OcrWindow

    toasts, opened = [], []
    real_show_toast = dialogs.show_toast

    def spy(overlay, message, timeout=3, button=None):
        toasts.append((message, button[0] if button else None, button[1] if button else None))
        return real_show_toast(overlay, message, timeout, button)

    monkeypatch.setattr(dialogs, "show_toast", spy)

    def make():
        app = OcrApp()
        app.set_application_id(f"{APP_ID}.InterruptedJobsTest{next(_app_numbers)}")
        app.set_flags(Gio.ApplicationFlags.NON_UNIQUE)
        assert app.register(None)
        window = OcrWindow(application=app)
        window.present()
        pump(timeout=0.3)
        opened.append(window)
        return window, toasts

    yield make
    for window in opened:
        if window._state_save_id:
            GLib.source_remove(window._state_save_id)
        window.destroy()


def make_wav(path, seconds=1):
    with wave.open(str(path), "wb") as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(16000)
        sound.writeframes(b"\x00\x00" * 16000 * seconds)
    return str(path)


def make_png(path):
    pytest.importorskip("PIL")
    from PIL import Image
    Image.new("RGB", (40, 20), "white").save(path)
    return str(path)


# --- Nothing to put back ---

def test_a_start_after_a_clean_end_shows_no_message_and_builds_no_tab_that_was_not_asked_for(open_window):
    window, toasts = open_window()
    assert toasts == []
    assert window._web.articles_tab is None and window._web.telegram_tab is None


# --- The PDF tab ---

def test_the_pdf_tab_notes_its_job_while_it_runs_and_takes_the_note_away_when_it_ends(open_window):
    window, _toasts = open_window()
    tab = window._pdf_tab
    tab._job = ("/books/a.pdf", "/out")
    tab._set_running(True)
    assert pending.interrupted(PDF) == {"pdf": "/books/a.pdf", "output_dir": "/out"}
    tab._set_running(False)
    assert pending.interrupted(PDF) is None


def test_a_book_that_was_being_extracted_is_opened_again_with_a_message(open_window, make_pdf, tmp_path):
    book = make_pdf(["text", "text"])
    pending.begin(PDF, {"pdf": book, "output_dir": str(tmp_path)})
    window, toasts = open_window()
    assert window._pdf_tab._pdf_path == book
    assert pending.interrupted(PDF) is None                       # the note did its work
    message, label, _action = toasts[-1]
    assert "PDF" in message and label == "Show"


def test_a_book_that_is_gone_is_not_offered_and_its_note_is_still_taken_away(open_window, tmp_path):
    pending.begin(PDF, {"pdf": str(tmp_path / "gone.pdf"), "output_dir": str(tmp_path)})
    window, toasts = open_window()
    assert window._pdf_tab._pdf_path is None and toasts == []
    assert pending.interrupted(PDF) is None


# --- The Audio/Video tab ---

def test_the_media_tab_notes_its_job_while_it_runs_and_takes_the_note_away_when_it_ends(open_window):
    window, _toasts = open_window()
    tab = window._media_tab
    tab._job = ("/rec/a.mp3", "/out/a.txt")
    tab._set_running(True)
    assert pending.interrupted(MEDIA) == {"media": "/rec/a.mp3", "output_path": "/out/a.txt"}
    tab._set_running(False)
    assert pending.interrupted(MEDIA) is None


def test_a_recording_that_was_being_transcribed_is_opened_again(open_window, tmp_path):
    recording = make_wav(tmp_path / "talk.wav")
    pending.begin(MEDIA, {"media": recording, "output_path": str(tmp_path / "talk.txt")})
    window, toasts = open_window()
    assert window._media_tab._media_path == recording
    assert pending.interrupted(MEDIA) is None
    assert "Audio/Video" in toasts[-1][0]


def test_an_interrupted_transcription_goes_on_by_default_and_the_switch_can_turn_that_off():
    from ui import saved_settings

    assert saved_settings.speech_resume_enabled() is True
    settings.set(saved_settings.SPEECH_RESUME, False)
    assert saved_settings.speech_resume_enabled() is False


def test_the_warning_before_quitting_says_the_text_is_kept_unless_the_user_turned_that_off(open_window):
    from ui import saved_settings

    window, _toasts = open_window()
    window._media_tab._is_running = True
    body = window._running_job()[1]
    assert "saved as it goes" in body and "Continue interrupted transcriptions" not in body
    settings.set(saved_settings.SPEECH_RESUME, False)
    assert "Continue interrupted transcriptions" in window._running_job()[1]


# --- The Articles and Telegram tabs ---

class FakeWorker:
    """Stands in for the thread of a job: it starts nothing, so the test decides when the job ends."""

    cancelled = False

    def __init__(self, *args, **kwargs):
        self.args = args

    def start(self):
        pass

    def cancel(self):
        self.cancelled = True


def test_the_articles_tab_notes_its_job_and_takes_the_note_away_when_it_ends(open_window, tmp_path, monkeypatch):
    pytest.importorskip("trafilatura")
    import web.gui.tabs.articles_tab as articles_module

    monkeypatch.setattr(articles_module, "ScrapeWorker", FakeWorker)
    window, _toasts = open_window()
    tab = window._web.ensure(ARTICLES)
    tab._form.set_fields(["https://example.com/a"], tmp_path)
    tab._start()
    assert tab.running
    assert pending.interrupted(ARTICLES) == {"urls": ["https://example.com/a"], "output_dir": str(tmp_path)}
    tab._on_finished(None)
    assert pending.interrupted(ARTICLES) is None and not tab.running


def test_the_links_of_an_articles_job_that_was_cut_short_are_back_in_the_form(open_window, tmp_path):
    pytest.importorskip("trafilatura")
    pending.begin(ARTICLES, {"urls": ["https://example.com/a", "https://example.com/b"], "output_dir": str(tmp_path)})
    window, toasts = open_window()
    tab = window._web.articles_tab
    assert tab is not None
    assert tab._form.links == ("https://example.com/a", "https://example.com/b")
    assert tab._form.output_dir == tmp_path
    assert pending.interrupted(ARTICLES) is None
    assert "Articles" in toasts[-1][0]


def test_an_articles_note_without_links_puts_nothing_back(open_window, tmp_path):
    pytest.importorskip("trafilatura")
    pending.begin(ARTICLES, {"urls": [], "output_dir": str(tmp_path)})
    _window, toasts = open_window()
    assert toasts == []


def test_the_telegram_tab_notes_its_run_and_takes_the_note_away_when_it_ends(open_window, monkeypatch):
    pytest.importorskip("telethon")
    import web.gui.tabs.telegram_tab as telegram_module
    from web.telegram.channels import ChannelStore, new_profile

    ChannelStore().save([new_profile("newsroom")])
    monkeypatch.setattr(telegram_module, "BatchWorker", FakeWorker)
    monkeypatch.setattr(telegram_module, "load_credentials", lambda: object())
    monkeypatch.setattr(telegram_module, "has_session", lambda: True)
    window, _toasts = open_window()
    tab = window._web.ensure(TELEGRAM)
    tab._start([tab.channels[0]], "nothing")
    assert tab.running and pending.interrupted(TELEGRAM) == {"channels": ["newsroom"]}
    tab._on_finished([])
    assert pending.interrupted(TELEGRAM) is None and not tab.running


def test_a_telegram_run_that_was_cut_short_is_announced_and_its_channels_stay_for_start(open_window):
    pytest.importorskip("telethon")
    from web.telegram.channels import ChannelStore, new_profile

    ChannelStore().save([new_profile("newsroom")])
    pending.begin(TELEGRAM, {"channels": ["newsroom"]})
    window, toasts = open_window()
    assert window._web.telegram_tab is not None and len(window._web.telegram_tab.channels) == 1
    assert pending.interrupted(TELEGRAM) is None
    assert "Telegram" in toasts[-1][0]


def test_a_telegram_note_without_any_channel_left_says_nothing(open_window):
    pytest.importorskip("telethon")
    pending.begin(TELEGRAM, {"channels": ["newsroom"]})
    _window, toasts = open_window()
    assert toasts == [] and pending.interrupted(TELEGRAM) is None


# --- The Image tab ---

def ocr_result(text="found text", confidence=91.0, pdf=b"%PDF-1.4 fake"):
    from providers.ocr_types import OcrResult
    return OcrResult(text=text, confidence=confidence, pdf_bytes=pdf)


def test_a_result_is_kept_on_the_disk_until_the_user_saves_it(open_window, tmp_path):
    from ui.image_tab import recovery

    window, _toasts = open_window()
    tab = window._image_tab
    tab._image_path = tab._job_image = make_png(tmp_path / "scan.png")
    tab._extracting = True
    tab._on_ocr_done(ocr_result(), None)
    kept = recovery.load()
    assert kept is not None and kept.text == "found text" and kept.pdf == b"%PDF-1.4 fake"
    assert kept.confidence == 91.0 and kept.image.endswith("scan.png")
    tab._write_text(str(tmp_path / "scan.txt"))
    assert (tmp_path / "scan.txt").read_text(encoding="utf-8") == "found text"
    assert recovery.load() is None


def test_saving_the_searchable_pdf_also_takes_the_kept_result_away(open_window, tmp_path):
    from ui.image_tab import recovery

    window, _toasts = open_window()
    tab = window._image_tab
    tab._image_path = tab._job_image = make_png(tmp_path / "scan.png")
    tab._extracting = True
    tab._on_ocr_done(ocr_result(), None)
    tab._write_pdf(str(tmp_path / "scan.pdf"))
    assert (tmp_path / "scan.pdf").read_bytes() == b"%PDF-1.4 fake"
    assert recovery.load() is None


def test_a_file_the_user_saves_is_written_whole_and_leaves_nothing_beside_it(open_window, tmp_path):
    window, _toasts = open_window()
    tab = window._image_tab
    tab._image_path = tab._job_image = make_png(tmp_path / "scan.png")
    tab._extracting = True
    tab._on_ocr_done(ocr_result(text="\u0646\u0635 \u0639\u0631\u0628\u064a"), None)
    target = tmp_path / "out" / "text.txt"
    target.parent.mkdir()
    tab._write_text(str(target))
    assert target.read_text(encoding="utf-8") == "\u0646\u0635 \u0639\u0631\u0628\u064a"
    assert [path.name for path in target.parent.iterdir()] == ["text.txt"]


def test_a_new_image_or_a_new_reading_takes_the_kept_result_away(open_window, tmp_path):
    from ui.image_tab import recovery

    window, _toasts = open_window()
    tab = window._image_tab
    image = make_png(tmp_path / "scan.png")
    recovery.keep(image, "old text", None, None)
    tab._set_image(image)
    assert recovery.load() is None
    recovery.keep(image, "old text", None, None)
    tab._reset()
    assert recovery.load() is None


def test_the_image_tab_notes_a_reading_while_it_runs_and_takes_the_note_away_when_it_ends(open_window, tmp_path):
    window, _toasts = open_window()
    tab = window._image_tab
    image = make_png(tmp_path / "scan.png")
    tab._set_image(image)
    pending.begin(IMAGE, {"image": image})
    assert pending.interrupted(IMAGE) == {"image": image}
    tab._extracting = True
    tab._job_image = image
    tab._on_ocr_done(None, "boom")
    assert pending.interrupted(IMAGE) is None


def test_a_result_that_was_not_saved_is_on_show_again_after_a_cut(open_window, tmp_path):
    from ui.image_tab import recovery

    image = make_png(tmp_path / "scan.png")
    recovery.keep(image, "text that was not saved", 88.0, b"%PDF-1.4 fake")
    window, toasts = open_window()
    tab = window._image_tab
    assert tab.get_visible_child_name() == "result"
    assert tab._result.text == "text that was not saved" and tab._searchable_pdf == b"%PDF-1.4 fake"
    assert tab._image_path == image
    assert "Image" in toasts[-1][0]


def test_a_result_is_shown_again_even_when_the_image_it_came_from_is_gone(open_window, tmp_path):
    from ui.image_tab import recovery

    recovery.keep(str(tmp_path / "gone.png"), "text", None, None)
    window, _toasts = open_window()
    assert window._image_tab.get_visible_child_name() == "result"
    assert window._image_tab._result.text == "text"


def test_an_image_that_was_being_read_is_chosen_again(open_window, tmp_path):
    image = make_png(tmp_path / "scan.png")
    pending.begin(IMAGE, {"image": image})
    window, toasts = open_window()
    tab = window._image_tab
    assert tab._image_path == image and tab.get_visible_child_name() == "form"
    assert pending.interrupted(IMAGE) is None and "Image" in toasts[-1][0]


# --- The message ---

def test_one_message_names_every_tool_that_has_something_to_go_on_with_and_its_button_shows_the_first(
        open_window, make_pdf, tmp_path):
    pytest.importorskip("trafilatura")
    book = make_pdf(["text"])
    pending.begin(PDF, {"pdf": book, "output_dir": str(tmp_path)})
    pending.begin(ARTICLES, {"urls": ["https://example.com/a"], "output_dir": str(tmp_path)})
    window, toasts = open_window()
    assert len(toasts) == 1
    message, label, action = toasts[0]
    assert "PDF" in message and "Articles" in message and label == "Show"
    window._select_tab("image")
    action()
    assert window._current_tab == "pdf"
