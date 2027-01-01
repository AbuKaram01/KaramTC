# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The settings of each tool: the PDF and the Image tool choose their OCR options apart, and every tool has its own
settings dialog in the window.

The window tests need GTK 4, libadwaita and a display (run them with `xvfb-run -a pytest` on a headless machine) and
are skipped without them.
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


def pump(condition=lambda: False, timeout=3.0):
    from gi.repository import GLib
    end = time.monotonic() + timeout
    while not condition() and time.monotonic() < end:
        GLib.MainContext.default().iteration(False)
        time.sleep(0.01)
    return condition()


@pytest.fixture
def running():
    """The real application with its window on screen: yields (app, window)."""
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
    from ui.app import OcrApp
    from ui.main_window import OcrWindow

    app = OcrApp()
    app.set_application_id(f"{APP_ID}.ToolSettingsTest{next(_app_numbers)}")
    app.set_flags(Gio.ApplicationFlags.NON_UNIQUE)
    assert app.register(None)
    window = OcrWindow(application=app)
    window.present()
    pump(timeout=0.3)
    yield app, window
    if window._state_save_id:
        GLib.source_remove(window._state_save_id)
    window.destroy()


# --- the OCR choices of the PDF and the Image tool ---

def test_each_ocr_tool_reads_the_choice_that_was_saved_before_they_had_their_own():
    from ui import saved_settings

    settings.set("ocr_psm", 6)
    settings.set("ocr_cpu_usage", "low")
    assert saved_settings.ocr_get(PDF, saved_settings.OCR_PSM, 3) == 6
    assert saved_settings.ocr_get(IMAGE, saved_settings.OCR_PSM, 3) == 6
    assert saved_settings.read_engine_settings(PDF).psm == 6


def test_a_choice_made_for_one_ocr_tool_does_not_reach_the_other():
    from ui import saved_settings

    settings.set("ocr_psm", 6)
    saved_settings.ocr_set(PDF, saved_settings.OCR_PSM, 11)
    assert saved_settings.read_engine_settings(PDF).psm == 11
    assert saved_settings.read_engine_settings(IMAGE).psm == 6          # still what both had before
    saved_settings.ocr_set(IMAGE, saved_settings.OCR_PSM, 4)
    assert (saved_settings.read_engine_settings(PDF).psm, saved_settings.read_engine_settings(IMAGE).psm) == (11, 4)
    assert settings.get("ocr_psm", None) == 6                           # nothing writes the old shared name any more


def test_the_toggles_the_language_source_and_the_threads_are_kept_per_tool():
    from providers import tessdata_manager
    from providers.ocr_types import TESSERACT_TOGGLE_VARIABLES
    from ui import saved_settings

    variable = TESSERACT_TOGGLE_VARIABLES[0]
    tier = tessdata_manager.QUALITY_TIERS[0][0]
    saved_settings.ocr_set(PDF, saved_settings.OCR_LANG_SOURCE, tier)
    saved_settings.ocr_set(PDF, saved_settings.toggle_setting_key(variable), True)
    assert saved_settings.valid_lang_source(PDF) == tier
    assert saved_settings.valid_lang_source(IMAGE) == "system"
    assert saved_settings.read_tess_extra_settings(PDF)[variable] is True
    assert saved_settings.read_tess_extra_settings(IMAGE)[variable] is False


def test_a_damaged_language_source_falls_back_to_the_system_one():
    from ui import saved_settings

    settings.set("image_ocr_lang_source", "../../etc")
    assert saved_settings.valid_lang_source(IMAGE) == "system"


# --- the dialogs in the window ---

@pytest.mark.parametrize("tool, title", [
    (PDF, "PDF Settings"), (IMAGE, "Image Settings"), (MEDIA, "Audio/Video Settings"),
    (ARTICLES, "Articles Settings"), (TELEGRAM, "Telegram Settings"),
])
def test_each_tool_opens_a_settings_dialog_of_its_own_once(running, tool, title):
    from gi.repository import Adw

    _app, window = running
    window.lookup_action(f"{tool}-settings").activate(None)
    assert pump(lambda: isinstance(window.get_visible_dialog(), Adw.PreferencesDialog))
    dialog = window.get_visible_dialog()
    assert dialog.get_title() == title
    window.lookup_action(f"{tool}-settings").activate(None)
    assert window.get_visible_dialog() is dialog
    pump(timeout=0.7)                      # a dialog that is still opening ignores close()
    dialog.close()
    assert pump(lambda: not isinstance(window.get_visible_dialog(), Adw.PreferencesDialog))


