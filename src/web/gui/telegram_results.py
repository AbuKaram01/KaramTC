# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Live progress of an archive: a status line with the counts, and one row per file saved or failed. A run of
several channels shows which channel is under way and a line for each channel that ends."""

from collections.abc import Callable

from gi.repository import Adw, Gtk

from ..telegram import ArchiveStats, SaveMode
from ..telegram.batch import BatchEvent, BatchEventKind, JobResult
from .presentation import EventRow
from .results import build_row
from .telegram_presentation import (
    batch_headline,
    channel_icon,
    channel_line,
    describe_archive_event,
    finish_headline,
    sum_stats,
    summarize_stats,
)

_MAX_VISIBLE_ROWS = 300
_LIST_MIN_HEIGHT = 200
_STARTING_MESSAGE = "Connecting to Telegram…"
_STOPPING_MESSAGE = "Stopping…"


class TelegramResults(Gtk.Box):
    """``on_open_folder`` is given the folder of the channel whose button was pressed."""

    def __init__(self, on_open_folder: Callable[[str], None]):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12, vexpand=True)
        self._on_open_folder = on_open_folder
        self._total = 1  # how many channels this run has
        self._index = 0  # the one under way
        self._label = ""
        self._mode = SaveMode.BOTH
        self._finished = ArchiveStats()  # the counts of the channels that are done
        self._current = ArchiveStats()  # and of the one under way
        self._folders: dict[int, str] = {}  # the folder of each channel that has settings
        self._started: set[int] = set()  # the channels whose turn came
        self._reported: set[int] = set()  # the channels that have a line in the list
        self._rows: list[Adw.ActionRow] = []

        self._spinner = Gtk.Spinner()
        self._status = Gtk.Label(xalign=0, hexpand=True, wrap=True)
        self._open_button = Gtk.Button(label="Open Folder", valign=Gtk.Align.CENTER)
        self._open_button.connect("clicked", lambda _button: self._open_single())
        self._list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])

        status_line = Gtk.Box(spacing=12)
        for widget in (self._spinner, self._status, self._open_button):
            status_line.append(widget)
        self.append(status_line)
        self.append(
            Gtk.ScrolledWindow(
                child=self._list, vexpand=True, min_content_height=_LIST_MIN_HEIGHT,
                hscrollbar_policy=Gtk.PolicyType.NEVER,
            )
        )
        self.set_visible(False)

    @property
    def stats(self) -> ArchiveStats:
        """The counts of the run so far: the channels that are done and the one under way."""
        return sum_stats(self._finished, self._current)

    @property
    def row_count(self) -> int:
        return len(self._rows)

    def start(self, total: int = 1) -> None:
        """A run of ``total`` channels begins."""
        self._total, self._index, self._label = total, 0, ""
        self._mode = SaveMode.BOTH
        self._finished = self._current = ArchiveStats()
        self._folders.clear()
        self._started.clear()
        self._reported.clear()
        for row in self._rows:
            self._list.remove(row)
        self._rows.clear()
        self._status.set_text(_STARTING_MESSAGE)
        self._spinner.set_visible(True)
        self._spinner.start()
        self._open_button.set_visible(False)
        self.set_visible(True)

    def handle(self, event: BatchEvent) -> None:
        if event.kind is BatchEventKind.STARTED:
            self._index, self._label = event.index, event.job.label
            self._started.add(event.index)
            self._mode = event.settings.mode if event.settings is not None else SaveMode.BOTH
            self._current = ArchiveStats()
            if event.settings is not None:
                self._folders[event.index] = str((event.settings.text_path or event.settings.files_dir).parent)
            self._status.set_text(self._prefix() + "Starting…")
        elif event.kind is BatchEventKind.EVENT:
            self._current = event.event.stats
            described = describe_archive_event(event.event)
            if described is not None:
                self._add(build_row(self._with_channel(described)))
            self._status.set_text(self._prefix() + summarize_stats(self._current, self._mode))
        else:
            self._finished = sum_stats(self._finished, event.result.stats)
            self._current = ArchiveStats()
            if self._total > 1:
                started = event.index in self._started
                self._report(event.index, JobResult(event.job, event.result, started, event.settings))

    def show_stopping(self) -> None:
        self._status.set_text(_STOPPING_MESSAGE)

    def finish(self, results: list[JobResult]) -> None:
        """The run is over; ``results`` is what every channel came to."""
        for index, job in enumerate(results):
            if self._total > 1 and index not in self._reported:
                self._report(index, job)  # one that never got to say so itself
        self._spinner.stop()
        self._spinner.set_visible(False)
        if len(results) == 1:
            job = results[0]
            mode = job.settings.mode if job.settings is not None else SaveMode.BOTH
            self._status.set_text(f"{finish_headline(job.result)} · {summarize_stats(job.result.stats, mode)}")
            self._open_button.set_visible(job.result.stats.texts > 0 or job.result.stats.files > 0)
        else:
            total = sum_stats(*(job.result.stats for job in results))
            self._status.set_text(f"{batch_headline(results)} · {summarize_stats(total, SaveMode.BOTH)}")
            self._open_button.set_visible(False)  # each channel has its own button in the list
        self._finished, self._current = sum_stats(*(job.result.stats for job in results)), ArchiveStats()

    # --- the rows ---

    def _prefix(self) -> str:
        return f"Channel {self._index + 1} of {self._total} · {self._label} · " if self._total > 1 else ""

    def _with_channel(self, row: EventRow) -> EventRow:
        """In a run of several channels each row says which channel it is about."""
        if self._total == 1:
            return row
        subtitle = f"{self._label} · {row.subtitle}" if row.subtitle else self._label
        return EventRow(row.title, subtitle, row.icon_name)

    def _add(self, widget: Adw.ActionRow) -> None:
        self._list.prepend(widget)
        self._rows.append(widget)
        if len(self._rows) > _MAX_VISIBLE_ROWS:
            self._list.remove(self._rows.pop(0))

    def _report(self, index: int, job: JobResult) -> None:
        """A line for a channel that is over: its name, how it ended, its counts, and a button for its folder."""
        self._reported.add(index)
        row = Adw.ActionRow(title=job.job.label, subtitle=channel_line(job), use_markup=False, subtitle_lines=3)
        row.add_prefix(Gtk.Image.new_from_icon_name(channel_icon(job)))
        folder = self._folders.get(index)
        stats = job.result.stats
        if folder is not None and (stats.texts > 0 or stats.files > 0):
            button = Gtk.Button(
                icon_name="folder-open-symbolic", tooltip_text="Open this channel's folder", valign=Gtk.Align.CENTER,
                css_classes=["flat"],
            )
            button.connect("clicked", lambda _button, path=folder: self._on_open_folder(path))
            row.add_suffix(button)
        self._add(row)

    def _open_single(self) -> None:
        folder = self._folders.get(0)
        if folder is not None:
            self._on_open_folder(folder)
