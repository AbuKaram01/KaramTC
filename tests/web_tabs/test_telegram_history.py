# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""What the history keeps of the run of a channel, and how an entry becomes a channel again."""

from pathlib import Path

import pytest

from web.telegram import ArchiveResult, ArchiveSettings, ArchiveStats, Outcome, SaveMode
from web.telegram.batch import BatchJob, JobResult
from web.telegram.channels import chosen_settings, new_profile, profile_from_settings
from web.telegram.history import history_entry, profile_from_entry


FOLDER = Path("/data/news_channel")  # written the way the computer writes it: with / here, with \\ on Windows


def finished(profile, *, outcome=Outcome.DONE, stats=None, started=True, settings="made"):
    if settings == "made":
        settings = ArchiveSettings(
            profile.channel, profile.mode,
            FOLDER / "messages.txt" if profile.mode.saves_text else None,
            FOLDER / "files" if profile.mode.saves_files else None,
        )
    stats = stats or ArchiveStats(messages=10, texts=4, files=3, skipped=1, failed=2)
    job = BatchJob(profile.id, profile.channel, lambda: settings)
    return JobResult(job, ArchiveResult(outcome, stats), started, settings)


def a_profile(**changes):
    base = {
        "mode": SaveMode.BOTH, "period": "custom", "period_from": "2026-01-03", "period_to": "2026-01-09",
        "file_types": frozenset({"pdf", "djvu"}), "name_words": ("report",), "text_words": ("sale", "خصم"),
        "resume": False, "enabled": False,
    }
    return new_profile("@news_channel", **{**base, **changes})


def test_a_run_is_kept_with_its_counts_its_folder_and_how_the_channel_was_set_up():
    profile = a_profile()
    entry = history_entry(profile, finished(profile))
    assert (entry.channel, entry.output_dir, entry.outcome) == ("@news_channel", str(FOLDER), "done")
    assert (entry.messages, entry.texts, entry.files, entry.skipped, entry.failed) == (10, 4, 3, 1, 2)
    assert entry.settings == chosen_settings(profile)
    assert not {"id", "channel", "enabled"} & set(entry.settings)  # who it is, and whether Start takes it, are not


@pytest.mark.parametrize(
    ("outcome", "saved"), [(Outcome.DONE, "done"), (Outcome.STOPPED, "stopped"), (Outcome.FAILED, "error")],
)
def test_how_a_channel_ended_is_kept_the_way_the_history_of_articles_keeps_it(outcome, saved):
    profile = a_profile()
    assert history_entry(profile, finished(profile, outcome=outcome)).outcome == saved


@pytest.mark.parametrize("mode", list(SaveMode))
def test_the_folder_is_the_channels_whatever_it_saved(mode):
    profile = a_profile(mode=mode)
    assert history_entry(profile, finished(profile)).output_dir == str(FOLDER)


def test_a_run_that_counted_nothing_is_not_kept_but_one_that_only_failed_is():
    profile = a_profile()
    assert history_entry(profile, finished(profile, stats=ArchiveStats())) is None
    assert history_entry(profile, finished(profile, stats=ArchiveStats(failed=1))).failed == 1
    assert history_entry(profile, finished(profile, stats=ArchiveStats(messages=1))).messages == 1


def test_a_channel_that_never_started_or_could_not_be_run_is_not_kept():
    profile = a_profile()
    assert history_entry(profile, finished(profile, started=False)) is None
    assert history_entry(profile, finished(profile, settings=None, stats=ArchiveStats(failed=1))) is None


def test_an_entry_gives_the_channel_back_as_it_was_set_up_to_be_added_again():
    profile = a_profile()
    again = profile_from_entry(history_entry(profile, finished(profile)))
    assert again == profile.with_(id="", enabled=True)
    assert again.id == "" and again.enabled  # it is not in the list yet, and Start will take it


def test_settings_that_make_no_sense_fall_back_to_the_defaults():
    odd = {"mode": "sideways", "period": 5, "file_types": "pdf", "resume": None}
    profile = profile_from_settings("@news_channel", odd)
    assert (profile.mode, profile.period, profile.file_types, profile.resume) == (
        SaveMode.BOTH, "all", frozenset(), True,
    )
    assert profile.channel == "@news_channel" and profile.id == ""
