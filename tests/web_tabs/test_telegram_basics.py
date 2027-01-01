# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The small parts of the Telegram archiver: channel names, message text, file names, progress and error words."""

import asyncio
import json
import socket
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from telethon import errors

from web.telegram.channel import ChannelError, parse_channel
from web.telegram.formatting import SEPARATOR_LINE, format_message, human_size, message_link
from web.telegram.models import ArchiveSettings, SaveMode
from web.telegram.naming import attachment_name, clean_file_name, with_message_id
from web.telegram.problems import TelegramProblem, describe_error
from web.telegram.state import ChannelState, Frontier, PartFilter, PartState, StateStore
from telegram_support import FakeMessage, channel, document_media, reactions

# --- channel names ---

@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("news_channel", "news_channel"),
        ("@news_channel", "news_channel"),
        ("  @News_Channel  ", "News_Channel"),
        ("t.me/news_channel", "news_channel"),
        ("https://t.me/news_channel", "news_channel"),
        ("http://www.t.me/news_channel/123?single", "news_channel"),
        ("https://t.me/s/news_channel", "news_channel"),
        ("https://telegram.me/news_channel", "news_channel"),
        ("https://t.me/c/1234567890/45", -1001234567890),
        ("-1001234567890", -1001234567890),
        ("1234567890", -1001234567890),
    ],
)
def test_what_people_type_for_a_channel_is_understood(typed, expected):
    assert parse_channel(typed) == expected


@pytest.mark.parametrize("typed", ["", "   ", "abc", "has space", "bad-name", "1abcde", "x" * 40, "@@"])
def test_what_cannot_be_a_channel_is_refused(typed):
    with pytest.raises(ChannelError):
        parse_channel(typed)


def test_an_invitation_link_is_explained():
    for link in ("https://t.me/+AbCdEf123", "t.me/joinchat/AbCdEf"):
        with pytest.raises(ChannelError, match="invitation link"):
            parse_channel(link)


# --- the text of a message ---

def test_message_links_are_public_for_a_username_and_private_for_a_channel_without_one():
    assert message_link(channel("news_channel"), 5) == "https://t.me/news_channel/5"
    assert message_link(channel(None, 777), 5) == "https://t.me/c/777/5"
    assert message_link(object(), 5) == ""  # not a channel: there is no link to give


def test_a_message_is_written_with_its_text_views_reactions_date_and_link():
    message = FakeMessage(id=1, text="  Hello  ", views=12345, reactions=reactions(**{"👍": 2}))
    assert format_message(message, "https://t.me/x/1") == (
        "Hello\n👁️ Views: 12,345\n❤️ Reactions: 👍×2\n📅 Date: 2026-01-02 03:04:05\n"
        f"🔗 Link: https://t.me/x/1\n{SEPARATOR_LINE}\n\n"
    )


def test_what_a_message_does_not_have_is_left_out():
    text = format_message(FakeMessage(id=1, text="Only text"), "")
    assert "Views" not in text and "Reactions" not in text and "Link" not in text and text.startswith("Only text\n")


@pytest.mark.parametrize(
    ("size", "shown"),
    [(0, "0 B"), (999, "999 B"), (1024, "1.0 KB"), (1536, "1.5 KB"), (5 * 1024**2, "5.0 MB"), (3 * 1024**3, "3.0 GB")],
)
def test_sizes_are_shown_the_way_people_read_them(size, shown):
    assert human_size(size) == shown


# --- file names ---

@pytest.mark.parametrize(
    ("name", "clean"),
    [
        ("report.pdf", "report.pdf"),
        ("تقرير مارس.pdf", "تقرير مارس.pdf"),
        ("../../etc/passwd", "_.._etc_passwd"),
        ("a/b\\c.txt", "a_b_c.txt"),
        ('what?"is*this<>.txt', "what__is_this__.txt"),
        (".hidden", "hidden"),
        ("..", "file"),
        ("   ", "file"),
        ("nul.txt", "_nul.txt"),
        ("name. ", "name"),
    ],
)
def test_a_file_name_chosen_by_a_stranger_is_made_safe(name, clean):
    assert clean_file_name(name) == clean


def test_a_long_name_is_shortened_by_bytes_and_keeps_its_extension():
    for stem in ("a" * 500, "ملف" * 300):
        cleaned = clean_file_name(stem + ".pdf")
        assert cleaned.endswith(".pdf") and len(cleaned.encode("utf-8")) <= 200


def test_an_attachment_without_a_name_is_named_from_its_message_and_type():
    assert attachment_name(document_media(None, mime="video/mp4").document, 9) == "unnamed_file_9.mp4"
    assert attachment_name(document_media(None, mime="application/pdf").document, 9) == "unnamed_file_9.pdf"
    assert attachment_name(document_media("x.txt").document, 9) == "x.txt"
    assert attachment_name(document_media("../x.txt").document, 9) == "_x.txt"


def test_two_files_of_one_name_are_told_apart_by_the_message_number():
    assert with_message_id("report.pdf", 42) == "report_42.pdf" and with_message_id("noext", 3) == "noext_3"


