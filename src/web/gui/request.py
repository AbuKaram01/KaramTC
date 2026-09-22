# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""What the user asked for, independent of any widget."""

from dataclasses import dataclass
from pathlib import Path

from ..core import ScraperConfig
from ..core.links import normalize_url, parse_links

__all__ = ["ScrapeRequest", "normalize_url", "parse_links"]


@dataclass(frozen=True)
class ScrapeRequest:
    urls: tuple[str, ...]  # the link of every article to save, in the order they were added
    output_dir: Path
    config: ScraperConfig
