# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The five tools of Textrium: their ids, their names and their order.

Each tool is a tab of the main window and works on its own: it has its own history, its own settings and its own
notification. This module only names them, so that the window, the menu and the settings can speak of "a tool"
without any tool importing another. It imports nothing, so every layer may use it.
"""

from __future__ import annotations

PDF, IMAGE, MEDIA, ARTICLES, TELEGRAM = "pdf", "image", "media", "articles", "telegram"

# In the order of the tabs of the window.
TOOLS = (PDF, IMAGE, MEDIA, ARTICLES, TELEGRAM)

# What the user sees: the title of a tab, and the start of the names of its menu entries ("PDF History").
LABELS = {PDF: "PDF", IMAGE: "Image", MEDIA: "Audio/Video", ARTICLES: "Articles", TELEGRAM: "Telegram"}


def label(tool: str) -> str:
    """The name of a tool as the user reads it."""
    return LABELS[tool]
