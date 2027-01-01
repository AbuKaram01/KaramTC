# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The real widgets: the form, the settings dialog and the history. They need GTK and a display."""

import pytest

pytest.importorskip("gi")

import web.gui  # noqa: F401,E402  (pins the GTK versions)
from gi.repository import Adw, Gdk, Gtk  # noqa: E402

from web.config import AppConfig  # noqa: E402
from web.core.history import ArticleHistory, TelegramHistory, new_entry  # noqa: E402
from web.gui import browser_download  # noqa: E402
from web.gui.browser_download import BrowserDownloads, BrowserRow  # noqa: E402
from web.gui.form import LinkForm  # noqa: E402
from ui.history_dialog import HistoryDialog, HistoryRow  # noqa: E402
from web.gui.presentation import describe_history_entry  # noqa: E402
from web.gui.preferences import ArticlesSettingsDialog, TelegramSettingsDialog  # noqa: E402

if Gdk.Display.get_default() is None:
    pytest.skip("needs a display (run under xvfb-run)", allow_module_level=True)

Adw.init()


def walk(widget, kind):
    """Every widget of ``kind`` inside ``widget``, depth first.

    A dialog that has not been shown keeps its content outside the widget tree, so a preferences dialog is walked
    through its page (``get_visible_page``); ``contents`` does that.
    """
    child = widget.get_first_child()
    while child is not None:
        if isinstance(child, kind):
            yield child
        yield from walk(child, kind)
        child = child.get_next_sibling()


def contents(dialog):
    """The page of a preferences dialog, which holds all of its rows."""
    return dialog.get_visible_page()


def row_titled(dialog, kind, title):
    return next(row for row in walk(contents(dialog), kind) if row.get_title() == title)


def preferences():
    return ArticlesSettingsDialog(BrowserDownloads(), ArticleHistory())


def telegram_preferences():
    return TelegramSettingsDialog(TelegramHistory())


# --- the form ---

class Messages(list):
    """Collects what the form tells the user (the window shows it as a toast)."""

    def __call__(self, message):
        self.append(message)


def make_form():
    messages = Messages()
    return LinkForm(notify=messages), messages


def remove_buttons(form):
    return [button for button in walk(form, Gtk.Button) if button.get_tooltip_text() == "Remove this link"]


def shown_links(form):
    """The titles of the rows of the list, top to bottom."""
    return [row.get_title() for row in walk(form._list, Adw.ActionRow)]


def test_the_form_builds_a_request_from_the_links_and_the_saved_settings(tmp_path):
    AppConfig(output_dir=str(tmp_path), request_delay_seconds=0.5, respect_robots=False).save()
    form, _messages = make_form()
    form.add_links("example.com/news")
    form.add_links("https://other.org/b/")
    request = form.build_request()
    assert request.urls == ("https://example.com/news", "https://other.org/b/") and request.output_dir == tmp_path
    assert request.config.request_delay_seconds == 0.5 and request.config.respect_robots is False


def test_a_link_still_typed_in_the_field_counts_when_start_is_pressed():
    form, _messages = make_form()
    form.add_links("a.com/1")
    form._url.set_text("b.com/2")
    request = form.build_request()
    assert request.urls == ("https://a.com/1", "https://b.com/2") and form._url.get_text() == ""


def test_start_with_nothing_added_flags_the_field_and_says_what_to_do():
    form, messages = make_form()
    assert form.build_request() is None
    assert form._url.has_css_class("error") and messages == ["Add the link of an article first."]


def test_an_unusable_link_is_flagged_and_gives_no_request():
    form, messages = make_form()
    form.add_links("https://a.com/1")
    form._url.set_text("not a link")
    assert form.build_request() is None
    assert form._url.has_css_class("error") and form.links == ("https://a.com/1",)
    assert messages == ["That is not a web link."]


