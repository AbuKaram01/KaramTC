# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The history of the Articles tool and the history of the Telegram tool: what was asked, where it went and how it
ended.

The two tools have a history each (``history/articles.json`` and ``history/telegram.json`` in the data folder); the
store itself is ``history_store.JsonHistory``. An entry of the Articles tool is a job of article links; an entry of
the Telegram tool is the run of one channel.

Earlier versions kept both in one ``history.json``: ``migrate_legacy_history()`` splits it into the two files the
first time the new version starts, and keeps the old file as ``history.json.migrated``.
"""

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

from history_store import (  # noqa: F401  (OUTCOMES is part of what this module offers)
    DEFAULT_HISTORY_LIMIT, MAX_HISTORY_LIMIT, MIN_HISTORY_LIMIT, OUTCOMES, JsonHistory, new_id, now_utc,
)

from .paths import data_dir

ARTICLES_FILE_NAME = "articles.json"
TELEGRAM_FILE_NAME = "telegram.json"
LEGACY_FILE_NAME = "history.json"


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
        id=new_id(),
        started_at=now_utc(),
        urls=tuple(urls), output_dir=output_dir, saved=saved, skipped=skipped, failed=failed, outcome=outcome,
    )


def new_telegram_entry(
    channel: str, output_dir: str, outcome: str, counts: tuple[int, int, int, int, int], settings: dict,
) -> TelegramHistoryEntry:
    """An entry for a channel whose run ended just now. ``counts``: messages, texts, files, skipped, failed."""
    messages, texts, files, skipped, failed = counts
    return TelegramHistoryEntry(
        id=new_id(),
        started_at=now_utc(),
        channel=channel, output_dir=output_dir, outcome=outcome, messages=messages, texts=texts, files=files,
        skipped=skipped, failed=failed, settings=dict(settings),
    )


def history_folder() -> Path:
    """The folder that holds the history of every tool (the Articles and Telegram ones are in it too)."""
    return data_dir() / "history"


class ArticleHistory(JsonHistory[HistoryEntry]):
    """The history of the Articles tool: the jobs of article links that ended."""

    def __init__(self, path: Path | None = None):
        super().__init__(path or history_folder() / ARTICLES_FILE_NAME, _article_from, asdict)


class TelegramHistory(JsonHistory[TelegramHistoryEntry]):
    """The history of the Telegram tool: the runs of channels that ended."""

    def __init__(self, path: Path | None = None):
        super().__init__(path or history_folder() / TELEGRAM_FILE_NAME, _telegram_from, _telegram_saved)


def _telegram_saved(entry: TelegramHistoryEntry) -> dict:
    return asdict(entry)


def _telegram_from(data) -> TelegramHistoryEntry | None:
    """An entry of the Telegram tool from its saved form, or None when it is not one (a hand-edited file).

    A ``kind`` of ``"telegram"`` was written by the versions that kept both tools in one file; it is accepted and
    dropped. Any other ``kind`` is not a channel.
    """
    if not isinstance(data, dict) or data.get("kind", "telegram") != "telegram":
        return None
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


def _article_from(data) -> HistoryEntry | None:
    """An entry of the Articles tool from its saved form, or None when it is not one (a hand-edited file, or a
    channel from the file of the versions that kept both tools together).

    An entry saved by an older version has one ``url`` and a ``kind`` that no longer exists: it is read as a job
    of that one link.
    """
    if not isinstance(data, dict) or data.get("kind") == "telegram":
        return None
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


# --- From the one history of earlier versions to one for each tool ---


def migrate_legacy_history(folder: Path | None = None) -> bool:
    """Split the ``history.json`` of earlier versions (Articles and Telegram together) into the two histories.

    Nothing is lost and nothing is added twice: an entry that is already in the new file (same id) is left as it
    is. The old file is kept, renamed to ``history.json.migrated``; one that cannot be read is set aside as
    ``history.json.broken``, as a damaged history always is.

    Args:
        folder: The data folder that holds ``history.json`` (the history folder is inside it). Tests pass their own.

    Returns:
        Whether there was an old file to migrate.
    """
    folder = Path(folder) if folder is not None else data_dir()
    legacy = folder / LEGACY_FILE_NAME
    if not legacy.is_file():
        return False
    try:
        raw = json.loads(legacy.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            raise ValueError("not a list")
    except (OSError, ValueError):
        try:
            os.replace(legacy, legacy.with_name(LEGACY_FILE_NAME + ".broken"))
        except OSError:
            pass
        return True
    target = folder / "history"
    for history, parse in (
        (ArticleHistory(target / ARTICLES_FILE_NAME), _article_from),
        (TelegramHistory(target / TELEGRAM_FILE_NAME), _telegram_from),
    ):
        moved = [entry for entry in map(parse, raw) if entry is not None]
        known = {entry.id for entry in history.entries()}
        for entry in sorted((e for e in moved if e.id not in known), key=lambda e: e.started_at):
            history.add(entry, MAX_HISTORY_LIMIT)  # the limit of the user applies when the next job is recorded
    try:
        os.replace(legacy, legacy.with_name(LEGACY_FILE_NAME + ".migrated"))
    except OSError:
        pass
    return True
