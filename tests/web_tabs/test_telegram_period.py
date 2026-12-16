# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The time periods a user can choose for a Telegram archive, and what each of them means as two moments."""

import os
import time
from datetime import date, datetime, timedelta, timezone

import pytest

from web.telegram.period import ALL_TIME, CHOICES, CUSTOM, known_key, parse_day, period_bounds

NOW = datetime(2026, 12, 7, 10, 30, tzinfo=timezone.utc)
needs_tzset = pytest.mark.skipif(not hasattr(time, "tzset"), reason="the time zone can only be changed on Unix")


@pytest.fixture
def clock_zone():
    """Change the time zone of this computer's clock for one test. POSIX names such as ``EET-2`` need no database."""
    original = os.environ.get("TZ")

    def use(name):
        os.environ["TZ"] = name
        time.tzset()

    yield use
    if original is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = original
    time.tzset()


def test_the_choices_start_with_all_time_end_with_a_custom_range_and_have_unique_names():
    keys = [choice.key for choice in CHOICES]
    assert keys[0] == ALL_TIME and keys[-1] == CUSTOM and len(set(keys)) == len(keys)
    assert len({choice.label for choice in CHOICES}) == len(CHOICES)


def test_all_time_has_no_limit():
    assert period_bounds(ALL_TIME, None, None, NOW) == (None, None)


@pytest.mark.parametrize(
    ("key", "back"),
    [
        ("day", timedelta(hours=24)),
        ("week", timedelta(days=7)),
        ("month", timedelta(days=30)),
        ("quarter", timedelta(days=90)),
        ("year", timedelta(days=365)),
    ],
)
def test_the_last_choices_count_back_from_now_and_have_no_end(key, back):
    assert period_bounds(key, None, None, NOW) == (NOW - back, None)


def test_the_days_of_a_custom_range_are_ignored_by_the_other_choices():
    assert period_bounds("week", date(2020, 1, 1), date(2020, 1, 2), NOW) == (NOW - timedelta(days=7), None)
    assert period_bounds(ALL_TIME, date(2020, 1, 1), date(2020, 1, 2), NOW) == (None, None)


def test_an_unknown_choice_means_no_limit_and_a_known_name_is_kept():
    assert period_bounds("fortnight", None, None, NOW) == (None, None)
    assert known_key("week") == "week" and known_key(CUSTOM) == CUSTOM
    assert known_key("fortnight") == ALL_TIME and known_key("") == ALL_TIME


def test_a_date_is_read_as_year_month_day_or_not_at_all():
    assert parse_day("2026-12-07") == date(2026, 12, 7)
    assert parse_day("") is None and parse_day("07/12/2026") is None and parse_day("2026-13-40") is None


@needs_tzset
def test_a_custom_range_is_measured_on_the_clock_of_this_computer(clock_zone):
    clock_zone("EET-2")  # two hours ahead of UTC all year
    since, until = period_bounds(CUSTOM, date(2026, 1, 1), date(2026, 1, 3), NOW)
    assert since == datetime(2025, 12, 31, 22, 0, tzinfo=timezone.utc)  # midnight at the start of the 1st
    assert until == datetime(2026, 1, 3, 22, 0, tzinfo=timezone.utc)  # midnight at the end of the 3rd
    clock_zone("EST5")  # five hours behind UTC
    since, until = period_bounds(CUSTOM, date(2026, 1, 1), date(2026, 1, 3), NOW)
    assert since == datetime(2026, 1, 1, 5, 0, tzinfo=timezone.utc)
    assert until == datetime(2026, 1, 4, 5, 0, tzinfo=timezone.utc)


def test_the_last_day_of_a_custom_range_is_whole_and_one_day_is_a_day():
    since, until = period_bounds(CUSTOM, date(2026, 5, 10), date(2026, 5, 10), NOW)
    assert until - since == timedelta(days=1)
    assert period_bounds(CUSTOM, None, None, NOW) == (None, None)


def test_a_date_no_clock_can_show_means_no_limit_instead_of_an_error():
    assert period_bounds(CUSTOM, date(2026, 1, 1), date.max, NOW)[1] is None
