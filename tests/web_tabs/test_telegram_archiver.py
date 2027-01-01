# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The channel archiver, run against a fake Telegram: what it writes, what it skips, and how it goes on after a stop."""

import asyncio
import json
import os
from datetime import datetime, timedelta, timezone

import pytest
from telethon import errors

from web.telegram import Archiver, ArchiveSettings, ArchiveStats, EventKind, Outcome, SaveMode
from web.telegram.formatting import SEPARATOR_LINE
from web.telegram.state import StateStore
from telegram_support import FakeClient, FakeMessage, channel, document_media, photo_media, reactions


def settings(tmp_path, mode=SaveMode.BOTH, **overrides):
    values = {
        "channel": "@news_channel", "mode": mode,
        "text_path": tmp_path / "out" / "messages.txt", "files_dir": tmp_path / "out" / "files",
    }
    return ArchiveSettings(**{**values, **overrides})


def archive(tmp_path, client, *, stop=None, store=None, **overrides):
    """Run the archiver to its end; return (result, events)."""
    store = store or StateStore(tmp_path / "state")
    events = []

    async def go():
        archiver = Archiver(client, settings(tmp_path, **overrides), store, events.append, stop, message_delay=0)
        return await archiver.run()

    return asyncio.run(go()), events


def text_of(tmp_path):
    return (tmp_path / "out" / "messages.txt").read_text(encoding="utf-8")


def files_in(tmp_path):
    folder = tmp_path / "out" / "files"
    return sorted(path.name for path in folder.iterdir()) if folder.exists() else []


def numbered(count, **kwargs):
    return [FakeMessage(id=n, text=f"message {n}", **kwargs) for n in range(1, count + 1)]


# --- The text ---

def test_the_messages_are_written_in_order_with_their_details(tmp_path):
    client = FakeClient([
        FakeMessage(id=2, text="second", views=1500),
        FakeMessage(id=1, text="first", reactions=reactions(**{"👍": 3, "🔥": 1})),
    ])
    result, _events = archive(tmp_path, client, mode=SaveMode.TEXT)
    text = text_of(tmp_path)
    assert result.outcome is Outcome.DONE and result.stats.texts == 2
    assert text.index("first") < text.index("second")
    assert "👁️ Views: 1,500" in text and "👍×3, 🔥×1" in text
    assert "https://t.me/news_channel/1" in text and "📅 Date: 2026-01-02 03:04:05" in text
    assert text.count(SEPARATOR_LINE) == 2


def test_messages_without_text_are_counted_but_not_written(tmp_path):
    client = FakeClient([FakeMessage(id=1, text="hello"), FakeMessage(id=2), FakeMessage(id=3, media=photo_media())])
    result, _events = archive(tmp_path, client, mode=SaveMode.TEXT)
    assert (result.stats.messages, result.stats.texts) == (3, 1)
    assert text_of(tmp_path).count(SEPARATOR_LINE) == 1


def test_text_only_does_not_download_and_does_not_make_the_folder_of_files(tmp_path):
    client = FakeClient([FakeMessage(id=1, text="a", media=photo_media())])
    archive(tmp_path, client, mode=SaveMode.TEXT)
    assert client.downloaded == [] and not (tmp_path / "out" / "files").exists()


# --- The files ---

def test_photos_and_documents_are_downloaded_with_their_names_and_nothing_is_left_half_downloaded(tmp_path):
    client = FakeClient([
        FakeMessage(id=1, media=photo_media()),
        FakeMessage(id=2, media=document_media("report.pdf", size=120)),
    ])
    result, events = archive(tmp_path, client, mode=SaveMode.FILES)
    assert files_in(tmp_path) == ["photo_1.jpg", "report.pdf"]
    assert (tmp_path / "out" / "files" / "report.pdf").stat().st_size == 120
    assert result.stats.files == 2 and not (tmp_path / "out" / "messages.txt").exists()
    saved = [event for event in events if event.kind is EventKind.SAVED]
    assert [event.title for event in saved] == ["photo_1.jpg", "report.pdf"] or {e.title for e in saved} == {
        "photo_1.jpg", "report.pdf",
    }
    assert any(event.detail == "120 B" for event in saved)


def test_a_document_without_a_name_gets_one_from_its_message_number_and_type(tmp_path):
    client = FakeClient([FakeMessage(id=7, media=document_media(None, mime="video/mp4"))])
    archive(tmp_path, client, mode=SaveMode.FILES)
    assert files_in(tmp_path) == ["unnamed_file_7.mp4"]


def test_a_name_that_tries_to_leave_the_folder_stays_inside_it(tmp_path):
    client = FakeClient([FakeMessage(id=1, media=document_media("../../evil.txt"))])
    result, _events = archive(tmp_path, client, mode=SaveMode.FILES)
    assert result.stats.files == 1 and len(files_in(tmp_path)) == 1 and "evil.txt" in files_in(tmp_path)[0]
    assert not (tmp_path / "evil.txt").exists() and not (tmp_path.parent / "evil.txt").exists()


def test_only_the_chosen_file_types_are_taken(tmp_path):
    client = FakeClient([
        FakeMessage(id=1, media=document_media("a.pdf")),
        FakeMessage(id=2, media=document_media("b.mp4", mime="video/mp4")),
        FakeMessage(id=3, media=photo_media()),
    ])
    archive(tmp_path, client, mode=SaveMode.FILES, extensions=frozenset({"pdf", "jpg"}))
    assert files_in(tmp_path) == ["a.pdf", "photo_3.jpg"]


