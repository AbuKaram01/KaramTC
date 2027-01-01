# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The list of channels: what an entry holds, how it is kept, what it means for the archiver, and how it reads."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from web.telegram.channels import (
    ChannelProfile,
    ChannelStore,
    ProfileError,
    describe_profile,
    new_profile,
    same_channel,
    settings_for,
)
from web.telegram.models import SaveMode

NOW = datetime(2026, 12, 7, 10, 30, tzinfo=timezone.utc)


def test_a_new_entry_has_an_id_of_its_own_and_asks_for_everything_in_a_plain_way():
    first, second = new_profile("  @newsroom  "), new_profile("@newsroom")
    assert first.id != second.id and first.channel == "@newsroom"
    assert (first.mode, first.period, first.file_types, first.name_words, first.text_words) == (
        SaveMode.BOTH, "all", frozenset(), (), (),
    )
    assert first.resume and first.enabled


def test_an_entry_changes_by_making_another_one_and_keeps_its_id():
    profile = new_profile("newsroom")
    changed = profile.with_(mode=SaveMode.TEXT, enabled=False)
    assert changed.id == profile.id and changed.mode is SaveMode.TEXT and profile.mode is SaveMode.BOTH


@pytest.mark.parametrize(
    ("first", "second", "same"),
    [
        ("newsroom", "@newsroom", True),
        ("@Newsroom", "newsroom", True),
        ("t.me/newsroom", "newsroom", True),
        ("https://t.me/newsroom", "@newsroom", True),
        ("1234567890", "-1001234567890", True),  # a channel number, with or without the -100 Telegram puts before it
        ("1234567890", "1234567891", False),
        ("newsroom", "otherchannel", False),
        ("not a channel!", "NOT A CHANNEL!", True),  # what cannot be read is compared as typed
    ],
)
def test_two_ways_of_writing_a_channel_are_the_same_channel_when_they_name_it(first, second, same):
    assert same_channel(first, second) is same


# --- what an entry means for the archiver ---

def test_the_files_and_the_text_go_in_a_folder_named_after_the_channel(tmp_path):
    settings = settings_for(new_profile("@news_channel"), tmp_path, NOW)
    assert settings.text_path == tmp_path / "news_channel" / "messages.txt"
    assert settings.files_dir == tmp_path / "news_channel" / "files"
    assert settings.channel == "@news_channel" and settings.mode is SaveMode.BOTH


def test_what_is_chosen_for_an_entry_reaches_the_archiver_but_only_for_what_the_mode_saves(tmp_path):
    profile = new_profile(
        "newsroom", file_types=frozenset({"pdf"}), name_words=("report",), text_words=("sale",), resume=False,
    )
    both = settings_for(profile, tmp_path, NOW)
    assert both.extensions == frozenset({"pdf"}) and both.name_words == ("report",) and both.text_words == ("sale",)
    assert both.resume is False
    text = settings_for(profile.with_(mode=SaveMode.TEXT), tmp_path, NOW)
    assert text.text_words == ("sale",) and text.extensions == frozenset() and text.name_words == ()
    assert text.files_dir is None
    files = settings_for(profile.with_(mode=SaveMode.FILES), tmp_path, NOW)
    assert files.text_words == () and files.extensions == frozenset({"pdf"}) and files.text_path is None


def test_a_period_is_counted_when_the_settings_are_made(tmp_path):
    week = settings_for(new_profile("newsroom", period="week"), tmp_path, NOW)
    assert week.since == NOW - timedelta(days=7) and week.until is None
    later = settings_for(new_profile("newsroom", period="week"), tmp_path, NOW + timedelta(hours=5))
    assert later.since == NOW + timedelta(hours=5) - timedelta(days=7)


def test_a_custom_range_is_given_as_whole_days_on_the_clock_of_this_computer(tmp_path):
    profile = new_profile("newsroom", period="custom", period_from="2026-01-03", period_to="2026-01-05")
    settings = settings_for(profile, tmp_path, NOW)
    assert settings.since == datetime(2026, 1, 3).astimezone(timezone.utc)
    assert settings.until == datetime(2026, 1, 6).astimezone(timezone.utc)


def test_a_channel_that_cannot_be_one_is_explained_not_run(tmp_path):
    with pytest.raises(ProfileError, match="channel"):
        settings_for(new_profile("   "), tmp_path, NOW)
    with pytest.raises(ProfileError):
        settings_for(new_profile("a b c d"), tmp_path, NOW)


def test_a_period_that_ends_before_it_starts_is_explained_not_run(tmp_path):
    profile = new_profile("newsroom", period="custom", period_from="2026-02-09", period_to="2026-02-03")
    with pytest.raises(ProfileError, match="ends before it starts"):
        settings_for(profile, tmp_path, NOW)


# --- how an entry reads in the list ---