# --- what the archiver is asked ---

def test_settings_say_what_is_missing():
    base = {"channel": "x_channel", "mode": SaveMode.BOTH}
    assert ArchiveSettings(**base).problem() == "Choose where to save the messages."
    assert ArchiveSettings(**base, text_path="t").problem() == "Choose where to save the files."
    assert ArchiveSettings(**base, text_path="t", files_dir="f").problem() is None
    blank = ArchiveSettings("  ", SaveMode.TEXT, text_path="t")
    assert blank.problem() == "Type the channel's username, link or number."
    assert ArchiveSettings("x_channel", SaveMode.FILES, files_dir="f").problem() is None


@pytest.mark.parametrize(
    ("mode", "text", "files"),
    [(SaveMode.TEXT, True, False), (SaveMode.FILES, False, True), (SaveMode.BOTH, True, True)],
)
def test_what_each_mode_saves(mode, text, files):
    assert (mode.saves_text, mode.saves_files) == (text, files)


# --- progress ---

def test_the_frontier_waits_for_the_oldest_unfinished_download():
    frontier = Frontier(10)
    assert frontier.value == 10
    frontier.begin(11)
    frontier.seen(12)
    frontier.begin(13)
    frontier.seen(14)
    assert frontier.value == 10  # 11 is still downloading
    frontier.finish(13)
    assert frontier.value == 10  # finishing a later one changes nothing
    frontier.finish(11)
    assert frontier.value == 14


def test_the_state_of_a_channel_is_remembered_and_a_damaged_file_is_forgotten(tmp_path):
    store = StateStore(tmp_path / "state")
    assert store.load("123") == ChannelState()  # nothing yet
    state = ChannelState(PartState("/t.txt", 40), PartState("/files", 38), {"5": "a.pdf", "9": "ب.pdf"})
    store.save("123", state)
    assert store.load("123") == state
    (tmp_path / "state" / "123.json").write_text("{not json", encoding="utf-8")
    assert store.load("123") == ChannelState()
    wrong_types = '{"text": {"done": "x"}, "files": 5, "downloaded": {"1": 2}}'
    (tmp_path / "state" / "123.json").write_text(wrong_types, encoding="utf-8")
    assert store.load("123") == ChannelState()


def test_a_save_never_leaves_a_half_written_file_behind(tmp_path):
    store = StateStore(tmp_path)
    store.save("1", ChannelState())
    assert sorted(path.name for path in tmp_path.iterdir()) == ["1.json"]


def test_a_channel_key_cannot_point_outside_the_folder(tmp_path):
    store = StateStore(tmp_path / "state")
    store.save("../../escape", ChannelState())
    assert [path.name for path in (tmp_path / "state").iterdir()] == ["escape.json"]
    assert not (tmp_path / "escape.json").exists()


# --- words for the user ---

@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (errors.FloodWaitError(request=None, capture=42), "wait 42 seconds"),
        (errors.ApiIdInvalidError(request=None), "API ID and hash"),
        (errors.ChannelPrivateError(request=None), "private"),
        (errors.UsernameNotOccupiedError(request=None), "no channel with that username"),
        (errors.AuthKeyUnregisteredError(request=None), "Sign in again"),
        (errors.PhoneNumberInvalidError(request=None), "international form"),
        (errors.PhoneCodeInvalidError(request=None), "code is not right"),
        (errors.PhoneCodeExpiredError(request=None), "expired"),
        (errors.PasswordHashInvalidError(request=None), "password is not right"),
        (ConnectionError("x"), "Could not reach Telegram"),
        (asyncio.TimeoutError(), "Could not reach Telegram"),
        (socket.gaierror(-2, "Name or service not known"), "Could not reach Telegram"),
        (PermissionError(13, "Permission denied"), "Could not write the file: Permission denied"),
        (OSError("disk full"), "Could not write the file: disk full"),
        (TelegramProblem("my own words"), "my own words"),
        (RuntimeError("something odd"), "something odd"),
        (RuntimeError(), "RuntimeError"),
    ],
)
def test_errors_are_described_in_words_the_user_can_act_on(error, expected):
    assert expected in describe_error(error)


def test_when_what_a_part_saved_begins_is_remembered_and_an_old_state_file_begins_at_the_start(tmp_path):
    store = StateStore(tmp_path / "state")
    store.save("77", ChannelState(PartState("/t.txt", 40, "2026-01-03T00:00:00+00:00"), PartState("/files", 38)))
    loaded = store.load("77")
    assert loaded.text.since == "2026-01-03T00:00:00+00:00" and loaded.files.since == ""
    (tmp_path / "state" / "88.json").write_text('{"text": {"target": "/t.txt", "done": 5}}', encoding="utf-8")
    assert store.load("88").text.since == ""  # saved before time periods existed: every run began at the start


def test_a_damaged_start_of_a_part_covers_nothing(tmp_path):
    store = StateStore(tmp_path / "state")
    (tmp_path / "state").mkdir()
    damaged = '{"text": {"target": "/t.txt", "done": 5, "since": 12}}'
    (tmp_path / "state" / "99.json").write_text(damaged, encoding="utf-8")
    assert not store.load("99").text.covers_from(datetime(2026, 1, 1, tzinfo=timezone.utc))