def test_the_name_filter_applies_to_documents_and_never_to_photos(tmp_path):
    client = FakeClient([
        FakeMessage(id=1, media=document_media("invoice-march.pdf")),
        FakeMessage(id=2, media=document_media("holiday.pdf")),
        FakeMessage(id=3, media=photo_media()),
    ])
    archive(tmp_path, client, mode=SaveMode.FILES, name_words=("invoice",))
    assert files_in(tmp_path) == ["invoice-march.pdf", "photo_3.jpg"]


def test_two_different_files_with_one_name_are_both_kept(tmp_path):
    client = FakeClient([
        FakeMessage(id=1, media=document_media("report.pdf", size=10)),
        FakeMessage(id=2, media=document_media("report.pdf", size=20)),
    ])
    result, _events = archive(tmp_path, client, mode=SaveMode.FILES)
    assert files_in(tmp_path) == ["report.pdf", "report_2.pdf"] and result.stats.files == 2


def test_a_file_already_in_the_folder_is_not_downloaded_again_even_without_remembered_progress(tmp_path):
    folder = tmp_path / "out" / "files"
    folder.mkdir(parents=True)
    (folder / "report.pdf").write_bytes(b"x" * 10)  # from an earlier tool: same name, same size
    client = FakeClient([FakeMessage(id=1, media=document_media("report.pdf", size=10))])
    result, _events = archive(tmp_path, client, mode=SaveMode.FILES)
    assert client.downloaded == [] and (result.stats.skipped, result.stats.files) == (1, 0)
    assert files_in(tmp_path) == ["report.pdf"]


def test_at_most_five_downloads_run_at_once(tmp_path):
    messages = [FakeMessage(id=n, media=document_media(f"f{n}.bin", mime="application/x-bin")) for n in range(1, 21)]
    client = FakeClient(messages)
    client.download_delay = 0.01
    result, _events = archive(tmp_path, client, mode=SaveMode.FILES)
    assert result.stats.files == 20 and 2 <= client.most_running <= 5


# --- Going on from where it stopped ---

def test_a_second_run_does_only_what_is_new(tmp_path):
    client = FakeClient([FakeMessage(id=1, text="one", media=photo_media()), FakeMessage(id=2, text="two")])
    archive(tmp_path, client)
    client.messages.append(FakeMessage(id=3, text="three", media=document_media("c.pdf")))
    result, _events = archive(tmp_path, client)
    text = text_of(tmp_path)
    assert [text.count(word) for word in ("one", "two", "three")] == [1, 1, 1]
    assert files_in(tmp_path) == ["c.pdf", "photo_1.jpg"] and result.stats.messages == 1 and result.stats.files == 1


def test_starting_over_rewrites_the_text_and_does_not_download_the_files_again(tmp_path):
    client = FakeClient([FakeMessage(id=1, text="one", media=photo_media())])
    archive(tmp_path, client)
    client.downloaded.clear()
    result, _events = archive(tmp_path, client, resume=False)
    assert text_of(tmp_path).count("one") == 1 and client.downloaded == [] and result.stats.skipped == 1


@pytest.mark.parametrize("stop_at", [1, 2, 9, 12, 23, 30])
def test_a_stopped_run_is_continued_without_repeating_or_losing_anything(tmp_path, stop_at):
    messages = [FakeMessage(id=n, text=f"message {n}", media=document_media(f"f{n}.pdf", size=n)) for n in range(1, 31)]
    client = FakeClient(messages)
    stop = asyncio.Event()
    client.on_download = lambda message_id: stop.set() if message_id == stop_at else None
    client.download_delay = 0.001
    first, _events = archive(tmp_path, client, stop=stop)
    assert first.outcome is Outcome.STOPPED

    second, _events = archive(tmp_path, client)
    assert second.outcome is Outcome.DONE
    text = text_of(tmp_path)
    assert all(text.count(f"message {n}\n") == 1 for n in range(1, 31))  # every text once
    assert files_in(tmp_path) == sorted(f"f{n}.pdf" for n in range(1, 31))  # every file, none half-done
    assert not [name for name in files_in(tmp_path) if name.endswith(".part")]


def test_the_progress_never_gets_past_a_download_that_did_not_finish(tmp_path):
    messages = [FakeMessage(id=n, media=document_media(f"f{n}.pdf")) for n in range(1, 6)]
    client = FakeClient(messages)
    client.download_errors[2] = [OSError("disk full")]
    store = StateStore(tmp_path / "state")
    result, events = archive(tmp_path, client, mode=SaveMode.FILES, store=store)
    assert result.stats.failed == 1 and result.stats.files == 4
    failed = [event for event in events if event.kind is EventKind.FAILED]
    assert failed[0].title == "f2.pdf" and "disk full" in failed[0].detail
    assert store.load(str(channel().id)).files.done == 1  # the next run starts after message 1

    retry, _events = archive(tmp_path, client, mode=SaveMode.FILES, store=store)
    assert files_in(tmp_path) == [f"f{n}.pdf" for n in range(1, 6)]
    assert (retry.stats.files, retry.stats.skipped) == (1, 3)


def test_adding_the_files_to_a_text_only_archive_downloads_the_old_files_and_does_not_repeat_the_text(tmp_path):
    client = FakeClient([FakeMessage(id=1, text="one", media=photo_media()), FakeMessage(id=2, text="two")])
    archive(tmp_path, client, mode=SaveMode.TEXT)
    result, _events = archive(tmp_path, client, mode=SaveMode.BOTH)
    assert text_of(tmp_path).count("one") == 1 and files_in(tmp_path) == ["photo_1.jpg"]
    assert result.stats.texts == 0 and result.stats.files == 1


