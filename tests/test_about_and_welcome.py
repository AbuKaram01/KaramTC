# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The About dialog and the welcome guide, opened from the real application.

These tests build the real window, so they need GTK 4, libadwaita and a display (run them with `xvfb-run -a pytest`
on a headless machine) and are skipped without them.
"""
import itertools
import time

import pytest

import settings


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "_config_dir", lambda: str(tmp_path / "cfg"))
    settings._unsaved.clear()
    yield
    settings._unsaved.clear()


_app_numbers = itertools.count(1)


def pump(condition=lambda: False, timeout=3.0):
    """Runs the GTK main loop until *condition()* holds or *timeout* seconds pass; True if the condition holds."""
    from gi.repository import GLib
    end = time.monotonic() + timeout
    while not condition() and time.monotonic() < end:
        GLib.MainContext.default().iteration(False)
        time.sleep(0.01)
    return condition()


@pytest.fixture
def running():
    """The real application with its main window on screen: yields (Gtk, Adw, app, window)."""
    gi = pytest.importorskip("gi", reason="the window tests need PyGObject")
    try:
        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Adw, Gdk, Gio, GLib, Gtk
    except (ValueError, ImportError, RuntimeError):
        pytest.skip("GTK 4 or libadwaita is not available")
    if Gdk.Display.get_default() is None:              # GTK found no display to open
        pytest.skip("no display available")
    Adw.init()
    from config import APP_ID
    from ui.app import OcrApp
    from ui.main_window import OcrWindow

    app = OcrApp()
    # Every test registers its own application. Where a session bus exists (the CI runners have one), the id of the
    # previous test's application is still taken until that object is collected, and registering it again fails.
    app.set_application_id(f"{APP_ID}.Test{next(_app_numbers)}")
    app.set_flags(Gio.ApplicationFlags.NON_UNIQUE)
    assert app.register(None)
    window = OcrWindow(application=app)
    window.present()
    pump(timeout=0.3)
    yield Gtk, Adw, app, window
    if window._state_save_id:
        GLib.source_remove(window._state_save_id)
    window.destroy()


def menu_labels(model):
    labels = []
    for index in range(model.get_n_items()):
        label = model.get_item_attribute_value(index, "label", None)
        if label is not None:
            labels.append(label.get_string())
        section = model.get_item_link(index, "section")
        if section is not None:
            labels += menu_labels(section)
    return labels


def test_the_main_menu_lists_the_welcome_guide_before_about_and_ends_with_quit(running):
    _gtk, _adw, app, window = running
    model = window._build_main_menu().get_menu_model()
    assert menu_labels(model) == [
        "PDF Settings", "Image Settings", "Audio/Video Settings", "Articles Settings", "Telegram Settings",
        "PDF History", "Image History", "Audio/Video History", "Articles History", "Telegram History",
        "Welcome Guide", "About", "Quit",
    ]
    assert app.lookup_action("quit") is not None               # The entry does something.
    for action in (
        "pdf-settings", "image-settings", "media-settings", "articles-settings", "telegram-settings",
        "current-settings", "welcome", "current-history", "pdf-history",
        "image-history", "media-history", "articles-history", "telegram-history",
    ):
        assert window.lookup_action(action) is not None        # Every entry of the window menu does something.


def test_the_about_dialog_has_every_field_the_other_programs_fill_in(running):
    gtk, adw, app, window = running
    app.activate_action("about", None)
    assert pump(lambda: window.get_visible_dialog() is not None)

    about = window.get_visible_dialog()
    assert isinstance(about, adw.AboutDialog)
    assert about.get_application_name() == "Textrium"
    assert about.get_developer_name() == "AbuKaram01"
    assert list(about.get_developers()) == ["AbuKaram01"]
    assert about.get_copyright() == "© 2026 AbuKaram01"
    assert about.get_website() == "https://github.com/AbuKaram01/Textrium"
    assert about.get_issue_url() == "https://github.com/AbuKaram01/Textrium/issues"
    assert about.get_license_type() == gtk.License.AGPL_3_0
    assert "recordings" in about.get_comments()
    assert "Telegram" in about.get_comments()
    from config import TAGLINE
    assert about.get_comments().startswith(TAGLINE)


def test_the_welcome_guide_walks_through_three_pages_and_opens_only_once(running):
    gtk, _adw, _app, window = running
    from ui.welcome import WelcomeDialog

    def labels(page):
        found, stack = [], [page]
        while stack:
            widget = stack.pop()
            if isinstance(widget, gtk.Label):
                found.append(widget.get_label())
            child = widget.get_first_child()
            while child is not None:
                stack.append(child)
                child = child.get_next_sibling()
        return found

    window.lookup_action("welcome").activate(None)
    assert pump(lambda: isinstance(window.get_visible_dialog(), WelcomeDialog))
    guide = window.get_visible_dialog()
    assert (guide._next.get_label(), guide._back.get_visible()) == ("Next", False)
    first_page = " ".join(labels(guide._pages[0]))
    from config import APP_NAME, TAGLINE
    assert f"Welcome to {APP_NAME}" in first_page and TAGLINE in first_page
    for tab_topic in ("Images and PDFs", "Audio and video", "Web articles", "Telegram channels"):
        assert tab_topic in first_page                         # One row for each of the five tabs.

    guide._next.emit("clicked")
    assert (guide._index, guide._next.get_label(), guide._back.get_visible()) == (1, "Next", True)
    assert any("OCR" in text for text in labels(guide._pages[1]))
    setup_page = " ".join(labels(guide._pages[1]))
    for step in ("Speech model", "Browser for web pages", "Telegram account", "Articles Settings"):
        assert step in setup_page
    guide._next.emit("clicked")
    assert (guide._index, guide._next.get_label(), guide._back.get_visible()) == (2, "Get Started", True)
    assert any("You're all set" in text for text in labels(guide._pages[2]))
    guide._back.emit("clicked")
    assert guide._index == 1

    window.lookup_action("welcome").activate(None)
    assert window._welcome_dialog is guide                    # the menu does not open a second copy

    pump(timeout=0.7)                                         # a dialog that is still opening ignores close()
    guide.close()
    assert pump(lambda: window._welcome_dialog is None)
    window.lookup_action("welcome").activate(None)
    assert pump(lambda: isinstance(window.get_visible_dialog(), WelcomeDialog))