def test_links_are_added_one_after_the_other_and_listed_in_that_order():
    form, _messages = make_form()
    for link in ("a.com/1", "b.com/2", "c.com/3"):
        form._url.set_text(link)
        form._on_add_clicked()
        assert form._url.get_text() == ""  # ready for the next one
    assert form.links == ("https://a.com/1", "https://b.com/2", "https://c.com/3")
    assert shown_links(form) == ["a.com/1", "b.com/2", "c.com/3"]  # shown without the scheme
    assert form._list.get_visible() and form._list.get_title() == "Articles to save (3)"


def test_enter_in_the_field_adds_the_link():
    form, _messages = make_form()
    form._url.set_text("a.com/1")
    form._url.emit("entry-activated")
    assert form.links == ("https://a.com/1",)


def test_several_links_pasted_at_once_are_all_added():
    form, _messages = make_form()
    assert form.add_links("a.com/1\nb.com/2  https://c.com/3") is True
    assert form.links == ("https://a.com/1", "https://b.com/2", "https://c.com/3")


def test_a_link_added_twice_is_listed_once_and_the_user_is_told():
    form, messages = make_form()
    form.add_links("a.com/1")
    form.add_links("https://a.com/1")
    assert form.links == ("https://a.com/1",) and messages == ["That link is already in the list."]


def test_what_is_not_a_link_stays_in_the_field_while_the_links_around_it_are_added():
    form, messages = make_form()
    assert form.add_links("a.com/1 oops b.com/2") is False
    assert form.links == ("https://a.com/1", "https://b.com/2")
    assert form._url.get_text() == "oops" and form._url.has_css_class("error")
    assert messages == ["Not a web link: oops"]
    assert form.add_links("one two b.com/9") is False and messages[-1] == "2 pieces are not web links."
    form._url.set_text("fixed.com/3")  # typing again clears the flag
    assert not form._url.has_css_class("error")


def test_a_link_is_removed_with_its_button_and_the_list_hides_when_it_is_empty():
    form, _messages = make_form()
    form.add_links("a.com/1 b.com/2")
    remove_buttons(form)[0].emit("clicked")
    assert form.links == ("https://b.com/2",) and form._list.get_title() == "Articles to save (1)"
    remove_buttons(form)[0].emit("clicked")
    assert form.links == () and not form._list.get_visible()


def test_clear_empties_the_list_and_is_offered_only_when_there_is_more_than_one_link():
    form, _messages = make_form()
    form.add_links("a.com/1")
    assert not form._clear_button.get_visible()
    form.add_links("b.com/2")
    assert form._clear_button.get_visible()
    form._clear_button.emit("clicked")
    assert form.links == () and shown_links(form) == []


def test_the_add_button_works_only_when_there_is_something_to_add():
    form, _messages = make_form()
    assert not form._add_button.get_sensitive()
    form._url.set_text("a.com/1")
    assert form._add_button.get_sensitive()


def test_the_form_can_be_filled_from_the_history(tmp_path):
    form, _messages = make_form()
    form.add_links("old.com/1")
    form.set_fields(("https://site.com/1", "https://site.com/2"), tmp_path)
    request = form.build_request()
    assert (request.urls, request.output_dir) == (("https://site.com/1", "https://site.com/2"), tmp_path)
    assert shown_links(form) == ["site.com/1", "site.com/2"]


def test_the_form_cannot_be_touched_while_a_job_runs():
    form, _messages = make_form()
    form.set_busy(True)
    assert not form.get_sensitive()
    form.set_busy(False)
    assert form.get_sensitive()


def test_the_folder_saved_last_time_is_the_folder_of_the_next_start(tmp_path):
    AppConfig(output_dir=str(tmp_path)).save()
    assert make_form()[0].output_dir == tmp_path


# --- Preferences: every change is saved at once ---

def test_a_switch_in_preferences_is_saved_when_it_is_flipped():
    row = row_titled(preferences(), Adw.SwitchRow, "Follow the site's robots.txt")
    row.set_active(False)
    assert AppConfig.load().respect_robots is False
    row.set_active(True)
    assert AppConfig.load().respect_robots is True


