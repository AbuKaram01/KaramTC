# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The time periods a user can save messages from, and what each of them means as two moments.

No GUI and no Telegram here: the tab shows the choices and keeps the answer, the archiver is given the two moments.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

ALL_TIME = "all"
CUSTOM = "custom"


@dataclass(frozen=True)
class PeriodChoice:
    key: str  # what is kept in the settings file
    label: str  # what the user reads
    back: timedelta | None = None  # for "the last ...": how far back from now it reaches


CHOICES = (
    PeriodChoice(ALL_TIME, "All time"),
    PeriodChoice("day", "Last 24 hours", timedelta(hours=24)),
    PeriodChoice("week", "Last 7 days", timedelta(days=7)),
    PeriodChoice("month", "Last 30 days", timedelta(days=30)),
    PeriodChoice("quarter", "Last 90 days", timedelta(days=90)),
    PeriodChoice("year", "Last year", timedelta(days=365)),
    PeriodChoice(CUSTOM, "Custom range"),
)


def known_key(key: str) -> str:
    """``key`` when it names a choice, otherwise all time (a settings file edited by hand may hold anything)."""
    return key if any(choice.key == key for choice in CHOICES) else ALL_TIME


def parse_day(text: str) -> date | None:
    """A date written as ``2026-12-07``, or None when ``text`` is not one."""
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def period_bounds(
    key: str, first_day: date | None, last_day: date | None, now: datetime,
) -> tuple[datetime | None, datetime | None]:
    """The moments the period starts (included) and ends (not included), with a time zone; None means no limit.

    ``now`` is the moment the run starts, and what the "last ..." choices count back from. A custom range goes from
    the first moment of ``first_day`` to the end of ``last_day``, both days on this computer's clock.
    """
    if key == CUSTOM:
        return _start_of(first_day), _start_of(last_day, plus_days=1)
    for choice in CHOICES:
        if choice.key == key and choice.back is not None:
            return now - choice.back, None
    return None, None


def _start_of(day: date | None, plus_days: int = 0) -> datetime | None:
    """The first moment of ``day`` (or of the day after it, with ``plus_days``) on this computer's clock, in UTC."""
    if day is None:
        return None
    try:
        return datetime.combine(day + timedelta(days=plus_days), time.min).astimezone(timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None  # a date no clock can show: no limit on that side
