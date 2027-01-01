# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The history of one tool: a short list of the jobs that ended, kept in a small JSON file of its own.

Every tool has a history of its own (``history/pdf.json``, ``history/image.json``, ``history/media.json``,
``history/articles.json`` and ``history/telegram.json`` in the data folder). Nothing is shared: clearing the
history of one tool leaves the others alone.

``JsonHistory`` is the store; what an entry looks like is up to the tool, which tells the store how to read and
write one. ``LocalHistory`` is the history of the three tools that work on a file of the user's (PDF, Image and
Audio/Video). The Articles and Telegram tools keep their own kinds of entries in ``web.core.history``.

The file is read and written whole (a few hundred short entries at most) and written atomically, then flushed to
the disk, so that neither a crash nor a power cut leaves it half-written. This module has no GTK in it.
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Generic, TypeVar

from atomic_file import replace_file
from config import history_dir

# A read that the system refuses (Windows, while another program has the file) is tried again a few times.
_READ_ATTEMPTS = 4
_READ_WAIT = 0.01  # seconds, times the number of the attempt

OUTCOMES = ("done", "stopped", "error")
DEFAULT_HISTORY_LIMIT = 200
MIN_HISTORY_LIMIT = 10
MAX_HISTORY_LIMIT = 10_000

# The most characters of an error message that an entry keeps: the history is a list, not a log.
_SUMMARY_MAX = 160

E = TypeVar("E")


