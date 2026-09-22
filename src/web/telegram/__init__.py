# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Archiving Telegram channels: no GUI and no printing, so a window or a test can drive it the same way.

The program's own windows live in ``web.gui``. Here are the channel archiver, the sign-in steps, and where the
credentials, the session and the progress of each channel are kept.
"""

from .models import ArchiveEvent, ArchiveResult, ArchiveSettings, ArchiveStats, EventKind, Outcome, SaveMode

__all__ = [
    "ArchiveEvent",
    "ArchiveResult",
    "ArchiveSettings",
    "ArchiveStats",
    "Archiver",
    "EventKind",
    "Outcome",
    "SaveMode",
]


def __getattr__(name: str):
    # The archiver needs telethon. It is loaded on first use, so that the parts of this package that do not (the
    # credentials, the settings of a channel, the history) work on a computer where telethon is not installed yet.
    if name == "Archiver":
        from .archiver import Archiver

        return Archiver
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