def test_a_number_in_preferences_is_saved_when_it_changes():
    dialog = preferences()
    row_titled(dialog, Adw.SpinRow, "Pause between requests (seconds)").set_value(2.5)
    assert AppConfig.load().request_delay_seconds == 2.5


def test_preferences_shows_what_is_saved():
    AppConfig(notify_when_done=False, request_delay_seconds=4).save()
    dialog = preferences()
    assert row_titled(dialog, Adw.SwitchRow, "Notify me when it finishes").get_active() is False
    assert row_titled(dialog, Adw.SpinRow, "Pause between requests (seconds)").get_value() == 4


def test_the_telegram_settings_keep_their_own_notification_and_history_choices():
    AppConfig(notify_when_done=False, history_enabled=False, history_limit=20).save()
    dialog = telegram_preferences()
    assert row_titled(dialog, Adw.SwitchRow, "Notify me when it finishes").get_active() is True
    assert row_titled(dialog, Adw.SwitchRow, "Keep a history of finished jobs").get_active() is True
    row_titled(dialog, Adw.SwitchRow, "Notify me when it finishes").set_active(False)
    row_titled(dialog, Adw.SwitchRow, "Keep a history of finished jobs").set_active(False)
    row_titled(dialog, Adw.SpinRow, "Jobs to keep").set_value(50)
    saved = AppConfig.load()
    assert (saved.telegram_notify_when_done, saved.telegram_history_enabled, saved.telegram_history_limit) == (
        False, False, 50)
    assert (saved.notify_when_done, saved.history_enabled, saved.history_limit) == (False, False, 20)


def test_the_articles_settings_leave_the_telegram_choices_alone():
    dialog = preferences()
    row_titled(dialog, Adw.SwitchRow, "Notify me when it finishes").set_active(False)
    row_titled(dialog, Adw.SpinRow, "Jobs to keep").set_value(30)
    saved = AppConfig.load()
    assert (saved.notify_when_done, saved.history_limit) == (False, 30)
    assert (saved.telegram_notify_when_done, saved.telegram_history_limit) == (True, 200)


def test_each_settings_dialog_has_only_the_rows_of_its_tool():
    articles = {row.get_title() for row in walk(contents(preferences()), Adw.ActionRow)}
    telegram = {row.get_title() for row in walk(contents(telegram_preferences()), Adw.ActionRow)}
    assert "Follow the site's robots.txt" in articles and "Follow the site's robots.txt" not in telegram
    telegram_entries = {row.get_title() for row in walk(contents(telegram_preferences()), Adw.EntryRow)}
    assert {"API ID"} <= telegram_entries
    assert not any(row.get_title() == "API ID" for row in walk(contents(preferences()), Adw.EntryRow))


def test_the_telegram_tool_starts_from_the_choices_that_both_tools_shared():
    from settings import set as save_setting
    from web.config import separate_telegram_settings

    save_setting("web_notify_when_done", False)
    save_setting("web_history_limit", 40)
    separate_telegram_settings()
    telegram = AppConfig.load()
    assert (telegram.telegram_notify_when_done, telegram.telegram_history_limit) == (False, 40)
    assert telegram.telegram_history_enabled is True        # never changed, so it is still the default
    save_setting("web_notify_when_done", True)               # from now on, the Articles choice is its own
    assert AppConfig.load().telegram_notify_when_done is False


def test_the_split_does_not_overwrite_what_telegram_already_chose():
    from settings import set as save_setting
    from web.config import separate_telegram_settings

    save_setting("web_history_limit", 40)
    save_setting("web_telegram_history_limit", 90)
    separate_telegram_settings()
    assert AppConfig.load().telegram_history_limit == 90


def test_everything_the_old_advanced_section_offered_is_in_preferences():
    dialog = preferences()
    titles = {row.get_title() for kind in (Adw.SwitchRow, Adw.SpinRow) for row in walk(contents(dialog), kind)}
    assert {
        "Pause between requests (seconds)", "Follow the site's robots.txt",
        "Use a real browser for JavaScript pages", "Notify me when it finishes",
    } <= titles


