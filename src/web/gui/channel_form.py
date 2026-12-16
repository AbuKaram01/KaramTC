# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The settings of one channel: the form, and the dialog that adds a channel or edits one."""

from collections.abc import Callable, Iterable
from datetime import date, timedelta

from gi.repository import Adw, Gtk

from ..telegram.channel import ChannelError, parse_channel
from ..telegram.channels import MODE_LABELS, MODES, ChannelProfile, new_profile
from ..telegram.formats import TypeSelection
from ..telegram.period import CHOICES, CUSTOM, known_key, parse_day
from ..telegram.words import read_words
from .date_row import DateRow
from .file_types import FileTypesRow

_MODE_LABELS = tuple(MODE_LABELS[mode] for mode in MODES)
_PERIOD_KEYS = tuple(choice.key for choice in CHOICES)
_PERIOD_LABELS = tuple(choice.label for choice in CHOICES)


class ChannelForm(Gtk.Box):
    """What to save from a channel, for which period, and with which limits. ``profile`` fills it in (None: a new
    channel); ``on_extras_changed`` is told when the user adds or removes a file type of their own, because those are
    kept for every channel."""

    def __init__(
        self,
        profile: ChannelProfile | None,
        extras: Iterable[str],
        on_extras_changed: Callable[[TypeSelection], None] = lambda selection: None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        start = profile or ChannelProfile(id="", channel="")
        self._id = start.id
        self._on_extras_changed = on_extras_changed
        today = date.today()

        self._mode = Adw.ComboRow(title="What to save", model=Gtk.StringList.new(list(_MODE_LABELS)))
        self._mode.set_selected(MODES.index(start.mode))
        self._mode.connect("notify::selected", self._on_mode_changed)
        self._channel = Adw.EntryRow(title="Channel (username, link or number)")
        self._channel.set_text(start.channel)
        self._channel.connect("changed", lambda row: row.remove_css_class("error"))
        self._period = Adw.ComboRow(
            title="Time period", subtitle="Only the messages sent in this period are saved",
            model=Gtk.StringList.new(list(_PERIOD_LABELS)),
        )
        self._period.set_selected(_PERIOD_KEYS.index(known_key(start.period)))
        self._period.connect("notify::selected", lambda *_args: self._show_period_rows())
        self._first_day = DateRow("From", parse_day(start.period_from) or today - timedelta(days=7))
        self._last_day = DateRow("To", parse_day(start.period_to) or today)

        self._words = Adw.EntryRow(title="Text has one of these words or phrases (separated by commas)")
        self._words.set_text(", ".join(start.text_words))
        self._text_filters = Adw.ExpanderRow(title="Only some texts", subtitle="Optional")
        self._text_filters.add_row(self._words)
        self._file_types = FileTypesRow(TypeSelection(start.file_types, extras), self._types_changed)
        self._name = Adw.EntryRow(title="File name has one of these words (separated by commas)")
        self._name.set_text(", ".join(start.name_words))
        self._filters = Adw.ExpanderRow(title="Only some files", subtitle="Optional")
        self._filters.add_row(self._file_types)
        self._filters.add_row(self._name)
        self._resume = Adw.SwitchRow(
            title="Continue from where it stopped", subtitle="Skip what an earlier run already saved",
            active=start.resume,
        )

        group = Adw.PreferencesGroup()
        for row in (
            self._channel, self._mode, self._period, self._first_day, self._last_day, self._text_filters,
            self._filters, self._resume,
        ):
            group.add(row)
        self.append(group)
        self._on_mode_changed()
        self._show_period_rows()

    # --- what shows ---

    def _selected_mode(self):
        return MODES[self._mode.get_selected()]

    def _selected_period(self) -> str:
        return _PERIOD_KEYS[self._period.get_selected()]

    def _on_mode_changed(self, *_args) -> None:
        mode = self._selected_mode()
        self._filters.set_visible(mode.saves_files)
        self._text_filters.set_visible(mode.saves_text)

    def _show_period_rows(self) -> None:
        """The two days are only asked for when the period is a custom range."""
        custom = self._selected_period() == CUSTOM
        self._first_day.set_visible(custom)
        self._last_day.set_visible(custom)

    def _types_changed(self) -> None:
        self._on_extras_changed(self._file_types.selection)

    # --- what the user chose ---

    def problem(self) -> str | None:
        """What stops this from being saved as a channel (and the row that needs the user's attention is marked)."""
        try:
            parse_channel(self._channel.get_text())
        except ChannelError as error:
            self._channel.add_css_class("error")
            self._channel.grab_focus()
            return str(error)
        if self._selected_period() == CUSTOM and self._first_day.date > self._last_day.date:
            return "The first day is after the last day."
        return None

    def profile(self, enabled: bool = True) -> ChannelProfile:
        """The channel as the form has it now (``problem`` says whether it can be used)."""
        chosen = dict(
            mode=self._selected_mode(),
            period=self._selected_period(),
            period_from=self._first_day.date.isoformat(),
            period_to=self._last_day.date.isoformat(),
            file_types=self._file_types.selected,
            name_words=read_words(self._name.get_text()),
            text_words=read_words(self._words.get_text()),
            resume=self._resume.get_active(),
            enabled=enabled,
        )
        channel = self._channel.get_text().strip()
        if self._id:
            return ChannelProfile(id=self._id, channel=channel, **chosen)
        return new_profile(channel, **chosen)


class ChannelDialog(Adw.Dialog):
    """Adds a channel or edits one. ``validate`` says why a channel cannot be kept (a channel already in the list)
    and ``on_saved`` receives the channel when the user presses Save."""

    def __init__(
        self,
        profile: ChannelProfile | None,
        extras: Iterable[str],
        validate: Callable[[ChannelProfile], str | None],
        on_saved: Callable[[ChannelProfile], None],
        on_extras_changed: Callable[[TypeSelection], None] = lambda selection: None,
    ) -> None:
        super().__init__(
            title="Edit Channel" if profile and profile.id else "Add Channel", content_width=520, content_height=720,
        )
        self._enabled = profile.enabled if profile else True
        self._validate = validate
        self._on_saved = on_saved
        self.form = ChannelForm(profile, extras, on_extras_changed)
        self._toast = Adw.ToastOverlay()
        self._toast.set_child(
            Gtk.ScrolledWindow(
                child=Adw.Clamp(child=self.form, maximum_size=600, margin_top=12, margin_bottom=18, margin_start=12,
                                margin_end=12),
                vexpand=True,
            )
        )
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda _button: self.close())
        self.save_button = Gtk.Button(label="Save", css_classes=["suggested-action"])
        self.save_button.connect("clicked", lambda _button: self.save())
        header = Adw.HeaderBar(show_end_title_buttons=False, show_start_title_buttons=False)
        header.pack_start(cancel)
        header.pack_end(self.save_button)
        toolbar = Adw.ToolbarView(content=self._toast)
        toolbar.add_top_bar(header)
        self.set_child(toolbar)

    def save(self) -> None:
        """Keep the channel when it is fine; otherwise say why not and stay open."""
        problem = self.form.problem()
        candidate = self.form.profile(self._enabled)
        if problem is None:
            problem = self._validate(candidate)
        if problem is not None:
            self._toast.add_toast(Adw.Toast(title=problem))
            return
        self._on_saved(candidate)
        self.close()
