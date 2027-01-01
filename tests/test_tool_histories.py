# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The five histories in the real window: one file and one menu entry for each tool, and the PDF, Image and
Audio/Video tabs keeping a line of every job that ends.

These tests build the real window, so they need GTK 4, libadwaita and a display (run them with `xvfb-run -a pytest`
on a headless machine) and are skipped without them.
"""
import itertools
import os
import time

import pytest

import settings
from history_store import LocalHistory, new_local_entry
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
    app.set_application_id(f"{APP_ID}.ToolHistoriesTest{next(_app_numbers)}")
    app.set_flags(Gio.ApplicationFlags.NON_UNIQUE)
    assert app.register(None)
    window = OcrWindow(application=app)
    window.present()
    pump(timeout=0.3)
    yield app, window
    if window._state_save_id:
        GLib.source_remove(window._state_save_id)
    window.destroy()


def test_every_tool_keeps_its_history_in_a_file_of_its_own(tmp_path):
    pytest.importorskip("gi")  # the histories are built by the part of the program that needs GTK
    from ui.histories import build_histories

    histories = build_histories()
    assert set(histories) == set(TOOLS)
    paths = {tool: str(histories[tool].path) for tool in TOOLS}
    assert len(set(paths.values())) == 5
    assert {tool: os.path.basename(path) for tool, path in paths.items()} == {
        tool: f"{tool}.json" for tool in TOOLS}
    histories[PDF].add(new_local_entry("/books/a.pdf", "/out", (), "done", "3 pages"), 200)
    assert [entry.source for entry in histories[PDF].entries()] == ["/books/a.pdf"]
    for other in (IMAGE, MEDIA, ARTICLES, TELEGRAM):
        assert histories[other].entries() == []


@pytest.mark.parametrize("tool, title", [
    (PDF, "PDF History"), (IMAGE, "Image History"), (MEDIA, "Audio/Video History"),
    (ARTICLES, "Articles History"), (TELEGRAM, "Telegram History"),
])
def test_the_menu_has_a_history_entry_for_the_tool(running, tool, title):
    from ui.histories import history_title

    _app, window = running
    assert history_title(tool) == title
    assert window.lookup_action(f"{tool}-history") is not None


@pytest.mark.parametrize("tool, title", [
    (PDF, "PDF History"), (IMAGE, "Image History"), (MEDIA, "Audio/Video History"),
])
def test_the_history_of_a_file_tool_opens_once_and_can_open_again_after_closing(running, tool, title):
    from ui.history_dialog import HistoryDialog

    _app, window = running
    window.lookup_action(f"{tool}-history").activate(None)
    assert pump(lambda: isinstance(window.get_visible_dialog(), HistoryDialog))
    dialog = window.get_visible_dialog()
    assert dialog.get_title() == title
    window.lookup_action(f"{tool}-history").activate(None)
    assert window._history_dialogs[tool] is dialog
    pump(timeout=0.7)                      # a dialog that is still opening ignores close()
    dialog.close()
    assert pump(lambda: window._history_dialogs[tool] is None)


def test_the_window_gives_each_file_tab_the_history_of_its_tool(running):
    app, window = running
    assert window._pdf_tab._history is app.histories[PDF]
    assert window._image_tab._history is app.histories[IMAGE]
    assert window._media_tab._history is app.histories[MEDIA]
    assert all(isinstance(app.histories[tool], LocalHistory) for tool in (PDF, IMAGE, MEDIA))


def test_an_image_that_was_recognised_is_kept_in_the_image_history_only(running):
    app, window = running
    tab = window._image_tab
    tab._job_image = "/pictures/scan.png"
    tab._record("done", "12 words \u00b7 confidence 91%")
    kept = app.histories[IMAGE].entries()
    assert [(entry.source, entry.outcome, entry.summary) for entry in kept] == [
        ("/pictures/scan.png", "done", "12 words \u00b7 confidence 91%")]
    assert app.histories[PDF].entries() == [] and app.histories[MEDIA].entries() == []


def test_a_tool_whose_history_is_switched_off_keeps_nothing(running):
    app, window = running
    settings.set("image_history_enabled", False)
    window._image_tab._job_image = "/pictures/scan.png"
    window._image_tab._record("done", "1 word")
    assert app.histories[IMAGE].entries() == []
    settings.set("pdf_history_enabled", True)
    window._pdf_tab._job = ("/books/a.pdf", "/out")
    window._pdf_tab._record("done", "2 pages", ("/out/a.txt",))
    assert [entry.outputs for entry in app.histories[PDF].entries()] == [("/out/a.txt",)]


def test_a_tool_keeps_no_more_lines_than_its_limit(running):
    app, window = running
    settings.set("media_history_limit", 10)
    for number in range(14):
        window._media_tab._job = (f"/rec/{number}.mp3", f"/out/{number}.txt")
        window._media_tab._record("done", "0:01:00")
    kept = app.histories[MEDIA].entries()
    assert len(kept) == 10
    assert kept[0].source == "/rec/13.mp3"                     # newest first


def test_using_a_line_of_the_history_again_shows_its_tab_or_says_the_file_is_gone(running, tmp_path):
    _app, window = running
    image = tmp_path / "scan.png"
    from PIL import Image
    Image.new("RGB", (20, 20), "white").save(image)
    found = new_local_entry(str(image), str(tmp_path), (), "done", "")
    missing = new_local_entry(str(tmp_path / "gone.png"), str(tmp_path), (), "done", "")
    window._select_tab(PDF)
    assert window._use_history_entry(IMAGE, found) is True
    assert window._use_history_entry(IMAGE, missing) is False
    assert window._tab_stack.get_visible_child_name() == IMAGE