def now_utc() -> str:
    """The present time as the history keeps it: ISO 8601, UTC, to the second."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id() -> str:
    """A short random id for an entry."""
    return uuid.uuid4().hex[:12]


def clamp_limit(limit: int) -> int:
    """How many entries to keep: *limit* inside the allowed range, so that a hand-edited file cannot make the
    history delete everything (or grow without end)."""
    return min(max(limit, MIN_HISTORY_LIMIT), MAX_HISTORY_LIMIT)


class JsonHistory(Generic[E]):
    """A list of entries in a JSON file, the newest first.

    Args:
        path: The file.
        parse: Makes an entry from what was read from the file, or returns None when it is not a valid entry (a
            hand-edited file): such an entry is skipped.
        dump: Makes the JSON form of an entry.

    An entry has an ``id`` and a ``started_at`` (ISO 8601, UTC).
    """

    def __init__(self, path: Path, parse: Callable[[object], E | None], dump: Callable[[E], dict]):
        self._path = Path(path)
        self._parse = parse
        self._dump = dump
        # The jobs of different tabs end on the main thread, but a test (or a later change) may write from another:
        # a read-modify-write of the file must never interleave with another one.
        self._lock = threading.RLock()

    @property
    def path(self) -> Path:
        return self._path

    def entries(self) -> list[E]:
        """Every entry, the newest first. A damaged file is set aside and gives an empty history."""
        return self._read() or []

    def _read(self) -> list[E] | None:
        """Every entry, or None when the file cannot be read right now (it is then left alone, and not written over).

        Only a file whose content is not a history is set aside; one that is refused for a moment (Windows, while
        another program has it) is a good file and stays.
        """
        with self._lock:
            for attempt in range(1, _READ_ATTEMPTS + 1):
                try:
                    data = json.loads(self._path.read_text(encoding="utf-8"))
                    if not isinstance(data, list):
                        raise ValueError("not a list")
                except FileNotFoundError:
                    return []
                except ValueError:
                    self._set_aside()
                    return []
                except OSError:
                    if os.name == "nt" and attempt < _READ_ATTEMPTS:
                        time.sleep(_READ_WAIT * attempt)
                        continue
                    return None
                found = [entry for entry in map(self._parse, data) if entry is not None]
                return sorted(found, key=lambda entry: entry.started_at, reverse=True)
            return None

    def add(self, entry: E, keep: int) -> None:
        """Add an entry and drop the oldest ones beyond ``keep``."""
        with self._lock:
            entries = self._read()
            if entries is not None:
                self._write([entry, *entries][:keep])

    def delete(self, entry_id: str) -> None:
        with self._lock:
            entries = self._read()
            if entries is not None:
                self._write([entry for entry in entries if entry.id != entry_id])

    def clear(self) -> None:
        with self._lock:
            self._write([])

    def update(self, entry_id: str, change: Callable[[E], E]) -> bool:
        """Replace the entry with this id by ``change(entry)``. Returns False when there is no such entry (it was
        forgotten, or pushed out by newer ones)."""
        with self._lock:
            entries = self._read() or []
            for position, entry in enumerate(entries):
                if entry.id == entry_id:
                    entries[position] = change(entry)
                    self._write(entries)
                    return True
            return False

    def _write(self, entries: list[E]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_name(self._path.name + ".tmp")
        saved = json.dumps([self._dump(entry) for entry in entries], indent=2, ensure_ascii=False)
        with open(temporary, "w", encoding="utf-8") as handle:
            handle.write(saved)
            handle.flush()
            os.fsync(handle.fileno())  # on the disk before the old file is replaced: a power cut keeps one of them
        replace_file(temporary, self._path)

    def _set_aside(self) -> None:
        try:
            os.replace(self._path, self._path.with_name(self._path.name + ".broken"))
        except OSError:
            pass


# --- The tools that work on a file of the user's: PDF, Image, Audio/Video ---


@dataclass(frozen=True)
class LocalEntry:
    """One job of the PDF, Image or Audio/Video tool.

    Attributes:
        source: The file that was processed (the PDF, the image or the recording).
        output_dir: The folder to open for the result.
        outputs: The files that were written (the text file, the searchable PDF, the subtitles).
        outcome: One of OUTCOMES.
        summary: One short line about the job: what was done, or why it stopped.
    """

    id: str
    started_at: str  # ISO 8601, UTC
    source: str
    output_dir: str
    outputs: tuple[str, ...]
    outcome: str
    summary: str

    def with_output(self, path: str) -> LocalEntry:
        """The entry with one more file that was written, and its folder as the one to open."""
        if path in self.outputs:
            return self
        return replace(self, outputs=(*self.outputs, path), output_dir=os.path.dirname(path) or self.output_dir)


def new_local_entry(
    source: str, output_dir: str, outputs: tuple[str, ...], outcome: str, summary: str,
) -> LocalEntry:
    """An entry for a job that ended just now."""
    return LocalEntry(
        id=new_id(), started_at=now_utc(), source=source, output_dir=output_dir, outputs=tuple(outputs),
        outcome=outcome, summary=" ".join(summary.split())[:_SUMMARY_MAX],
    )


def _dump_local(entry: LocalEntry) -> dict:
    return asdict(entry)


def _parse_local(data) -> LocalEntry | None:
    if not isinstance(data, dict):
        return None
    outputs = data.get("outputs")
    if not isinstance(outputs, list) or not all(isinstance(path, str) for path in outputs):
        return None
    try:
        entry = LocalEntry(**{**data, "outputs": tuple(outputs)})
    except TypeError:
        return None
    texts = (entry.id, entry.started_at, entry.source, entry.output_dir, entry.outcome, entry.summary)
    return entry if all(isinstance(text, str) for text in texts) and entry.source else None


def local_history_path(tool: str, folder: str | None = None) -> Path:
    """The file that keeps the history of a tool, in the history folder (or in *folder*)."""
    return Path(folder or history_dir()) / f"{tool}.json"


class LocalHistory(JsonHistory[LocalEntry]):
    """The history of the PDF, the Image or the Audio/Video tool."""

    def __init__(self, tool: str, path: Path | None = None):
        super().__init__(path or local_history_path(tool), _parse_local, _dump_local)
        self.tool = tool


# --- What the history says about a job (pure functions: no GTK, so that they are easy to test) ---

OUTCOME_ICONS = {
    "done": "object-select-symbolic",
    "stopped": "media-playback-stop-symbolic",
    "error": "dialog-warning-symbolic",
}
_OUTCOME_LABELS = {"done": "", "stopped": " \u00b7 Stopped", "error": " \u00b7 Stopped by an error"}


def format_when(iso_time: str) -> str:
    """A time saved in the history (UTC, ISO 8601) as the user's local date and time."""
    try:
        return datetime.fromisoformat(iso_time).astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return iso_time


def outcome_label(outcome: str) -> str:
    """What follows the counts of a job in the history when it did not end well (nothing when it did)."""
    return _OUTCOME_LABELS.get(outcome, "")


def job_outcome(cancelled: bool, error: str | None) -> str:
    """How a job ended, as the history records it: ``done``, ``stopped`` or ``error``."""
    if error:
        return "error"
    return "stopped" if cancelled else "done"