def test_a_new_text_file_gets_the_whole_channel_and_the_old_one_is_left_alone(tmp_path):
    client = FakeClient(numbered(3))
    archive(tmp_path, client, mode=SaveMode.TEXT)
    other = tmp_path / "other.txt"
    result, _events = archive(tmp_path, client, mode=SaveMode.TEXT, text_path=other)
    assert result.stats.texts == 3 and other.read_text(encoding="utf-8").count(SEPARATOR_LINE) == 3
    assert text_of(tmp_path).count(SEPARATOR_LINE) == 3


def test_a_text_file_the_user_deleted_is_written_again(tmp_path):
    client = FakeClient(numbered(2))
    archive(tmp_path, client, mode=SaveMode.TEXT)
    (tmp_path / "out" / "messages.txt").unlink()
    archive(tmp_path, client, mode=SaveMode.TEXT)
    assert text_of(tmp_path).count(SEPARATOR_LINE) == 2


def test_each_channel_remembers_its_own_progress(tmp_path):
    store = StateStore(tmp_path / "state")
    archive(tmp_path, FakeClient(numbered(3), channel("first_channel", 111)), mode=SaveMode.TEXT, store=store,
            channel="first_channel")
    other = FakeClient(numbered(5), channel("second_channel", 222))
    result, _events = archive(tmp_path, other, mode=SaveMode.TEXT, store=store, channel="second_channel",
                              text_path=tmp_path / "second.txt")
    assert result.stats.messages == 5


# --- Telegram asking to wait ---

def test_a_request_to_wait_while_reading_is_waited_out_and_nothing_is_written_twice(tmp_path):
    client = FakeClient(numbered(6))
    client.flood_waits[4] = 0
    result, events = archive(tmp_path, client, mode=SaveMode.TEXT)
    assert result.outcome is Outcome.DONE and text_of(tmp_path).count(SEPARATOR_LINE) == 6
    assert any(event.kind is EventKind.NOTICE and "wait" in event.title for event in events)


def test_a_request_to_wait_while_downloading_is_waited_out_and_the_download_retried(tmp_path):
    client = FakeClient([FakeMessage(id=1, media=document_media("a.pdf"))])
    client.download_errors[1] = [errors.FloodWaitError(request=None, capture=0)]
    result, events = archive(tmp_path, client, mode=SaveMode.FILES)
    assert files_in(tmp_path) == ["a.pdf"] and result.stats.failed == 0
    assert any(event.kind is EventKind.NOTICE for event in events)


def test_a_download_that_keeps_being_told_to_wait_is_reported_as_failed(tmp_path):
    client = FakeClient([FakeMessage(id=1, media=document_media("a.pdf"))])
    client.download_errors[1] = [errors.FloodWaitError(request=None, capture=0) for _ in range(10)]
    result, _events = archive(tmp_path, client, mode=SaveMode.FILES)
    assert result.stats.failed == 1 and files_in(tmp_path) == []


def test_an_expired_file_reference_is_renewed_and_the_download_retried(tmp_path):
    client = FakeClient([FakeMessage(id=1, media=document_media("a.pdf"))])
    client.download_errors[1] = [errors.FileReferenceExpiredError(request=None)]
    result, _events = archive(tmp_path, client, mode=SaveMode.FILES)
    assert files_in(tmp_path) == ["a.pdf"] and result.stats.failed == 0


# --- Stopping and failing ---

def test_stopping_before_it_starts_does_nothing_and_says_so(tmp_path):
    stop = asyncio.Event()
    stop.set()
    result, _events = archive(tmp_path, FakeClient(numbered(5)), stop=stop)
    assert result.outcome is Outcome.STOPPED and result.stats.messages == 0


@pytest.mark.parametrize(
    ("typed", "expected"),
    [("@no_such_channel", "no channel called"), ("not a channel!", "does not look like"), ("", "Type the channel")],
)
def test_a_channel_that_cannot_be_found_is_explained(tmp_path, typed, expected):
    result, _events = archive(tmp_path, FakeClient(numbered(1)), channel=typed)
    assert result.outcome is Outcome.FAILED and expected in result.error


def test_a_private_channel_is_explained(tmp_path):
    client = FakeClient(numbered(1))

    async def refuse(reference):
        raise errors.ChannelPrivateError(request=None)

    client.get_entity = refuse
    result, _events = archive(tmp_path, client)
    assert result.outcome is Outcome.FAILED and "private" in result.error


def test_settings_that_cannot_be_run_are_explained_before_anything_happens(tmp_path):
    result, _events = archive(tmp_path, FakeClient(numbered(1)), mode=SaveMode.TEXT, text_path=None)
    assert result.outcome is Outcome.FAILED and "where to save" in result.error


def test_a_place_that_cannot_be_written_is_explained(tmp_path):
    blocked = tmp_path / "blocked"
    blocked.mkdir()
    result, _events = archive(tmp_path, FakeClient(numbered(1)), mode=SaveMode.TEXT, text_path=blocked)
    assert result.outcome is Outcome.FAILED and "Cannot write there" in result.error


def test_a_failure_in_the_middle_keeps_what_was_done_and_says_what_happened(tmp_path):
    client = FakeClient(numbered(5))

    async def breaking(entity, reverse=True, min_id=0):
        for message in client.messages:
            if message.id > min_id:
                if message.id == 4:
                    raise ConnectionError("network down")
                yield message

    client.iter_messages = breaking
    result, _events = archive(tmp_path, client, mode=SaveMode.TEXT)
    assert result.outcome is Outcome.FAILED and "Could not reach Telegram" in result.error
    assert text_of(tmp_path).count(SEPARATOR_LINE) == 3 and result.stats.texts == 3
    result, _events = archive(tmp_path, FakeClient(numbered(5)), mode=SaveMode.TEXT)  # and it can be continued
    assert result.stats.texts == 2 and text_of(tmp_path).count(SEPARATOR_LINE) == 5


