# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""What the Telegram archiver is asked to do and what it reports back: plain data, no Telegram library involved."""

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path


class SaveMode(Enum):
    TEXT = "text"
    FILES = "files"
    BOTH = "both"

    @property
    def saves_text(self) -> bool:
        return self in (SaveMode.TEXT, SaveMode.BOTH)

    @property
    def saves_files(self) -> bool:
        return self in (SaveMode.FILES, SaveMode.BOTH)


@dataclass(frozen=True)
class ArchiveSettings:
    channel: str  # as the user typed it: a username, a t.me link or a number
    mode: SaveMode
    text_path: Path | None = None  # the file the messages are written to (when the mode saves text)
    files_dir: Path | None = None  # the folder the attachments go to (when the mode saves files)
    extensions: frozenset[str] = frozenset()  # lower case, without the dot; empty means every kind of file
    # Words and phrases as typed. A message's text is saved only when it has one of ``text_words`` in it, and a file
    # (not a photo) only when its name has one of ``name_words``; empty means no limit. See ``words``.
    text_words: tuple[str, ...] = ()
    name_words: tuple[str, ...] = ()
    resume: bool = True  # continue from where the last run of this channel stopped
    # The period to save, as two moments with a time zone: messages sent from ``since`` (included) until ``until``
    # (not included). None on a side means no limit on that side.
    since: datetime | None = None
    until: datetime | None = None

    def problem(self) -> str | None:
        """A sentence telling the user what is missing, or None when the settings can be run."""
        if not self.channel.strip():
            return "Type the channel's username, link or number."
        if self.mode.saves_text and self.text_path is None:
            return "Choose where to save the messages."
        if self.mode.saves_files and self.files_dir is None:
            return "Choose where to save the files."
        if self.since is not None and self.until is not None and self.since >= self.until:
            return "The time period ends before it starts."
        return None


class EventKind(Enum):
    SAVED = "saved"  # a file was downloaded
    FAILED = "failed"  # a file could not be downloaded
    NOTICE = "notice"  # something the user should know: Telegram asked the archiver to wait
    PROGRESS = "progress"  # nothing but new counts


@dataclass(frozen=True)
class ArchiveStats:
    messages: int = 0  # looked at
    texts: int = 0  # written to the text file
    files: int = 0  # downloaded
    skipped: int = 0  # files that were already on disk
    failed: int = 0  # files that could not be downloaded


@dataclass(frozen=True)
class ArchiveEvent:
    kind: EventKind
    title: str = ""  # the file name, or the notice
    detail: str = ""
    stats: ArchiveStats = ArchiveStats()  # the counts as they were when this happened


class Outcome(Enum):
    DONE = "done"
    STOPPED = "stopped"  # the user stopped it; what was done stays done
    FAILED = "failed"  # it could not go on; see ArchiveResult.error


@dataclass(frozen=True)
class ArchiveResult:
    outcome: Outcome
    stats: ArchiveStats
    error: str = ""
