# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Archiving several channels one after the other, each with its own settings."""

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

import web.telegram.batch as batch
from web.telegram.batch import NOT_STARTED, BatchEventKind, BatchJob, run_batch
from web.telegram.channels import ProfileError, new_profile, settings_for
from web.telegram.models import Outcome, SaveMode
from web.telegram.state import StateStore
from telegram_support import FakeMessage, ManyChannelsClient, document_media

NOW = datetime(2026, 1, 20, 12, tzinfo=timezone.utc)


def at(day):
    return datetime(2026, 1, day, 12, tzinfo=timezone.utc)


def posts(prefix, count, *, files=True):
    return [
        FakeMessage(
            id=n, text=f"{prefix} post {n}", date=at(n),
            media=document_media(f"{prefix}{n}.pdf" if n % 2 else f"{prefix}{n}.mp3", size=n) if files else None,
        )
        for n in range(1, count + 1)
    ]


def job(tmp_path, profile, log=None):
    def prepare():
        if log is not None:
            log.append(("prepare", profile.channel))
        return settings_for(profile, tmp_path / "out", NOW)

    return BatchJob(profile.id, profile.channel, prepare)


def run(tmp_path, client, jobs, *, stop=None, events=None):
    sink = events if events is not None else []
    results = asyncio.run(
        run_batch(client, jobs, StateStore(tmp_path / "state"), sink.append, stop or asyncio.Event(), message_delay=0)
    )
    return results, sink


def names_in(tmp_path, channel, folder="files"):
    directory = tmp_path / "out" / channel / folder
    return sorted(path.name for path in directory.iterdir()) if directory.is_dir() else []


def test_each_channel_is_archived_in_its_own_folder_with_its_own_settings(tmp_path):
    client = ManyChannelsClient({"first_channel": posts("a", 4), "second_channel": posts("b", 4)})
    jobs = [
        job(tmp_path, new_profile("first_channel", mode=SaveMode.TEXT, text_words=("post 2", "post 4"))),
        job(tmp_path, new_profile("second_channel", mode=SaveMode.FILES, file_types=frozenset({"pdf"}))),
    ]
    results, _events = run(tmp_path, client, jobs)
    assert [r.result.outcome for r in results] == [Outcome.DONE, Outcome.DONE]
    first = (tmp_path / "out" / "first_channel" / "messages.txt").read_text(encoding="utf-8")
    assert "a post 2" in first and "a post 4" in first and "a post 1" not in first
    assert not (tmp_path / "out" / "first_channel" / "files").exists()  # text only
    assert names_in(tmp_path, "second_channel") == ["b1.pdf", "b3.pdf"]  # only the pdf files
    assert not (tmp_path / "out" / "second_channel" / "messages.txt").exists()  # files only


def test_the_channels_are_taken_in_the_order_given_one_after_the_other(tmp_path):
    client = ManyChannelsClient({"first_channel": posts("a", 2), "second_channel": posts("b", 2)})
    log = []
    jobs = [job(tmp_path, new_profile(name), log) for name in ("second_channel", "first_channel")]
    results, _events = run(tmp_path, client, jobs)
    assert client.opened == ["second_channel", "first_channel"]
    assert [r.job.label for r in results] == ["second_channel", "first_channel"]


def test_the_events_of_a_run_say_which_channel_and_how_many_there_are(tmp_path):
    client = ManyChannelsClient({"first_channel": posts("a", 2), "second_channel": posts("b", 2)})
    jobs = [job(tmp_path, new_profile(name)) for name in ("first_channel", "second_channel")]
    _results, events = run(tmp_path, client, jobs)
    assert {event.total for event in events} == {2}
    for index in (0, 1):
        mine = [event for event in events if event.index == index]
        assert mine[0].kind is BatchEventKind.STARTED and mine[-1].kind is BatchEventKind.FINISHED
        assert all(event.kind is BatchEventKind.EVENT for event in mine[1:-1]) and len(mine) > 2
        assert mine[0].settings is not None and mine[-1].result.outcome is Outcome.DONE
    order = [(event.index, event.kind) for event in events]
    assert order.index((1, BatchEventKind.STARTED)) > order.index((0, BatchEventKind.FINISHED))  # not at once


def test_the_settings_of_a_channel_are_made_when_its_turn_comes(tmp_path):
    client = ManyChannelsClient({"first_channel": posts("a", 2), "second_channel": posts("b", 2)})
    log = []

    class Sink:
        def append(self, event):  # events and the making of settings, in one list, in the order they happen
            log.append((event.kind.value, event.job.label))

    jobs = [job(tmp_path, new_profile(name), log) for name in ("first_channel", "second_channel")]
    run(tmp_path, client, jobs, events=Sink())
    assert log.index(("finished", "first_channel")) < log.index(("prepare", "second_channel"))
    assert log.index(("prepare", "first_channel")) < log.index(("started", "first_channel"))