def test_the_counts_in_every_event_are_the_counts_at_that_moment(tmp_path):
    client = FakeClient([FakeMessage(id=n, text="t", media=photo_media()) for n in range(1, 4)])
    _result, events = archive(tmp_path, client)
    saved = [event for event in events if event.kind is EventKind.SAVED]
    assert [event.stats.files for event in saved] == [1, 2, 3]
    assert events[-1].kind is EventKind.PROGRESS and events[-1].stats.files == 3


# --- A time period ---

def at(day, hour=12):
    """A moment of January 2026, in UTC."""
    return datetime(2026, 1, day, hour, tzinfo=timezone.utc)


def days(count, **kwargs):
    """One message a day, 1 to ``count`` January 2026, each with a small document."""
    return [
        FakeMessage(id=n, text=f"message {n}", media=document_media(f"file{n}.pdf", size=n), date=at(n), **kwargs)
        for n in range(1, count + 1)
    ]


def written_numbers(tmp_path):
    """The numbers of the messages in the text file, in the order they are there."""
    return [int(line.split()[1]) for line in text_of(tmp_path).splitlines() if line.startswith("message ")]


def written_numbers_of(tmp_path):
    """The numbers of the messages in the text file, found by their date, which is that of their day in January."""
    days = [int(line.split("-")[2].split()[0]) for line in text_of(tmp_path).splitlines() if "Date:" in line]
    return days


def saved_state(tmp_path):
    return StateStore(tmp_path / "state").load(str(channel().id))


def test_only_the_messages_of_the_period_are_saved(tmp_path):
    client = FakeClient(days(10))
    result, _events = archive(tmp_path, client, mode=SaveMode.TEXT, since=at(3, 0), until=at(6, 0))
    assert result.outcome is Outcome.DONE
    assert written_numbers(tmp_path) == [3, 4, 5]
    assert result.stats.messages == 3 and result.stats.texts == 3


def test_the_channel_is_not_read_from_its_beginning_and_not_past_the_end_of_the_period(tmp_path):
    client = FakeClient(days(10))
    archive(tmp_path, client, mode=SaveMode.TEXT, since=at(3, 0), until=at(6, 0))
    assert min(client.served) == 3  # nothing before the period was handed out
    assert max(client.served) == 6  # the first message after it ends the walk, and nothing later is read


def test_a_period_with_only_a_start_goes_to_the_end_and_one_with_only_an_end_starts_at_the_beginning(tmp_path):
    archive(tmp_path, FakeClient(days(10)), mode=SaveMode.TEXT, since=at(8, 0))
    assert written_numbers(tmp_path) == [8, 9, 10]
    archive(tmp_path / "second", FakeClient(days(10)), mode=SaveMode.TEXT, until=at(3, 0))
    assert written_numbers(tmp_path / "second") == [1, 2]


def test_the_start_of_a_period_is_included_and_its_end_is_not(tmp_path):
    messages = [
        FakeMessage(id=1, text="message 1", date=at(3, 0) - timedelta(seconds=1)),
        FakeMessage(id=2, text="message 2", date=at(3, 0)),
        FakeMessage(id=3, text="message 3", date=at(4, 0) - timedelta(seconds=1)),
        FakeMessage(id=4, text="message 4", date=at(4, 0)),
    ]
    archive(tmp_path, FakeClient(messages), mode=SaveMode.TEXT, since=at(3, 0), until=at(4, 0))
    assert written_numbers(tmp_path) == [2, 3]


def test_a_message_older_than_the_period_that_telegram_sends_anyway_is_not_saved(tmp_path):
    class Careless(FakeClient):
        async def iter_messages(self, entity, reverse=True, min_id=0, offset_date=None, limit=None):
            async for message in super().iter_messages(entity, reverse, min_id, None, limit):  # ignores the date
                yield message

    result, _events = archive(tmp_path, Careless(days(6)), mode=SaveMode.TEXT, since=at(4, 0))
    assert written_numbers(tmp_path) == [4, 5, 6] and result.stats.messages == 3


def test_the_period_limits_the_files_too(tmp_path):
    client = FakeClient(days(10))
    result, _events = archive(tmp_path, client, mode=SaveMode.FILES, since=at(3, 0), until=at(6, 0))
    assert files_in(tmp_path) == ["file3.pdf", "file4.pdf", "file5.pdf"] and result.stats.files == 3


def test_text_and_files_are_both_limited_by_one_period(tmp_path):
    client = FakeClient(days(10))
    archive(tmp_path, client, since=at(2, 0), until=at(4, 0))
    assert written_numbers(tmp_path) == [2, 3] and files_in(tmp_path) == ["file2.pdf", "file3.pdf"]


def test_a_period_without_messages_saves_nothing_and_is_done(tmp_path):
    result, _events = archive(tmp_path, FakeClient(days(5)), since=at(20, 0))
    assert result.outcome is Outcome.DONE and result.stats == ArchiveStats()
    assert text_of(tmp_path) == "" and files_in(tmp_path) == []


def test_a_period_that_ends_before_it_starts_is_explained_before_anything_happens(tmp_path):
    client = FakeClient(days(5))
    result, _events = archive(tmp_path, client, since=at(5, 0), until=at(3, 0))
    assert result.outcome is Outcome.FAILED and "ends before it starts" in result.error
    assert client.served == [] and not (tmp_path / "out").exists()


