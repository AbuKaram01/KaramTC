# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""What the Telegram tab shows for what the archiver reports: pure functions, so they can be tested without a window."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..core.history import TelegramHistoryEntry
from ..telegram import ArchiveEvent, ArchiveResult, ArchiveStats, EventKind, Outcome, SaveMode
from ..telegram.channels import describe_profile
from ..telegram.history import profile_from_entry
from .presentation import EventRow, format_when, outcome_label

if TYPE_CHECKING:
    # Only for the annotations: importing it would load the archiver, and with it telethon, to show the history.
    from ..telegram.batch import JobResult

_ICONS = {
    EventKind.SAVED: "object-select-symbolic",
    EventKind.FAILED: "dialog-warning-symbolic",
    EventKind.NOTICE: "preferences-system-time-symbolic",
}


def describe_archive_event(event: ArchiveEvent) -> EventRow | None:
    """The row for an event, or None when it only carries new counts (it has no row)."""
    if event.kind is EventKind.PROGRESS:
        return None
    return EventRow(event.title, event.detail, _ICONS[event.kind])


def summarize_stats(stats: ArchiveStats, mode: SaveMode) -> str:
    """The counts, naming only what the mode saves: ``Messages 40 · Texts 38 · Files 5 · Skipped 0 · Failed 1``."""
    parts = [f"Messages {stats.messages}"]
    if mode.saves_text:
        parts.append(f"Texts {stats.texts}")
    if mode.saves_files:
        parts.extend([f"Files {stats.files}", f"Skipped {stats.skipped}", f"Failed {stats.failed}"])
    return " · ".join(parts)


def finish_headline(result: ArchiveResult) -> str:
    if result.outcome is Outcome.FAILED:
        return f"Stopped by an error: {result.error}"
    return "Stopped" if result.outcome is Outcome.STOPPED else "Done"


def finish_notification(result: ArchiveResult, mode: SaveMode) -> tuple[str, str]:
    """The title and the text of the desktop notification shown when an archive ends."""
    return f"Textrium: {finish_headline(result)}", summarize_stats(result.stats, mode)


def sum_stats(*stats: ArchiveStats) -> ArchiveStats:
    """The counts of several channels together."""
    return ArchiveStats(
        messages=sum(s.messages for s in stats), texts=sum(s.texts for s in stats), files=sum(s.files for s in stats),
        skipped=sum(s.skipped for s in stats), failed=sum(s.failed for s in stats),
    )


def channel_icon(job: JobResult) -> str:
    """The icon in front of a channel's line of the results: how that channel ended."""
    if not job.started:
        return "media-skip-forward-symbolic"
    return {
        Outcome.DONE: "object-select-symbolic",
        Outcome.STOPPED: "media-playback-stop-symbolic",
        Outcome.FAILED: "dialog-warning-symbolic",
    }[job.result.outcome]


def channel_line(job: JobResult) -> str:
    """What a channel's line of the results says about it: how it ended and its counts."""
    if not job.started:
        return "Not started"
    mode = job.settings.mode if job.settings is not None else SaveMode.BOTH
    return f"{finish_headline(job.result)} · {summarize_stats(job.result.stats, mode)}"


def batch_headline(results: list[JobResult]) -> str:
    """One line for a run of several channels: ``5 channels: 3 done, 1 stopped, 1 not started``."""
    done = sum(1 for r in results if r.started and r.result.outcome is Outcome.DONE)
    stopped = sum(1 for r in results if r.started and r.result.outcome is Outcome.STOPPED)
    failed = sum(1 for r in results if r.started and r.result.outcome is Outcome.FAILED)
    waiting = sum(1 for r in results if not r.started)
    named = ((done, "done"), (stopped, "stopped"), (failed, "failed"), (waiting, "not started"))
    return f"{len(results)} channels: " + ", ".join(f"{count} {word}" for count, word in named if count)


def batch_notification(results: list[JobResult]) -> tuple[str, str]:
    """The title and the text of the desktop notification shown when a run of several channels ends."""
    total = sum_stats(*(r.result.stats for r in results))
    return f"Textrium: {batch_headline(results)}", summarize_stats(total, SaveMode.BOTH)


def describe_telegram_entry(entry: TelegramHistoryEntry) -> EventRow:
    """The row of a channel's run in the history: the channel, when, what was counted and how it ended."""
    mode = profile_from_entry(entry).mode
    stats = ArchiveStats(
        messages=entry.messages, texts=entry.texts, files=entry.files, skipped=entry.skipped, failed=entry.failed,
    )
    subtitle = f"{format_when(entry.started_at)} · {summarize_stats(stats, mode)}{outcome_label(entry.outcome)}"
    return EventRow(entry.channel, subtitle, "mail-send-symbolic")


def telegram_entry_tooltip(entry: TelegramHistoryEntry) -> str:
    """What the mouse shows over the row: the channel, how it was set up, and its folder."""
    return "\n".join([entry.channel, describe_profile(profile_from_entry(entry)), entry.output_dir])