def test_an_entry_is_described_in_one_line_with_only_what_matters_to_its_mode():
    profile = new_profile(
        "newsroom", file_types=frozenset({"pdf", "mp4"}), name_words=("a", "b", "c"), text_words=("sale",),
    )
    assert describe_profile(profile) == "Text and files · All time · pdf, mp4 · names: a, b +1 · words: sale"
    assert describe_profile(profile.with_(mode=SaveMode.TEXT)) == "Text only · All time · words: sale"
    assert describe_profile(profile.with_(mode=SaveMode.FILES)) == "Files only · All time · pdf, mp4 · names: a, b +1"
    assert describe_profile(new_profile("newsroom", period="week")) == "Text and files · Last 7 days"
    custom = new_profile("newsroom", period="custom", period_from="2026-01-03", period_to="2026-01-09")
    assert describe_profile(custom) == "Text and files · 2026-01-03 to 2026-01-09"
    assert describe_profile(new_profile("newsroom", period="custom")) == "Text and files · … to …"


# --- the file that keeps the list ---

def full_profile(**changes):
    base = {
        "channel": "@newsroom", "mode": SaveMode.FILES, "period": "custom", "period_from": "2026-01-03",
        "period_to": "2026-01-09", "file_types": frozenset({"pdf", "djvu"}), "name_words": ("report", "فاتورة"),
        "text_words": ("sale", "free shipping"), "resume": False, "enabled": False,
    }
    return new_profile(**{**base, **changes})


def test_the_list_is_kept_in_order_with_everything_chosen_for_each_entry(tmp_path):
    store = ChannelStore(tmp_path / "channels.json")
    saved = [full_profile(), new_profile("otherchannel"), full_profile(channel="third", mode=SaveMode.TEXT)]
    store.save(saved)
    assert store.load() == saved
    assert json.loads((tmp_path / "channels.json").read_text(encoding="utf-8"))["version"] == 1
    assert "فاتورة" in (tmp_path / "channels.json").read_text(encoding="utf-8")  # readable, not escaped


def test_without_a_file_there_are_no_channels_and_saving_makes_the_folder(tmp_path):
    store = ChannelStore(tmp_path / "deeper" / "channels.json")
    assert store.load() == []
    store.save([new_profile("newsroom")])
    assert len(store.load()) == 1 and not list((tmp_path / "deeper").glob("*.tmp"))


def test_a_file_that_cannot_be_read_is_set_aside_and_gives_no_channels(tmp_path):
    path = tmp_path / "channels.json"
    for broken in ("{not json", "[1, 2]", '{"channels": 5}', '{"version": 1}', ""):
        path.write_text(broken, encoding="utf-8")
        assert ChannelStore(path).load() == []
        assert not path.exists() and path.with_name("channels.json.broken").exists()
        path.with_name("channels.json.broken").unlink()


def test_an_entry_that_is_not_one_is_left_out_and_the_others_stay(tmp_path):
    good = new_profile("newsroom")
    path = tmp_path / "channels.json"
    entries = [5, "text", {"channel": ""}, {"channel": 7}, {"id": "x"}, json.loads(json.dumps({"channel": "ok"}))]
    path.write_text(json.dumps({"channels": entries}), encoding="utf-8")
    ChannelStore(path).save([good])  # a save over it is fine too
    assert [profile.channel for profile in ChannelStore(path).load()] == ["newsroom"]
    path.write_text(json.dumps({"channels": entries}), encoding="utf-8")
    assert [profile.channel for profile in ChannelStore(path).load()] == ["ok"]


def test_what_is_wrong_inside_an_entry_falls_back_to_its_default(tmp_path):
    path = tmp_path / "channels.json"
    odd = {
        "id": 5, "channel": " news ", "mode": "sideways", "period": "fortnight", "period_from": "soon",
        "period_to": 3, "file_types": "pdf", "name_words": [1, "ok", None], "text_words": {"a": 1},
        "resume": "yes", "enabled": None,
    }
    path.write_text(json.dumps({"channels": [odd]}), encoding="utf-8")
    [profile] = ChannelStore(path).load()
    assert profile.id and profile.id != 5 and profile.channel == "news" and profile.mode is SaveMode.BOTH
    assert profile.period == "all" and profile.period_from == "" and profile.period_to == ""
    assert profile.file_types == frozenset() and profile.name_words == ("ok",) and profile.text_words == ()
    assert profile.resume is True and profile.enabled is True


def test_two_entries_with_one_id_are_one_entry(tmp_path):
    path = tmp_path / "channels.json"
    path.write_text(json.dumps({"channels": [{"id": "a", "channel": "first"}, {"id": "a", "channel": "second"}]}))
    assert [profile.channel for profile in ChannelStore(path).load()] == ["first"]


def test_the_default_place_is_the_data_folder_of_the_user():
    from web.core.paths import data_dir

    assert ChannelStore()._path == data_dir() / "telegram_channels.json"
    assert isinstance(ChannelStore()._path, Path)
    assert ChannelProfile  # the entry type is the one the module exports


def test_a_list_that_could_not_be_written_leaves_the_last_good_one(tmp_path, monkeypatch):
    import web.telegram.channels as channels_module

    store = ChannelStore(tmp_path / "channels.json")
    good = [new_profile("newsroom")]
    store.save(good)

    def fails(path, content, encoding="utf-8"):
        raise OSError("disk full")

    monkeypatch.setattr(channels_module, "write_atomically", fails)
    with pytest.raises(OSError):
        store.save([new_profile("other")])
    monkeypatch.undo()
    assert store.load() == good
    assert [path.name for path in tmp_path.iterdir()] == ["channels.json"]