def test_a_request_to_wait_while_looking_for_the_start_of_the_period_is_waited_out(tmp_path):
    client = FakeClient(days(6))
    client.flood_waits[3] = 0  # the first message of the period is where Telegram says "slow down"
    result, events = archive(tmp_path, client, mode=SaveMode.TEXT, since=at(3, 0))
    assert result.outcome is Outcome.DONE and written_numbers(tmp_path) == [3, 4, 5, 6]
    assert any(event.kind is EventKind.NOTICE and "wait" in event.title for event in events)


def test_each_part_remembers_when_what_it_saved_begins(tmp_path):
    archive(tmp_path, FakeClient(days(10)), since=at(3, 0), until=at(6, 0))
    state = saved_state(tmp_path)
    assert state.text.since == at(3, 0).isoformat() and state.files.since == at(3, 0).isoformat()
    archive(tmp_path / "all", FakeClient(days(3)))
    assert saved_state(tmp_path / "all").text.since == ""  # nothing limited it: from the first message


def test_the_same_period_run_again_does_only_what_is_new(tmp_path):
    client = FakeClient(days(10))
    archive(tmp_path, client, mode=SaveMode.TEXT, since=at(3, 0), until=at(6, 0))
    again = FakeClient(days(10))
    result, _events = archive(tmp_path, again, mode=SaveMode.TEXT, since=at(3, 0), until=at(6, 0))
    assert result.stats.texts == 0 and written_numbers(tmp_path) == [3, 4, 5]
    # One look at the first message of the period, then it goes on after the last message saved: the only message
    # it reads is the one that ends the period.
    assert again.served == [3, 6]


def test_a_period_that_ends_later_goes_on_where_the_last_one_ended(tmp_path):
    archive(tmp_path, FakeClient(days(10)), mode=SaveMode.TEXT, since=at(3, 0), until=at(6, 0))
    result, events = archive(tmp_path, FakeClient(days(10)), mode=SaveMode.TEXT, since=at(3, 0), until=at(9, 0))
    assert written_numbers(tmp_path) == [3, 4, 5, 6, 7, 8] and result.stats.texts == 3
    assert not any(event.kind is EventKind.NOTICE for event in events)


def test_a_period_that_starts_later_than_what_was_saved_adds_only_the_new_messages(tmp_path):
    archive(tmp_path, FakeClient(days(10)), mode=SaveMode.TEXT, until=at(4, 0))  # from the beginning to the 3rd
    result, _events = archive(tmp_path, FakeClient(days(10)), mode=SaveMode.TEXT, since=at(2, 0))
    assert written_numbers(tmp_path) == list(range(1, 11)) and result.stats.texts == 7


def test_a_period_that_starts_earlier_than_the_saved_text_saves_the_text_again_from_the_new_start(tmp_path):
    archive(tmp_path, FakeClient(days(10)), mode=SaveMode.TEXT, since=at(5, 0))
    assert written_numbers(tmp_path) == [5, 6, 7, 8, 9, 10]
    result, events = archive(tmp_path, FakeClient(days(10)), mode=SaveMode.TEXT, since=at(2, 0))
    assert written_numbers(tmp_path) == list(range(2, 11)) and result.stats.texts == 9  # none twice
    assert any(event.kind is EventKind.NOTICE and "starts earlier" in event.title for event in events)
    assert saved_state(tmp_path).text.since == at(2, 0).isoformat()


def test_all_time_after_a_limited_period_saves_the_whole_channel(tmp_path):
    archive(tmp_path, FakeClient(days(8)), mode=SaveMode.TEXT, since=at(5, 0))
    archive(tmp_path, FakeClient(days(8)), mode=SaveMode.TEXT)
    assert written_numbers(tmp_path) == list(range(1, 9))


def test_a_period_after_the_end_of_what_was_saved_skips_the_messages_between(tmp_path):
    archive(tmp_path, FakeClient(days(10)), mode=SaveMode.TEXT, until=at(3, 0))  # 1 and 2
    client = FakeClient(days(10))
    result, _events = archive(tmp_path, client, mode=SaveMode.TEXT, since=at(7, 0))
    assert written_numbers(tmp_path) == [1, 2, 7, 8, 9, 10] and result.stats.texts == 4
    assert not any(3 <= number <= 6 for number in client.served)  # the gap was not even read
    assert saved_state(tmp_path).text.since == at(7, 0).isoformat()  # what is remembered stays true


def test_the_files_of_a_period_that_starts_earlier_are_checked_again_but_not_downloaded_twice(tmp_path):
    first = FakeClient(days(10))
    archive(tmp_path, first, mode=SaveMode.FILES, since=at(5, 0))
    assert len(first.downloaded) == 6
    second = FakeClient(days(10))
    result, events = archive(tmp_path, second, mode=SaveMode.FILES, since=at(2, 0))
    assert len(second.downloaded) == 3  # only 2, 3 and 4 are new
    assert result.stats.files == 3 and result.stats.skipped == 6
    assert files_in(tmp_path) == [f"file{n}.pdf" for n in (10, 2, 3, 4, 5, 6, 7, 8, 9)]
    assert any(event.kind is EventKind.NOTICE and "files" in event.title for event in events)


def test_without_continuing_the_period_is_saved_from_scratch(tmp_path):
    archive(tmp_path, FakeClient(days(10)), mode=SaveMode.TEXT, since=at(3, 0), until=at(6, 0))
    archive(tmp_path, FakeClient(days(10)), mode=SaveMode.TEXT, since=at(4, 0), until=at(7, 0), resume=False)
    assert written_numbers(tmp_path) == [4, 5, 6]