JAN_3 = datetime(2026, 1, 3, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    ("since", "wanted", "covered"),
    [
        ("", None, True),  # began at the first message: covers anything
        ("", JAN_3, True),
        (JAN_3.isoformat(), JAN_3, True),  # the same start
        (JAN_3.isoformat(), JAN_3 + timedelta(days=2), True),  # a later start is inside
        (JAN_3.isoformat(), JAN_3 - timedelta(seconds=1), False),  # an earlier start is not
        (JAN_3.isoformat(), None, False),  # the first message is earlier than any date
        ("not a moment", JAN_3, False),
        ("2026-01-03T00:00:00", JAN_3, False),  # no time zone to compare with
    ],
)
def test_a_part_knows_whether_what_it_saved_reaches_back_far_enough(since, wanted, covered):
    assert PartState("/t.txt", 5, since).covers_from(wanted) is covered


def test_a_period_that_ends_before_it_starts_cannot_be_run():
    start, end = datetime(2026, 1, 5, tzinfo=timezone.utc), datetime(2026, 1, 3, tzinfo=timezone.utc)
    base = {"channel": "news", "mode": SaveMode.TEXT, "text_path": Path("/tmp/messages.txt")}
    assert "ends before it starts" in ArchiveSettings(**base, since=start, until=end).problem()
    assert "ends before it starts" in ArchiveSettings(**base, since=start, until=start).problem()
    assert ArchiveSettings(**base, since=end, until=start).problem() is None
    assert ArchiveSettings(**base, since=start).problem() is None
    assert ArchiveSettings(**base, until=end).problem() is None


def test_what_a_part_was_limited_to_is_remembered_and_an_old_state_file_has_no_filter(tmp_path):
    store = StateStore(tmp_path / "state")
    limited = PartFilter(frozenset({"pdf", "mp4"}), frozenset({"report"}))
    store.save("77", ChannelState(PartState("/t.txt", 4), PartState("/files", 3, "", limited)))
    loaded = store.load("77")
    assert loaded.files.filter == limited and loaded.text.filter is None
    (tmp_path / "state" / "88.json").write_text('{"files": {"target": "/f", "done": 5}}', encoding="utf-8")
    assert store.load("88").files.filter is None  # saved before filters were remembered


@pytest.mark.parametrize(
    "damaged", ["pdf", 5, [], {"types": "pdf", "words": []}, {"types": ["pdf"]}, {"types": [1], "words": []}],
)
def test_a_filter_that_cannot_be_read_covers_nothing(tmp_path, damaged):
    store = StateStore(tmp_path / "state")
    (tmp_path / "state").mkdir()
    (tmp_path / "state" / "99.json").write_text(json.dumps({"files": {"target": "/f", "done": 5, "filter": damaged}}))
    for wanted in (PartFilter(), PartFilter(frozenset({"pdf"}))):
        assert not store.load("99").files.filter.covers(wanted)


@pytest.mark.parametrize(
    ("have", "wanted", "covered"),
    [
        (PartFilter(), PartFilter(), True),  # no limit covers no limit
        (PartFilter(), PartFilter(frozenset({"pdf"})), True),  # no limit covers any limit
        (PartFilter(frozenset({"pdf"})), PartFilter(), False),  # a limit does not cover no limit
        (PartFilter(frozenset({"pdf"})), PartFilter(frozenset({"pdf"})), True),
        (PartFilter(frozenset({"pdf", "mp4"})), PartFilter(frozenset({"mp4"})), True),  # fewer types
        (PartFilter(frozenset({"pdf"})), PartFilter(frozenset({"pdf", "mp4"})), False),  # more types
        (PartFilter(frozenset({"pdf"})), PartFilter(frozenset({"mp4"})), False),  # other types
        (PartFilter(words=frozenset({"report"})), PartFilter(frozenset({"pdf"}), frozenset({"report"})), True),
        (PartFilter(frozenset({"pdf"}), frozenset({"report"})), PartFilter(frozenset({"pdf"})), False),  # lost the word
    ],
)
def test_a_filter_covers_another_when_it_let_through_everything_the_other_would(have, wanted, covered):
    assert have.covers(wanted) is covered



def test_a_state_that_could_not_be_written_leaves_the_last_good_one(tmp_path, monkeypatch):
    import web.telegram.state as state_module

    store = StateStore(tmp_path)
    good = ChannelState(PartState("/t.txt", 40), PartState("/files", 38), {})
    store.save("1", good)

    def fails(path, content, encoding="utf-8"):
        raise OSError("disk full")

    monkeypatch.setattr(state_module, "write_atomically", fails)
    with pytest.raises(OSError):
        store.save("1", ChannelState(PartState("/t.txt", 99), PartState("/files", 99), {}))
    monkeypatch.undo()
    assert store.load("1") == good
    assert sorted(path.name for path in tmp_path.iterdir()) == ["1.json"]
