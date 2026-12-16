# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A settings row that shows a date and lets the user pick another one from a calendar."""

from collections.abc import Callable
from datetime import date

from gi.repository import Adw, GLib, Gtk


class DateRow(Adw.ActionRow):
    """The title on the left and the chosen day on a button at the right; the button opens a calendar.

    The calendar stays open until the user clicks elsewhere or presses Escape: it has several buttons of its own
    (months, years), so a click on it cannot be told apart from a choice of the day.
    """

    def __init__(self, title: str, day: date, on_changed: Callable[[date], None] = lambda day: None):
        super().__init__(title=title, use_markup=False)
        self._day = day
        self._on_changed = on_changed
        self._calendar = Gtk.Calendar()
        self._calendar.select_day(_glib_date(day))
        self._calendar.connect("day-selected", self._on_picked)
        popover = Gtk.Popover(child=self._calendar)
        self._button = Gtk.MenuButton(
            label=day.isoformat(), valign=Gtk.Align.CENTER, css_classes=["flat"], popover=popover,
        )
        self.add_suffix(self._button)
        self.set_activatable_widget(self._button)

    @property
    def date(self) -> date:
        return self._day

    def set_date(self, day: date) -> None:
        """Show another day, without telling ``on_changed`` (the caller chose it)."""
        self._day = day
        self._button.set_label(day.isoformat())
        self._calendar.handler_block_by_func(self._on_picked)
        try:
            self._calendar.select_day(_glib_date(day))
        finally:
            self._calendar.handler_unblock_by_func(self._on_picked)

    def _on_picked(self, calendar: Gtk.Calendar) -> None:
        chosen = calendar.get_date()
        day = date(chosen.get_year(), chosen.get_month(), chosen.get_day_of_month())
        if day != self._day:
            self._day = day
            self._button.set_label(day.isoformat())
            self._on_changed(day)


def _glib_date(day: date) -> GLib.DateTime:
    return GLib.DateTime.new_local(day.year, day.month, day.day, 0, 0, 0)