def test_a_period_goes_with_a_stop_and_a_continue(tmp_path):
    """Stopped half way through a period, the next run finishes the same period and repeats nothing."""
    stop = asyncio.Event()
    client = FakeClient(days(10))
    client.on_download = lambda owner: stop.set() if owner == 5 else None
    first, _events = archive(tmp_path, client, stop=stop, since=at(3, 0), until=at(9, 0))
    assert first.outcome is Outcome.STOPPED
    second, _events = archive(tmp_path, FakeClient(days(10)), since=at(3, 0), until=at(9, 0))
    assert second.outcome is Outcome.DONE
    assert written_numbers(tmp_path) == [3, 4, 5, 6, 7, 8]
    assert files_in(tmp_path) == [f"file{n}.pdf" for n in (3, 4, 5, 6, 7, 8)]


# --- Changing the filter of the files between two runs ---

def mixed_files():
    return [
        FakeMessage(id=1, text="a", media=document_media("report.pdf", size=1)),
        FakeMessage(id=2, text="b", media=document_media("holiday.mp4", size=2)),
        FakeMessage(id=3, text="c", media=document_media("invoice.pdf", size=3)),
        FakeMessage(id=4, text="d", media=document_media("song.mp3", size=4)),
    ]


def fetched(tmp_path, **settings):
    """Run the files of ``mixed_files`` once with these settings; the client and the events."""
    client = FakeClient(mixed_files())
    _result, events = archive(tmp_path, client, mode=SaveMode.FILES, **settings)
    return client, events


def downloaded_names(client):
    return [path.name.removesuffix(".part") for path in client.downloaded]


def test_asking_for_more_types_than_last_time_downloads_the_older_files_of_the_new_types(tmp_path):
    fetched(tmp_path, extensions=frozenset({"pdf"}))
    assert files_in(tmp_path) == ["invoice.pdf", "report.pdf"]
    client, events = fetched(tmp_path, extensions=frozenset({"pdf", "mp4"}))
    assert files_in(tmp_path) == ["holiday.mp4", "invoice.pdf", "report.pdf"]
    assert downloaded_names(client) == ["holiday.mp4"]  # only the new one; the two pdf files were already there
    assert any(event.kind is EventKind.NOTICE and "lets more through" in event.title for event in events)


def test_asking_for_the_same_types_or_for_less_just_goes_on(tmp_path):
    fetched(tmp_path, extensions=frozenset({"pdf", "mp4"}))
    client, events = fetched(tmp_path, extensions=frozenset({"pdf", "mp4"}))
    assert client.served == [] or min(client.served) > 4  # nothing of the channel is looked at again
    client, events = fetched(tmp_path, extensions=frozenset({"pdf"}))
    assert not any(event.kind is EventKind.NOTICE for event in events)
    assert saved_state(tmp_path).files.filter.types == frozenset({"pdf"})


def test_going_back_to_more_types_after_asking_for_fewer_starts_over_again(tmp_path):
    fetched(tmp_path, extensions=frozenset({"pdf", "mp4"}))
    fetched(tmp_path, extensions=frozenset({"pdf"}))  # narrower: goes on, and from now on only pdf is covered
    client, events = fetched(tmp_path, extensions=frozenset({"pdf", "mp4"}))
    assert any(event.kind is EventKind.NOTICE for event in events)
    assert client.served and min(client.served) == 1  # looked at the channel from its start again


def test_all_types_after_a_limited_set_starts_over_and_a_limited_set_after_all_types_goes_on(tmp_path):
    fetched(tmp_path, extensions=frozenset({"mp3"}))
    client, _events = fetched(tmp_path)  # every type
    names = ["holiday.mp4", "invoice.pdf", "report.pdf", "song.mp3"]
    assert files_in(tmp_path) == names and len(client.downloaded) == 3
    client, events = fetched(tmp_path, extensions=frozenset({"pdf"}))
    assert not any(event.kind is EventKind.NOTICE for event in events)


def test_the_words_of_a_file_name_are_a_filter_that_is_remembered_too(tmp_path):
    fetched(tmp_path, name_words=("report",))
    assert files_in(tmp_path) == ["report.pdf"]
    client, events = fetched(tmp_path, name_words=("invoice",))  # a different word is not narrower
    assert files_in(tmp_path) == ["invoice.pdf", "report.pdf"] and downloaded_names(client) == ["invoice.pdf"]
    assert any(event.kind is EventKind.NOTICE for event in events)
    client, events = fetched(tmp_path)  # no word at all is wider
    assert len(files_in(tmp_path)) == 4 and any(event.kind is EventKind.NOTICE for event in events)


def test_the_types_and_the_words_are_both_taken_into_account(tmp_path):
    fetched(tmp_path, extensions=frozenset({"pdf"}), name_words=("report",))
    fetched(tmp_path, extensions=frozenset({"pdf"}), name_words=("report",))  # the same: goes on
    client, events = fetched(tmp_path, extensions=frozenset({"pdf", "mp4"}), name_words=("report",))
    assert any(event.kind is EventKind.NOTICE for event in events)  # more types, though the same word


def test_a_state_saved_before_filters_were_remembered_is_taken_as_unchanged(tmp_path):
    fetched(tmp_path, extensions=frozenset({"pdf"}))
    store = StateStore(tmp_path / "state")
    state = store.load(str(channel().id))
    state.files.filter = None  # what a version without this memory would have left
    store.save(str(channel().id), state)
    client, events = fetched(tmp_path, extensions=frozenset({"pdf"}))
    assert not any(event.kind is EventKind.NOTICE for event in events)
    assert saved_state(tmp_path).files.filter.types == frozenset({"pdf"})  # remembered from now on


