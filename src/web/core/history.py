# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The history of the jobs that ended: what was asked, where it went and how it ended.

A small JSON file in the user's data folder. It is read and written whole (a few hundred short entries at most) and
written atomically, so a crash never leaves it half-written.

Two kinds of jobs are kept in the one list, the newest first: a job of article links, and the run of one Telegram
channel. A Telegram entry carries ``"kind": "telegram"`` in the file; an entry without a kind is an article job, as
every entry was before Telegram.
"""

import json
import os
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from .paths import data_dir

OUTCOMES = ("done", "stopped", "error")


@dataclass(frozen=True)
class HistoryEntry:
    id: str
    started_at: str  # ISO 8601, UTC
    urls: tuple[str, ...]  # the article links of the job, in the order they were added
    output_dir: str
    saved: int
    skipped: int
    failed: int
    outcome: str  # one of OUTCOMES


@dataclass(frozen=True)
class TelegramHistoryEntry:
    """The run of one Telegram channel. ``settings`` is what was chosen for the channel, in the form the Telegram
    package keeps it in (see ``web.telegram.history``): enough to set the channel up again."""

    id: str
    started_at: str  # ISO 8601, UTC
    channel: str  # as the user typed it
    output_dir: str  # the folder of the channel
    outcome: str  # one of OUTCOMES
    messages: int
    texts: int
    files: int
    skipped: int
    failed: int
    settings: dict


def new_entry(
    urls: tuple[str, ...], output_dir: str, saved: int, skipped: int, failed: int, outcome: str,
) -> HistoryEntry:
    """An entry for a job that ended just now."""
    return HistoryEntry(
        id=uuid.uuid4().hex[:12],
        started_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        urls=tuple(urls), output_dir=output_dir, saved=saved, skipped=skipped, failed=failed, outcome=outcome,
    )


def new_telegram_entry(
    channel: str, output_dir: str, outcome: str, counts: tuple[int, int, int, int, int], settings: dict,
) -> TelegramHistoryEntry:
    """An entry for a channel whose run ended just now. ``counts``: messages, texts, files, skipped, failed."""
    messages, texts, files, skipped, failed = counts
    return TelegramHistoryEntry(
        id=uuid.uuid4().hex[:12],
        started_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        channel=channel, output_dir=output_dir, outcome=outcome, messages=messages, texts=texts, files=files,
        skipped=skipped, failed=failed, settings=dict(settings),
    )


class HistoryStore:
    def __init__(self, path: Path | None = None):
        self._path = path or data_dir() / "history.json"

    def entries(self) -> list[HistoryEntry | TelegramHistoryEntry]:
        """Every entry, the newest first. A damaged file is set aside and gives an empty history."""
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            if not isinstance(data, list):
                raise ValueError("not a list")
        except FileNotFoundError:
            return []
        except (OSError, ValueError):
            self._set_aside()
            return []
        found = [entry for entry in map(_entry_from, data) if entry is not None]
        return sorted(found, key=lambda entry: entry.started_at, reverse=True)

    def add(self, entry: HistoryEntry | TelegramHistoryEntry, keep: int) -> None:
        """Add an entry and drop the oldest ones beyond ``keep``."""
        kept = [entry, *self.entries()][:keep]
        self._write(kept)

    def delete(self, entry_id: str) -> None:
        self._write([entry for entry in self.entries() if entry.id != entry_id])

    def clear(self) -> None:
        self._write([])

    def _write(self, entries: list[HistoryEntry | TelegramHistoryEntry]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_name(self._path.name + ".tmp")
        saved = json.dumps([_saved(entry) for entry in entries], indent=2, ensure_ascii=False)
        temporary.write_text(saved, encoding="utf-8")
        os.replace(temporary, self._path)

    def _set_aside(self) -> None:
        try:
            os.replace(self._path, self._path.with_name(self._path.name + ".broken"))
        except OSError:
            pass


def _saved(entry: HistoryEntry | TelegramHistoryEntry) -> dict:
    if isinstance(entry, TelegramHistoryEntry):
        return {"kind": "telegram", **asdict(entry)}
    return asdict(entry)


def _telegram_entry_from(data: dict) -> TelegramHistoryEntry | None:
    fields = {name: value for name, value in data.items() if name != "kind"}
    try:
        entry = TelegramHistoryEntry(**fields)
    except TypeError:
        return None
    texts = (entry.id, entry.started_at, entry.channel, entry.output_dir, entry.outcome)
    counts = (entry.messages, entry.texts, entry.files, entry.skipped, entry.failed)
    valid = (
        all(isinstance(text, str) for text in texts)
        and bool(entry.channel.strip())
        and all(isinstance(count, int) and not isinstance(count, bool) for count in counts)
        and isinstance(entry.settings, dict)
    )
    return entry if valid else None


def _entry_from(data) -> HistoryEntry | TelegramHistoryEntry | None:
    """An entry from its saved form, or None when it is not one (a hand-edited file).

    An entry saved by an older version has one ``url`` and a ``kind`` that no longer exists: it is read as a job
    of that one link.
    """
    if not isinstance(data, dict):
        return None
    if data.get("kind") == "telegram":
        return _telegram_entry_from(data)
    data = dict(data)
    if "url" in data:
        data["urls"] = [data.pop("url")]
        data.pop("kind", None)
    urls = data.get("urls")
    if not isinstance(urls, list) or not urls or not all(isinstance(url, str) for url in urls):
        return None
    data["urls"] = tuple(urls)
    try:
        entry = HistoryEntry(**data)
    except (TypeError, ValueError):
        return None
    texts = (entry.id, entry.started_at, entry.output_dir, entry.outcome)
    counts = (entry.saved, entry.skipped, entry.failed)
    valid = all(isinstance(text, str) for text in texts) and all(
        isinstance(count, int) and not isinstance(count, bool) for count in counts
    )
    return entry if valid else None
