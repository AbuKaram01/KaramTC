# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""What the history keeps of the run of a Telegram channel, and how an entry of it becomes a channel again."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..core.history import TelegramHistoryEntry, new_telegram_entry
from .channels import ChannelProfile, chosen_settings, profile_from_settings
from .models import Outcome

if TYPE_CHECKING:
    # Only for the annotation: importing it would load the archiver, and with it telethon, to read the history.
    from .batch import JobResult

_OUTCOMES = {Outcome.DONE: "done", Outcome.STOPPED: "stopped", Outcome.FAILED: "error"}


def history_entry(profile: ChannelProfile, job: JobResult) -> TelegramHistoryEntry | None:
    """The entry for a channel that was run, or None when there is nothing to keep: it never started, or it did
    not look at, save, skip or fail anything (like the jobs of articles, which are kept only when they did)."""
    stats = job.result.stats
    counts = (stats.messages, stats.texts, stats.files, stats.skipped, stats.failed)
    if not job.started or job.settings is None or not any(counts):
        return None
    folder = (job.settings.text_path or job.settings.files_dir).parent
    return new_telegram_entry(
        profile.channel, str(folder), _OUTCOMES[job.result.outcome], counts, chosen_settings(profile),
    )


def profile_from_entry(entry: TelegramHistoryEntry) -> ChannelProfile:
    """The channel as it was set up for that run, to be added to the list (its id is empty until it is)."""
    return profile_from_settings(entry.channel, entry.settings)