def test_a_filter_that_cannot_be_read_back_makes_the_files_start_over_to_be_sure(tmp_path):
    fetched(tmp_path, extensions=frozenset({"pdf"}))
    state_file = next((tmp_path / "state").glob("*.json"))
    damaged = json.loads(state_file.read_text(encoding="utf-8"))
    damaged["files"]["filter"] = "pdf"
    state_file.write_text(json.dumps(damaged), encoding="utf-8")
    client, events = fetched(tmp_path, extensions=frozenset({"pdf"}))
    assert any(event.kind is EventKind.NOTICE for event in events) and not client.downloaded  # looked, kept


# --- Words the text has to have ---

def talk():
    """Messages about different things, one a day."""
    texts = ["Big SALE today", "Nothing special", "free shipping on all orders", "sale ends soon", "Good morning"]
    return [FakeMessage(id=n, text=text, date=at(n)) for n, text in enumerate(texts, start=1)]


def said(tmp_path, client=None, **settings):
    """Run ``talk`` (or another client) once for the text with these settings; the result and the events."""
    return archive(tmp_path, client or FakeClient(talk()), mode=SaveMode.TEXT, **settings)


def test_only_the_texts_with_one_of_the_words_are_saved_whatever_the_case(tmp_path):
    result, _events = said(tmp_path, text_words=("sale",))
    assert written_numbers_of(tmp_path) == [1, 4] and result.stats.texts == 2
    assert result.stats.messages == 5  # all five were looked at, two were written
    assert "Nothing special" not in text_of(tmp_path)


def test_a_text_with_any_of_several_words_is_saved(tmp_path):
    said(tmp_path, text_words=("sale", "morning"))
    assert written_numbers_of(tmp_path) == [1, 4, 5]


def test_a_phrase_matches_as_a_whole_and_across_line_breaks(tmp_path):
    messages = [
        FakeMessage(id=1, text="free shipping today", date=at(1)),
        FakeMessage(id=2, text="free\n  shipping again", date=at(2)),
        FakeMessage(id=3, text="free and shipping apart", date=at(3)),
    ]
    said(tmp_path, FakeClient(messages), text_words=("Free Shipping",))
    assert written_numbers_of(tmp_path) == [1, 2]


def test_arabic_is_found_whatever_its_marks_and_alef(tmp_path):
    welcome = ("\u0623\u064e\u0647\u0652\u0644\u064b\u0627 \u0628\u0643\u0645 "
               "\u0641\u064a \u0627\u0644\u0642\u0646\u0627\u0629")
    messages = [
        FakeMessage(id=1, text=welcome, date=at(1)),
        FakeMessage(id=2, text="\u0645\u0633\u0627\u0621 \u0627\u0644\u062e\u064a\u0631", date=at(2)),
    ]
    said(tmp_path, FakeClient(messages), text_words=("\u0627\u0647\u0644\u0627",))
    assert written_numbers_of(tmp_path) == [1]


def test_the_caption_of_a_file_is_a_text_like_any_other(tmp_path):
    messages = [
        FakeMessage(id=1, text="the report for sale", media=document_media("a.pdf", size=1), date=at(1)),
        FakeMessage(id=2, text="holiday photos", media=document_media("b.pdf", size=2), date=at(2)),
        FakeMessage(id=3, text="", media=document_media("c.pdf", size=3), date=at(3)),  # no text at all
    ]
    said(tmp_path, FakeClient(messages), text_words=("sale",))
    assert written_numbers_of(tmp_path) == [1]


def test_the_plain_text_is_compared_not_the_one_with_the_marks_of_bold_and_links(tmp_path):
    messages = [FakeMessage(id=1, text="**big** [sale](https://x.example)", raw_text="big sale", date=at(1))]
    said(tmp_path, FakeClient(messages), text_words=("big sale",))
    assert "**big**" in text_of(tmp_path)  # what is written keeps its marks; what is compared does not have them


def test_the_words_of_the_text_do_not_decide_which_files_are_downloaded(tmp_path):
    messages = [
        FakeMessage(id=1, text="the sale list", media=document_media("a.pdf", size=1), date=at(1)),
        FakeMessage(id=2, text="holiday photos", media=document_media("b.pdf", size=2), date=at(2)),
    ]
    archive(tmp_path, FakeClient(messages), text_words=("sale",))  # text and files
    assert written_numbers_of(tmp_path) == [1] and files_in(tmp_path) == ["a.pdf", "b.pdf"]


def test_without_words_every_text_is_saved(tmp_path):
    said(tmp_path)
    assert written_numbers_of(tmp_path) == [1, 2, 3, 4, 5]


def test_a_word_made_of_nothing_but_marks_is_no_limit_at_all(tmp_path):
    said(tmp_path, text_words=("\u0640\u0640", " "))
    assert written_numbers_of(tmp_path) == [1, 2, 3, 4, 5]


def test_the_words_go_with_the_period(tmp_path):
    said(tmp_path, text_words=("sale",), since=at(2, 0))
    assert written_numbers_of(tmp_path) == [4]


def test_the_words_of_the_file_names_can_be_several_and_are_compared_like_the_others(tmp_path):
    fetched(tmp_path, name_words=("REPORT", "song"))
    assert files_in(tmp_path) == ["report.pdf", "song.mp3"]