def test_the_settings_of_the_tab_on_show_open_with_the_shortcut_action(running):
    from gi.repository import Adw

    _app, window = running
    window._select_tab(IMAGE)
    window.lookup_action("current-settings").activate(None)
    assert pump(lambda: isinstance(window.get_visible_dialog(), Adw.PreferencesDialog))
    assert window.get_visible_dialog().get_title() == "Image Settings"


def test_only_the_page_images_of_the_pdf_tool_are_offered_in_its_settings():
    pytest.importorskip("gi")
    from ui.ocr_settings.dialog import OcrSettingsDialog

    def titles(tool):
        dialog = OcrSettingsDialog(tool)
        page = dialog.get_visible_page()
        return {group.get_title() for group in _groups(page)}

    assert "PDF page images" in titles(PDF)
    assert "PDF page images" not in titles(IMAGE)
    assert "History" in titles(PDF) and "History" in titles(IMAGE)


def _groups(page):
    from gi.repository import Adw

    found, stack = [], [page]
    while stack:
        widget = stack.pop()
        if isinstance(widget, Adw.PreferencesGroup):
            found.append(widget)
        child = widget.get_first_child()
        while child is not None:
            stack.append(child)
            child = child.get_next_sibling()
    return found


def test_a_pdf_extraction_locks_the_pdf_settings_only(running):
    _app, window = running
    window._pdf_tab._is_running = True
    window._update_settings_access()
    assert window.lookup_action("pdf-settings").get_enabled() is False
    assert window.lookup_action("image-settings").get_enabled() is True
    assert window.lookup_action("media-settings").get_enabled() is True
    window._open_settings(PDF)
    assert window.get_visible_dialog() is None
    window._pdf_tab._is_running = False
    window._update_settings_access()
    assert window.lookup_action("pdf-settings").get_enabled() is True


def test_the_language_manager_stays_closed_while_any_ocr_job_runs(running, monkeypatch):
    from providers import tessdata_manager
    from ui.ocr_settings import dialog as ocr_dialog
    from ui.ocr_settings.dialog import OcrSettingsDialog
    from ui import saved_settings

    tier = tessdata_manager.QUALITY_TIERS[0][0]
    saved_settings.ocr_set(IMAGE, saved_settings.OCR_LANG_SOURCE, tier)
    _app, window = running
    window._pdf_tab._is_running = True
    dialog = OcrSettingsDialog(IMAGE, languages_locked=window._is_ocr_busy)
    opened = []

    class FakeManager:
        def __init__(self, *args, **kwargs):
            opened.append(args)

        def present(self, _parent):
            pass

    monkeypatch.setattr(ocr_dialog, "LanguageManagerDialog", FakeManager)
    dialog._open_language_manager()
    assert opened == []                                   # stays closed, with a message
    window._pdf_tab._is_running = False
    dialog._open_language_manager()
    assert len(opened) == 1 and opened[0][0] == tier      # and opens once nothing runs


# --- the tools at work at the same time ---

def test_quitting_lists_every_job_that_is_running_not_only_the_first(running, monkeypatch):
    _app, window = running
    assert window._running_job() is None
    window._pdf_tab._is_running = True
    heading, body = window._running_job()
    assert heading == "Extraction still running" and "PDF extraction" in body        # one job: told in full
    monkeypatch.setattr(type(window._image_tab), "is_busy", lambda self: True)
    monkeypatch.setattr(type(window._media_tab), "is_running", lambda self: True)
    heading, body = window._running_job()
    assert heading == "Jobs still running"
    assert all(line in body for line in ("PDF:", "Image:", "Audio/Video:"))
    assert "Articles:" not in body
    window._pdf_tab._is_running = False


def test_a_job_of_one_tool_leaves_the_controls_of_the_others_alone(running, monkeypatch):
    _app, window = running
    monkeypatch.setattr(type(window._media_tab), "is_running", lambda self: True)
    window._update_settings_access()
    assert window.lookup_action("media-settings").get_enabled() is False
    for tool in (PDF, IMAGE, ARTICLES, TELEGRAM):
        assert window.lookup_action(f"{tool}-settings").get_enabled() is True
    assert window._image_tab._form.language._settings_button.get_sensitive() is True
    assert window._pdf_tab._language._settings_button.get_sensitive() is True
