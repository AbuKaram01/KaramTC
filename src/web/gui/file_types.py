# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Choosing the file types to save: a row of the form that says what is chosen, and the list to choose from."""

from collections.abc import Callable

from gi.repository import Adw, Gtk

from ..telegram.formats import GROUPS, Format, TypeSelection


def _check() -> Gtk.CheckButton:
    return Gtk.CheckButton(valign=Gtk.Align.CENTER)


class FileTypesDialog(Adw.Dialog):
    """The formats in groups, each with a box to tick (as many as wanted), a search, and a place to type a format
    that is not in the list. Every change is made on ``selection`` at once and ``on_changed`` is told."""

    def __init__(self, selection: TypeSelection, on_changed: Callable[[], None]) -> None:
        super().__init__(title="File types", content_width=480, content_height=640)
        self._selection = selection
        self._on_changed = on_changed
        self._updating = False
        self._format_rows: list[tuple[Adw.PreferencesGroup, Adw.ActionRow, Gtk.CheckButton, Format]] = []
        self._extra_rows: list[tuple[Adw.ActionRow, str, Gtk.CheckButton]] = []

        self._search = Gtk.SearchEntry(placeholder_text="Search the types")
        self._search.connect("search-changed", lambda _entry: self._filter())
        self._add = Adw.EntryRow(title="Add another type (for example epub, djvu)", show_apply_button=True)
        self._add.connect("apply", self._on_add)
        self._toast = Adw.ToastOverlay()
        self._mine = Adw.PreferencesGroup(title="My types", description="The types you added")

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, margin_top=12, margin_bottom=18,
                          margin_start=12, margin_end=12)
        content.append(self._search)
        adding = Adw.PreferencesGroup(title="Not in the list?")
        adding.add(self._add)
        content.append(adding)
        content.append(self._mine)
        self._groups = []
        for title, formats in GROUPS:
            group = Adw.PreferencesGroup(title=title)
            for format_ in formats:
                self._add_format_row(group, format_)
            content.append(group)
            self._groups.append(group)

        clear = Gtk.Button(label="Clear", tooltip_text="Choose no type: every kind of file is saved")
        clear.connect("clicked", lambda _button: self._clear())
        done = Gtk.Button(label="Done", css_classes=["suggested-action"])
        done.connect("clicked", lambda _button: self.close())
        header = Adw.HeaderBar(show_end_title_buttons=False, show_start_title_buttons=False)
        header.pack_start(clear)
        header.pack_end(done)
        self._toast.set_child(Gtk.ScrolledWindow(child=Adw.Clamp(child=content, maximum_size=600), vexpand=True))
        toolbar = Adw.ToolbarView(content=self._toast)
        toolbar.add_top_bar(header)
        self.set_child(toolbar)
        self._rebuild_extras()
        self._refresh_checks()

    # --- the list ---

    def _add_format_row(self, group: Adw.PreferencesGroup, format_: Format) -> None:
        row = Adw.ActionRow(title=format_.label, subtitle=format_.shown, use_markup=False)
        check = _check()
        check.connect("toggled", lambda button, f=format_: self._on_format_toggled(f, button.get_active()))
        row.add_prefix(check)
        row.set_activatable_widget(check)
        group.add(row)
        self._format_rows.append((group, row, check, format_))

    def _rebuild_extras(self) -> None:
        for row, _name, _check_button in self._extra_rows:
            self._mine.remove(row)
        self._extra_rows.clear()
        for name in self._selection.extras:
            row = Adw.ActionRow(title=f".{name}", use_markup=False)
            check = _check()
            check.connect("toggled", lambda button, n=name: self._on_extra_toggled(n, button.get_active()))
            forget = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Remove from the list",
                                valign=Gtk.Align.CENTER, css_classes=["flat"])
            forget.connect("clicked", lambda _button, n=name: self._forget(n))
            row.add_prefix(check)
            row.add_suffix(forget)
            row.set_activatable_widget(check)
            self._mine.add(row)
            self._extra_rows.append((row, name, check))
        self._mine.set_visible(bool(self._extra_rows))

    def _refresh_checks(self) -> None:
        """Show what the selection says, without taking it for the user's doing."""
        self._updating = True
        try:
            for _group, _row, check, format_ in self._format_rows:
                partly = self._selection.is_partly_checked(format_)
                check.set_inconsistent(partly)
                check.set_active(self._selection.is_checked(format_))
            for _row, name, check in self._extra_rows:
                check.set_active(self._selection.is_extra_checked(name))
        finally:
            self._updating = False

    def _filter(self) -> None:
        """Keep the formats that have the search in their name or extensions; hide the groups left empty."""
        wanted = self._search.get_text().strip().lower().lstrip(".")
        shown_in: dict[Adw.PreferencesGroup, bool] = {group: False for group in self._groups}
        for group, row, _check, format_ in self._format_rows:
            match = not wanted or wanted in format_.label.lower() or any(wanted in e for e in format_.extensions)
            row.set_visible(match)
            shown_in[group] = shown_in[group] or match
        for group, shown in shown_in.items():
            group.set_visible(shown)
        for row, name, _check_button in self._extra_rows:
            row.set_visible(not wanted or wanted in name)

    # --- what the user does ---

    def _on_format_toggled(self, format_: Format, checked: bool) -> None:
        if self._updating:
            return
        self._selection.set_checked(format_, checked)
        self._refresh_checks()  # a format ticked as a whole is no longer "partly" ticked
        self._on_changed()

    def _on_extra_toggled(self, name: str, checked: bool) -> None:
        if self._updating:
            return
        self._selection.set_extra_checked(name, checked)
        self._on_changed()

    def _on_add(self, row: Adw.EntryRow) -> None:
        accepted, ignored = self._selection.add(row.get_text())
        if accepted:
            row.set_text("")
        self._rebuild_extras()
        self._refresh_checks()
        self._filter()
        if ignored:
            self._toast.add_toast(Adw.Toast(title="Not a file type: " + ", ".join(ignored)))
        if accepted:
            self._on_changed()

    def _forget(self, name: str) -> None:
        self._selection.forget(name)
        self._rebuild_extras()
        self._on_changed()

    def _clear(self) -> None:
        self._selection.clear()
        self._refresh_checks()
        self._on_changed()


class FileTypesRow(Adw.ActionRow):
    """A row of the form: "File types" and what is chosen; pressing it opens the list."""

    def __init__(self, selection: TypeSelection, on_changed: Callable[[], None] = lambda: None) -> None:
        super().__init__(title="File types", activatable=True, use_markup=False)
        self._selection = selection
        self._on_changed = on_changed
        self.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
        self.connect("activated", lambda _row: self._open())
        self._refresh()

    @property
    def selection(self) -> TypeSelection:
        return self._selection

    @property
    def selected(self) -> frozenset[str]:
        return self._selection.selected

    def _open(self) -> None:
        FileTypesDialog(self._selection, self._changed).present(self)

    def _changed(self) -> None:
        self._refresh()
        self._on_changed()

    def _refresh(self) -> None:
        self.set_subtitle(self._selection.summary())