def test_the_words_of_a_file_name_do_not_apply_to_photos(tmp_path):
    messages = [
        FakeMessage(id=1, text="", media=photo_media(), date=at(1)),
        FakeMessage(id=2, text="", media=document_media("other.pdf", size=2), date=at(2)),
    ]
    archive(tmp_path, FakeClient(messages), mode=SaveMode.FILES, name_words=("report",))
    assert files_in(tmp_path) == ["photo_1.jpg"]


def test_the_words_of_the_text_are_remembered_by_the_text_part(tmp_path):
    said(tmp_path, text_words=("Sale", "sale", "\u0623\u062d\u0645\u062f"))
    assert saved_state(tmp_path).text.filter.words == frozenset({"sale", "\u0627\u062d\u0645\u062f"})


def test_asking_for_the_same_words_goes_on_and_adds_only_what_is_new(tmp_path):
    said(tmp_path, text_words=("sale",))
    more = talk() + [FakeMessage(id=6, text="another sale", date=at(6))]
    result, events = said(tmp_path, FakeClient(more), text_words=("sale",))
    assert written_numbers_of(tmp_path) == [1, 4, 6] and result.stats.texts == 1
    assert not any(event.kind is EventKind.NOTICE for event in events)


def test_asking_for_fewer_words_goes_on_and_only_the_new_messages_get_the_narrower_words(tmp_path):
    said(tmp_path, text_words=("sale", "morning"))
    more = talk() + [FakeMessage(id=6, text="sale morning", date=at(6)), FakeMessage(id=7, text="morning", date=at(7))]
    result, events = said(tmp_path, FakeClient(more), text_words=("sale",))
    assert written_numbers_of(tmp_path) == [1, 4, 5, 6] and not any(e.kind is EventKind.NOTICE for e in events)
    assert saved_state(tmp_path).text.filter.words == frozenset({"sale"})


def test_asking_for_more_words_saves_the_text_again_from_the_start_and_says_so(tmp_path):
    said(tmp_path, text_words=("sale",))
    result, events = said(tmp_path, text_words=("sale", "morning"))
    assert written_numbers_of(tmp_path) == [1, 4, 5]  # the file is what the new words ask for, nothing twice
    assert any(event.kind is EventKind.NOTICE and "words" in event.title for event in events)


def test_other_words_are_not_fewer_words_and_no_words_at_all_is_more(tmp_path):
    said(tmp_path, text_words=("sale",))
    said(tmp_path, text_words=("morning",))
    assert written_numbers_of(tmp_path) == [5]
    said(tmp_path)
    assert written_numbers_of(tmp_path) == [1, 2, 3, 4, 5]


def test_words_asked_after_all_the_texts_go_on_without_starting_over(tmp_path):
    said(tmp_path)
    result, events = said(tmp_path, text_words=("sale",))
    assert written_numbers_of(tmp_path) == [1, 2, 3, 4, 5] and result.stats.texts == 0  # what was saved stays
    assert not any(event.kind is EventKind.NOTICE for event in events)


def test_a_text_saved_before_words_were_remembered_is_taken_as_unchanged(tmp_path):
    said(tmp_path)
    store = StateStore(tmp_path / "state")
    state = store.load(str(channel().id))
    state.text.filter = None  # what a version without this memory would have left
    store.save(str(channel().id), state)
    result, events = said(tmp_path)
    assert not any(event.kind is EventKind.NOTICE for event in events)
    assert saved_state(tmp_path).text.filter.words == frozenset()


def test_the_words_and_the_period_go_together_and_a_later_run_adds_what_came_after(tmp_path):
    said(tmp_path, text_words=("sale", "free"), since=at(2, 0))
    assert written_numbers_of(tmp_path) == [3, 4]  # 1 has the word but is before the period; 5 is after no word
    more = talk() + [FakeMessage(id=6, text="a free gift", date=at(6))]
    result, events = said(tmp_path, FakeClient(more), text_words=("sale", "free"), since=at(2, 0))
    assert written_numbers_of(tmp_path) == [3, 4, 6] and result.stats.texts == 1
    assert not any(event.kind is EventKind.NOTICE for event in events)


# --- A power cut ---

def test_the_text_is_on_the_disk_before_the_progress_says_it_is(tmp_path, monkeypatch):
    """The progress file must never be ahead of the text: the text is forced onto the disk before it is saved."""
    import os

    order = []
    real_fsync, real_save = os.fsync, StateStore.save

    def spy_fsync(descriptor):
        order.append("fsync")
        return real_fsync(descriptor)

    def spy_save(self, key, state):
        order.append("progress")
        return real_save(self, key, state)

    monkeypatch.setattr(os, "fsync", spy_fsync)
    monkeypatch.setattr(StateStore, "save", spy_save)
    archive(tmp_path, FakeClient(numbered(3)), mode=SaveMode.TEXT)
    assert "progress" in order and "fsync" in order[:order.index("progress")]
    assert text_of(tmp_path).count("message ") == 3


def test_a_download_is_on_the_disk_before_it_gets_its_real_name(tmp_path, monkeypatch):
    """A file with its real name is taken as whole by the next run, so its content must be on the disk by then."""
    import web.telegram.archiver as archiver_module

    seen = []
    real = archiver_module.fsync_file

    def spy(path):
        final = str(path)[: -len(".part")]
        seen.append((str(path).endswith(".part"), os.path.exists(final), os.path.getsize(path)))
        return real(path)

    monkeypatch.setattr(archiver_module, "fsync_file", spy)
    client = FakeClient([FakeMessage(id=1, media=document_media("report.pdf", size=120))])
    archive(tmp_path, client, mode=SaveMode.FILES)
    assert seen == [(True, False, 120)]               # a .part file, not yet renamed, already complete
    assert files_in(tmp_path) == ["report.pdf"]
