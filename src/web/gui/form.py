# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The part of the window where the user says what to save: the links of the articles, and a folder.

A link is typed or pasted in the field and added with the Add button (or Enter); the links added so far are listed
below it, each with a button to remove it. Everything else (pauses, the browser, notifications) lives in
Articles and Telegram Settings.
"""

from collections.abc import Callable, Iterable
from pathlib import Path

from gi.repository import Adw, Gtk

from ..config import AppConfig, update_saved_config
from .folders import choose_folder, saved_output_dir
from .presentation import display_path
from .request import ScrapeRequest, parse_links

_ENTRY_HINT = "Paste the link of an article and press Add. Add as many as you like, then press Start."


class LinkForm(Gtk.Box):
    def __init__(self, notify: Callable[[str], None] = lambda message: None):
        """`notify` shows the user a short message (the window's toast)."""
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self._notify = notify
        self._output_dir = saved_output_dir(AppConfig.load())
        self._links: list[str] = []
        self._rows: dict[str, Adw.ActionRow] = {}

        self._url = Adw.EntryRow(title="Article link")
        self._url.set_input_purpose(Gtk.InputPurpose.URL)
        self._url.connect("entry-activated", lambda _row: self._on_add_clicked())
        self._url.connect("changed", self._on_text_changed)
        self._add_button = Gtk.Button(label="Add", valign=Gtk.Align.CENTER, css_classes=["suggested-action"])
        self._add_button.connect("clicked", lambda _button: self._on_add_clicked())
        self._add_button.set_sensitive(False)
        self._url.add_suffix(self._add_button)

        self._list = Adw.PreferencesGroup(visible=False)
        self._clear_button = Gtk.Button(label="Clear", css_classes=["flat"])
        self._clear_button.connect("clicked", lambda _button: self.clear())
        self._list.set_header_suffix(self._clear_button)

        self._folder = Adw.ActionRow(title="Save articles to", use_markup=False)
        self._folder.add_suffix(self._folder_button())
        self._show_output_dir()

        self.append(_group(self._url, description=_ENTRY_HINT))
        self.append(self._list)
        self.append(_group(self._folder))

    # --- What the user asked for ---

    @property
    def links(self) -> tuple[str, ...]:
        """The links added so far, in the order they were added."""
        return tuple(self._links)

    @property
    def output_dir(self) -> Path:
        return self._output_dir

    def build_request(self) -> ScrapeRequest | None:
        """Read the form and the saved settings.

        A link still typed in the field counts as added. Returns None (and flags the field) when that text is not a
        link, or when there is no link at all.
        """
        text = self._url.get_text()
        if text.strip() and not self.add_links(text):
            return None
        if not self._links:
            self._flag_field()
            self._notify("Add the link of an article first.")
            return None
        return ScrapeRequest(tuple(self._links), self._output_dir, AppConfig.load().scraper_config())

    def set_fields(self, urls: Iterable[str], output_dir: Path) -> None:
        """Fill the form, for example from an entry of the history."""
        self.clear()
        for url in urls:
            self._append(url)
        self._refresh_list()
        self._set_output_dir(output_dir)

    def set_busy(self, busy: bool) -> None:
        self.set_sensitive(not busy)

    # --- The list of links ---

    def add_links(self, text: str) -> bool:
        """Add the links in ``text`` (one or many, separated by spaces or line breaks) to the end of the list.

        Returns False when part of the text is not a link: that part stays in the field, which is flagged.
        """
        links, rejected = parse_links(text)
        new = [link for link in links if link not in self._links]
        for link in new:
            self._append(link)
        self._refresh_list()
        self._url.set_text(" ".join(rejected))
        if rejected:
            self._flag_field()
            self._notify(_not_links_message(links, rejected))
            return False
        if links and not new:
            self._notify("That link is already in the list." if len(links) == 1 else "Those links are already listed.")
        return True

    def remove_link(self, url: str) -> None:
        if url in self._rows:
            self._list.remove(self._rows.pop(url))
            self._links.remove(url)
            self._refresh_list()

    def clear(self) -> None:
        """Empty the list and the field."""
        for url in list(self._rows):
            self._list.remove(self._rows.pop(url))
        self._links.clear()
        self._url.set_text("")
        self._refresh_list()

    def _append(self, url: str) -> None:
        if url in self._rows:
            return
        row = Adw.ActionRow(title=_shown(url), tooltip_text=url, use_markup=False, title_lines=1)
        row.add_prefix(Gtk.Image.new_from_icon_name("text-x-generic-symbolic"))
        remove = Gtk.Button(
            icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Remove this link",
            css_classes=["flat"],
        )
        remove.connect("clicked", lambda _button: self.remove_link(url))
        row.add_suffix(remove)
        self._list.add(row)
        self._rows[url] = row
        self._links.append(url)

    def _refresh_list(self) -> None:
        count = len(self._links)
        self._list.set_visible(count > 0)
        self._list.set_title(f"Articles to save ({count})")
        self._clear_button.set_visible(count > 1)

    # --- The field ---

    def _on_add_clicked(self) -> None:
        self.add_links(self._url.get_text())
        self._url.grab_focus()  # ready for the next link

    def _on_text_changed(self, row: Adw.EntryRow) -> None:
        row.remove_css_class("error")
        self._add_button.set_sensitive(bool(row.get_text().strip()))

    def _flag_field(self) -> None:
        self._url.add_css_class("error")
        self._url.grab_focus()

    # --- The folder ---

    def _folder_button(self) -> Gtk.Button:
        button = Gtk.Button(
            icon_name="folder-open-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Choose a folder",
            css_classes=["flat"],
        )
        button.connect("clicked", lambda _button: choose_folder(self, self._on_folder_chosen))
        return button

    def _on_folder_chosen(self, folder: Path) -> None:
        self._set_output_dir(folder)
        update_saved_config(output_dir=str(folder))  # the next start opens with it

    def _set_output_dir(self, folder: Path) -> None:
        self._output_dir = folder
        self._show_output_dir()

    def _show_output_dir(self) -> None:
        self._folder.set_subtitle(display_path(self._output_dir, Path.home()))


def _not_links_message(links: list[str], rejected: list[str]) -> str:
    if len(rejected) == 1:
        return f"Not a web link: {rejected[0]}"
    if not links:
        return "That is not a web link."  # a sentence, not a list of pieces
    return f"{len(rejected)} pieces are not web links."


def _shown(url: str) -> str:
    """A link as a row shows it: without the scheme and without a closing slash (the tooltip has the whole link)."""
    return url.split("://", 1)[-1].rstrip("/")


def _group(*rows: Gtk.Widget, description: str = "") -> Adw.PreferencesGroup:
    group = Adw.PreferencesGroup(description=description)
    for row in rows:
        group.add(row)
    return group