def test_a_period_is_counted_from_the_start_of_each_channel_and_not_from_the_start_of_the_run(tmp_path):
    client = ManyChannelsClient({"first_channel": posts("a", 1), "second_channel": posts("b", 1)})
    clock = iter([NOW, NOW + timedelta(hours=6)])
    profiles = [new_profile(name, period="day") for name in ("first_channel", "second_channel")]
    jobs = [
        BatchJob(profile.id, profile.channel, lambda p=profile: settings_for(p, tmp_path / "o", next(clock)))
        for profile in profiles
    ]
    results, _events = run(tmp_path, client, jobs)
    assert results[0].settings.since == NOW - timedelta(hours=24)
    assert results[1].settings.since == NOW + timedelta(hours=6) - timedelta(hours=24)


def test_a_channel_that_cannot_be_found_is_reported_and_the_next_one_is_still_archived(tmp_path):
    client = ManyChannelsClient({"second_channel": posts("b", 2)})
    jobs = [job(tmp_path, new_profile(name)) for name in ("missing_channel", "second_channel")]
    results, events = run(tmp_path, client, jobs)
    assert [r.result.outcome for r in results] == [Outcome.FAILED, Outcome.DONE]
    assert results[0].result.error and results[0].started
    assert names_in(tmp_path, "second_channel") == ["b1.pdf", "b2.mp3"]
    assert [e.kind for e in events if e.index == 0][-1] is BatchEventKind.FINISHED


def test_an_entry_that_cannot_run_is_reported_with_its_reason_and_the_next_one_goes_on(tmp_path):
    client = ManyChannelsClient({"second_channel": posts("b", 2)})
    broken = BatchJob("x", "bad channel!", lambda: (_ for _ in ()).throw(ProfileError("Not a channel.")))
    results, events = run(tmp_path, client, [broken, job(tmp_path, new_profile("second_channel"))])
    assert results[0].result.outcome is Outcome.FAILED and results[0].result.error == "Not a channel."
    assert results[0].settings is None and results[1].result.outcome is Outcome.DONE
    assert [e.kind for e in events if e.index == 0] == [BatchEventKind.STARTED, BatchEventKind.FINISHED]


def test_something_unexpected_in_one_channel_does_not_end_the_others(tmp_path, monkeypatch):
    real = batch.Archiver

    class Breaking(real):
        async def run(self):
            if self._settings.channel == "first_channel":
                raise RuntimeError("something nobody expected")
            return await super().run()

    monkeypatch.setattr(batch, "Archiver", Breaking)
    client = ManyChannelsClient({"first_channel": posts("a", 2), "second_channel": posts("b", 2)})
    jobs = [job(tmp_path, new_profile(n)) for n in ("first_channel", "second_channel")]
    results, _events = run(tmp_path, client, jobs)
    assert [r.result.outcome for r in results] == [Outcome.FAILED, Outcome.DONE]
    assert results[0].result.error


def test_stopping_ends_the_channel_under_way_and_leaves_the_others_unstarted(tmp_path):
    stop = asyncio.Event()
    client = ManyChannelsClient({n: posts(n[0], 6) for n in ("first_channel", "second_channel", "third_channel")})
    client.on_download = lambda owner: stop.set() if owner == 3 and client.entity.username == "first_channel" else None
    jobs = [job(tmp_path, new_profile(n)) for n in ("first_channel", "second_channel", "third_channel")]
    results, events = run(tmp_path, client, jobs, stop=stop)
    assert [r.result.outcome for r in results] == [Outcome.STOPPED] * 3
    assert [r.started for r in results] == [True, False, False]
    assert results[1].result.error == NOT_STARTED and results[2].result.stats.messages == 0
    assert client.opened == ["first_channel"]
    assert [e.index for e in events if e.kind is BatchEventKind.FINISHED] == [0, 1, 2]  # every channel is accounted for


def test_a_run_stopped_before_it_begins_starts_nothing(tmp_path):
    stop = asyncio.Event()
    stop.set()
    client = ManyChannelsClient({"first_channel": posts("a", 2)})
    results, _events = run(tmp_path, client, [job(tmp_path, new_profile("first_channel"))], stop=stop)
    assert [r.started for r in results] == [False] and client.opened == []


def test_a_channel_goes_on_from_where_it_stopped_in_a_later_run_and_the_others_are_not_touched(tmp_path):
    first_run = {"first_channel": posts("a", 3), "second_channel": posts("b", 3)}
    run(tmp_path, ManyChannelsClient(first_run), [job(tmp_path, new_profile(n)) for n in first_run])
    more = {"first_channel": posts("a", 5), "second_channel": posts("b", 3)}
    client = ManyChannelsClient(more)
    results, _events = run(tmp_path, client, [job(tmp_path, new_profile(n)) for n in more])
    assert [r.result.stats.files for r in results] == [2, 0]  # only the two new files of the first channel
    assert names_in(tmp_path, "first_channel") == ["a1.pdf", "a2.mp3", "a3.pdf", "a4.mp3", "a5.pdf"]


def test_no_channels_is_an_empty_run(tmp_path):
    results, events = run(tmp_path, ManyChannelsClient({}), [])
    assert results == [] and events == []


@pytest.mark.parametrize("count", [1, 3])
def test_the_results_come_back_in_the_order_of_the_jobs(tmp_path, count):
    names = [f"channel_{n}" for n in range(count)]
    client = ManyChannelsClient({name: posts("x", 1) for name in names})
    results, _events = run(tmp_path, client, [job(tmp_path, new_profile(name)) for name in names])
    assert [r.job.label for r in results] == names
