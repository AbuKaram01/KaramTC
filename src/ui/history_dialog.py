# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The history of one tool: the jobs that ended, the newest first.

One dialog serves all five tools. What differs from tool to tool (the wording of a row, what "use again" does) is
handed in as functions, so that no tool needs a dialog of its own and none of them imports another.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from history_store import JsonHistory
from ui import dialogs

_PAGE_EMPTY, _PAGE_LIST = "empty", "list"
_DEFAULT_CLEAR_BODY = "The list of finished jobs is removed. The files that were saved are not touched."


@dataclass(frozen=True)
class HistoryRow:
    """What one entry looks like in the list.

    Attributes:
        title: The first line (a file name, a link, a channel).
        subtitle: When it ran, what came of it.
        icon_name: How it ended.
        tooltip: What the mouse shows over the row (full paths, the settings that were used).
        subtitle_lines: How many lines the subtitle may take.
        again_tooltip: What the "use again" button says it does, for this kind of entry.
        open_file: A file the row can open (the result), or None.
    """

    title: str
    subtitle: str
    icon_name: str
    tooltip: str = ""
    subtitle_lines: int = 1
    again_tooltip: str = "Use this again"
    open_file: str | None = None


def _icon_button(icon_name: str, tooltip: str, on_clicked: Callable[[], None]) -> Gtk.Button:
    button = Gtk.Button(icon_name=icon_name, tooltip_text=tooltip, valign=Gtk.Align.CENTER, css_classes=["flat"])
    button.connect("clicked", lambda _button: on_clicked())
    return button


class HistoryDialog(Adw.Dialog):
    """The list of the jobs one tool has finished, with what can be done with each.

    Args:
        title: The title of the dialog, for example "PDF History".
        history: Where the jobs are kept.
        describe: Makes the row of an entry.
        on_use_again: Called with an entry when the user wants to use it again. Returns whether it was applied (it
            is not while a job is running); the dialog closes when it was.
        on_open_folder: Called with the folder of an entry.
        on_open_file: Called with the file of a row that has one (the result).
        clear_body: What the confirmation of "Clear" says.
    """

    def __init__(
        self,
        title: str,
        history: JsonHistory,
        describe: Callable[[object], HistoryRow],
        on_use_again: Callable[[object], bool],
        on_open_folder: Callable[[str], None],
        on_open_file: Callable[[str], None] | None = None,
        clear_body: str = _DEFAULT_CLEAR_BODY,
    ) -> None:
        super().__init__(title=title, content_width=520, content_height=560)
        self._history = history
        self._describe = describe
        self._on_use_again = on_use_again
        self._on_open_folder = on_open_folder
        self._on_open_file = on_open_file
        self._clear_body = clear_body
        self._rows: list[Adw.ActionRow] = []

        self._list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"], margin_top=12,
                                 margin_bottom=12, margin_start=12, margin_end=12, valign=Gtk.Align.START)
        self._stack = Gtk.Stack(vexpand=True)
        self._stack.add_named(
            Adw.StatusPage(icon_name="view-list-symbolic", title="No History Yet",
                           description="Jobs you run show up here, so you can use them again."),
            _PAGE_EMPTY,
        )
        self._stack.add_named(Gtk.ScrolledWindow(child=Adw.Clamp(child=self._list, maximum_size=600)), _PAGE_LIST)

        self._clear_button = Gtk.Button(label="Clear", css_classes=["flat"])
        self._clear_button.connect("clicked", lambda _button: self._confirm_clear())
        header = Adw.HeaderBar()
        header.pack_start(self._clear_button)
        toolbar = Adw.ToolbarView(content=Adw.ToastOverlay(child=self._stack))
        toolbar.add_top_bar(header)
        self.set_child(toolbar)
        self.refresh()

    def refresh(self) -> None:
        """Show the history as it is now."""
        for row in self._rows:
            self._list.remove(row)
        self._rows.clear()
        entries = self._history.entries()
        for entry in entries:
            row = self._build_row(entry)
            self._list.append(row)
            self._rows.append(row)
        self._stack.set_visible_child_name(_PAGE_LIST if entries else _PAGE_EMPTY)
        self._clear_button.set_sensitive(bool(entries))

    def _build_row(self, entry) -> Adw.ActionRow:
        shown = self._describe(entry)
        row = Adw.ActionRow(
            title=shown.title, subtitle=shown.subtitle, use_markup=False, title_lines=1,
            subtitle_lines=shown.subtitle_lines, tooltip_text=shown.tooltip or None,
        )
        row.add_prefix(Gtk.Image.new_from_icon_name(shown.icon_name))
        row.add_suffix(_icon_button("view-refresh-symbolic", shown.again_tooltip, lambda: self._use(entry)))
        if shown.open_file and self._on_open_file is not None:
            row.add_suffix(_icon_button("document-open-symbolic", "Open the result", lambda: self._open_file(shown)))
        row.add_suffix(_icon_button("folder-open-symbolic", "Open the folder", lambda: self._open_folder(entry)))
        row.add_suffix(_icon_button("user-trash-symbolic", "Remove from the history", lambda: self._forget(entry)))
        return row

    def _open_file(self, shown: HistoryRow) -> None:
        if self._on_open_file is not None and shown.open_file:
            self._on_open_file(shown.open_file)

    def _open_folder(self, entry) -> None:
        self._on_open_folder(entry.output_dir)

    def _use(self, entry) -> None:
        if self._on_use_again(entry):
            self.close()

    def _forget(self, entry) -> None:
        self._history.delete(entry.id)
        self.refresh()

    def _confirm_clear(self) -> None:
        dialogs.confirm(
            self, "Clear the history?", self._clear_body, accept_id="clear", accept_label="Clear",
            on_accept=self._clear,
        )

    def _clear(self) -> None:
        self._history.clear()
        self.refresh()