def test_there_is_no_limit_on_the_number_of_articles_since_the_user_chooses_the_links():
    titles = {row.get_title() for row in walk(contents(preferences()), Adw.SpinRow)}
    assert not any("Stop after" in title for title in titles)


# --- the browser row ---

@pytest.mark.parametrize(("ready", "words", "button"), [(True, "Ready", False), (False, "Not installed", True)])
def test_the_browser_row_says_whether_chromium_is_there(monkeypatch, ready, words, button):
    monkeypatch.setattr(browser_download, "chromium_ready", lambda: ready)
    row = BrowserRow(BrowserDownloads(), lambda message: None)
    assert words in row.get_subtitle()
    assert row._button.get_visible() is button


# --- the history ---

def article_row(entry):
    shown = describe_history_entry(entry)
    return HistoryRow(
        shown.title, shown.subtitle, shown.icon_name, "\n".join([*entry.urls, entry.output_dir]),
        again_tooltip="Use these links again",
    )


def history_dialog(history, on_use=lambda entry: True, on_folder=lambda folder: None, **more):
    return HistoryDialog("Articles History", history, article_row, on_use, on_folder, **more)


def test_the_history_lists_jobs_and_lets_one_be_forgotten(tmp_path):
    history = ArticleHistory(tmp_path / "articles.json")
    keep = new_entry(("https://keep.com/",), "/x", 1, 0, 0, "done")
    drop = new_entry(("https://drop.com/1", "https://drop.com/2"), "/y", 2, 0, 0, "done")
    history.add(keep, 10)
    history.add(drop, 10)
    dialog = history_dialog(history)
    assert len(dialog._rows) == 2
    dialog._forget(drop)
    assert [e.urls for e in history.entries()] == [("https://keep.com/",)] and len(dialog._rows) == 1


def test_an_empty_history_shows_the_empty_page(tmp_path):
    dialog = history_dialog(ArticleHistory(tmp_path / "articles.json"))
    assert dialog._stack.get_visible_child_name() == "empty" and not dialog._clear_button.get_sensitive()


def test_using_an_entry_again_hands_it_to_the_window(tmp_path):
    history = ArticleHistory(tmp_path / "articles.json")
    entry = new_entry(("https://again.com/1", "https://again.com/2"), "/z", 1, 0, 0, "done")
    history.add(entry, 10)
    handed = []
    dialog = history_dialog(history, lambda picked: handed.append(picked) or False)
    dialog._use(entry)
    assert handed == [entry]


def test_the_dialog_has_the_title_it_was_given(tmp_path):
    dialog = HistoryDialog("PDF History", ArticleHistory(tmp_path / "a.json"), article_row, lambda e: True, print)
    assert dialog.get_title() == "PDF History"


def test_a_row_with_a_result_file_can_open_it_and_a_row_without_one_cannot(tmp_path):
    history = ArticleHistory(tmp_path / "articles.json")
    history.add(new_entry(("https://a.com/",), "/x", 1, 0, 0, "done"), 10)
    opened = []
    with_file = lambda entry: HistoryRow("a", "b", "object-select-symbolic", open_file="/out/a.txt")  # noqa: E731
    without = lambda entry: HistoryRow("a", "b", "object-select-symbolic")  # noqa: E731
    dialog = HistoryDialog("H", history, with_file, lambda e: True, print, on_open_file=opened.append)
    tips = {button.get_tooltip_text(): button for button in walk(dialog._rows[0], Gtk.Button)}
    tips["Open the result"].emit("clicked")
    assert opened == ["/out/a.txt"]
    plain = HistoryDialog("H", history, without, lambda e: True, print, on_open_file=opened.append)
    assert "Open the result" not in {button.get_tooltip_text() for button in walk(plain._rows[0], Gtk.Button)}


def test_gtk_is_really_loaded_with_the_versions_the_project_needs():
    assert Gtk.get_major_version() == 4 and Adw.get_minor_version() >= 5
