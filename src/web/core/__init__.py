# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The scraping engine: no GUI and no printing, so a window or a test can drive it.

The scraper itself needs trafilatura and httpx. It is loaded on first use, so that the parts of this package that
need neither (the history, the paths, the browser download) work on a computer where they are not installed yet.
"""

from .config import ScraperConfig
from .models import Article, ScrapeEvent, ScrapeStatus

__all__ = [
    "Article",
    "ScrapeEvent",
    "ScrapeStatus",
    "Scraper",
    "ScraperConfig",
    "build_scraper",
]


def __getattr__(name: str):
    if name in ("Scraper", "build_scraper"):
        from . import scraper

        return getattr(scraper, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
