# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The five histories of the application, and how the three tools that work on a file show theirs.

The PDF, Image and Audio/Video tools keep ``LocalEntry`` lines (a file, what came of it, where the result is); the
Articles and Telegram tools keep their own kinds of entries, whose rows ``ui.web_tabs`` describes.
"""

from __future__ import annotations

import os

from history_store import OUTCOME_ICONS, JsonHistory, LocalEntry, LocalHistory, format_when
from tools import ARTICLES, IMAGE, MEDIA, PDF, TELEGRAM
from ui.history_dialog import HistoryRow
from web.core.history import ArticleHistory, TelegramHistory, migrate_legacy_history

LOCAL_TOOLS = (PDF, IMAGE, MEDIA)

_TITLES = {
    PDF: "PDF History", IMAGE: "Image History", MEDIA: "Audio/Video History",
    ARTICLES: "Articles History", TELEGRAM: "Telegram History",
}
_AGAIN = {PDF: "Open this PDF again", IMAGE: "Open this image again", MEDIA: "Open this recording again"}
_CLEAR_BODY = {
    PDF: "The list of finished extractions is removed. The text files and PDFs that were saved are not touched.",
    IMAGE: "The list of recognised images is removed. The images and the files that were saved are not touched.",
    MEDIA: "The list of finished transcriptions is removed. The recordings and the transcripts are not touched.",
}


def history_title(tool: str) -> str:
    """The title of the history dialog of a tool, and of its menu entry: ``PDF History``."""
    return _TITLES[tool]


def clear_body(tool: str) -> str:
    """What the confirmation of clearing the history of one of the three file tools says."""
    return _CLEAR_BODY[tool]


def build_histories() -> dict[str, JsonHistory]:
    """The history of every tool, by tool id. The one history of earlier versions is split between Articles and
    Telegram first, if it is still there."""
    migrate_legacy_history()
    return {
        PDF: LocalHistory(PDF), IMAGE: LocalHistory(IMAGE), MEDIA: LocalHistory(MEDIA),
        ARTICLES: ArticleHistory(), TELEGRAM: TelegramHistory(),
    }


def describe_local_entry(tool: str, entry: LocalEntry) -> HistoryRow:
    """The row of a job of the PDF, Image or Audio/Video tool: the file, when it ran and what came of it."""
    subtitle = f"{format_when(entry.started_at)} \u00b7 {entry.summary}" if entry.summary else format_when(
        entry.started_at)
    tooltip = "\n".join([entry.source, *entry.outputs]) if entry.outputs else entry.source
    return HistoryRow(
        os.path.basename(entry.source) or entry.source, subtitle,
        OUTCOME_ICONS.get(entry.outcome, OUTCOME_ICONS["done"]), tooltip, subtitle_lines=2,
        again_tooltip=_AGAIN[tool], open_file=entry.outputs[0] if entry.outputs else None,
    )
