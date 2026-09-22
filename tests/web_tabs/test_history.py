# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The history of the jobs that ended."""

import json

from web.core.history import HistoryStore, TelegramHistoryEntry, new_entry, new_telegram_entry


def entry(*urls: str, saved: int = 1, outcome: str = "done"):
    return new_entry(urls, "/tmp/out", saved, 0, 0, outcome)


def test_a_new_history_is_empty(tmp_path):
    assert HistoryStore(tmp_path / "history.json").entries() == []


def test_entries_come_back_newest_first(tmp_path):
    store = HistoryStore(tmp_path / "history.json")
    first, second = entry("https://a.com/"), entry("https://b.com/")
    object.__setattr__(first, "started_at", "2026-01-01T10:00:00+00:00")
    object.__setattr__(second, "started_at", "2026-01-02T10:00:00+00:00")
    store.add(first, keep=10)
    store.add(second, keep=10)
    assert [e.urls for e in store.entries()] == [("https://b.com/",), ("https://a.com/",)]


def test_only_the_newest_entries_are_kept(tmp_path):
    store = HistoryStore(tmp_path / "history.json")
    for number in range(5):
        item = entry(f"https://site.com/{number}")
        object.__setattr__(item, "started_at", f"2026-01-0{number + 1}T00:00:00+00:00")
        store.add(item, keep=3)
    assert [e.urls for e in store.entries()] == [(f"https://site.com/{n}",) for n in (4, 3, 2)]


def test_one_entry_can_be_deleted_and_all_can_be_cleared(tmp_path):
    store = HistoryStore(tmp_path / "history.json")
    keep, drop = entry("https://keep.com/"), entry("https://drop.com/")
    store.add(keep, keep=10)
    store.add(drop, keep=10)
    store.delete(drop.id)
    assert [e.urls for e in store.entries()] == [("https://keep.com/",)]
    store.clear()
    assert store.entries() == []


def test_a_damaged_file_is_set_aside_and_gives_an_empty_history(tmp_path):
    path = tmp_path / "history.json"
    path.write_text("{not json")
    assert HistoryStore(path).entries() == []
    assert (tmp_path / "history.json.broken").read_text() == "{not json"


def test_entries_that_are_not_valid_are_skipped(tmp_path):
    path = tmp_path / "history.json"
    good = entry("https://ok.com/")
    path.write_text(json.dumps([good.__dict__, {"id": 1}, "nonsense", {**good.__dict__, "saved": "many"}]))
    assert [e.id for e in HistoryStore(path).entries()] == [good.id]


def test_arabic_urls_and_folders_survive(tmp_path):
    store = HistoryStore(tmp_path / "history.json")
    store.add(new_entry(("https://موقع.مصر/مقال",), "/home/محمد/Articles", 1, 0, 0, "done"), keep=5)
    assert store.entries()[0].output_dir == "/home/محمد/Articles"
    assert store.entries()[0].urls == ("https://موقع.مصر/مقال",)


def test_a_job_of_several_links_keeps_them_in_the_order_they_were_added(tmp_path):
    store = HistoryStore(tmp_path / "history.json")
    store.add(entry("https://c.com/1", "https://a.com/2", "https://b.com/3"), keep=5)
    assert store.entries()[0].urls == ("https://c.com/1", "https://a.com/2", "https://b.com/3")
    assert json.loads((tmp_path / "history.json").read_text())[0]["urls"] == [
        "https://c.com/1", "https://a.com/2", "https://b.com/3",
    ]


def test_an_entry_saved_before_only_articles_were_taken_is_read_as_a_job_of_its_one_link(tmp_path):
    path = tmp_path / "history.json"
    old = {
        "id": "abc123", "started_at": "2026-01-01T10:00:00+00:00", "url": "https://site.com/news/", "kind": "section",
        "output_dir": "/x", "saved": 4, "skipped": 1, "failed": 0, "outcome": "done",
    }
    path.write_text(json.dumps([old]))
    [loaded] = HistoryStore(path).entries()
    assert loaded.urls == ("https://site.com/news/",) and (loaded.saved, loaded.skipped) == (4, 1)
    assert not hasattr(loaded, "kind")


def test_entries_without_a_usable_list_of_links_are_skipped(tmp_path):
    path = tmp_path / "history.json"
    good = entry("https://ok.com/")
    path.write_text(json.dumps([
        good.__dict__, {**good.__dict__, "urls": []}, {**good.__dict__, "urls": "https://x.com/"},
        {**good.__dict__, "urls": ["https://x.com/", 5]},
    ]))
    assert [e.id for e in HistoryStore(path).entries()] == [good.id]


# --- the runs of Telegram channels in the same history ---

def channel_entry(channel="@news_channel", outcome="done", counts=(10, 4, 3, 1, 0), **settings):
    return new_telegram_entry(channel, "/tmp/out/news_channel", outcome, counts, {"mode": "both", **settings})


def at(entry, moment):
    object.__setattr__(entry, "started_at", f"2026-01-{moment:02d}T10:00:00+00:00")
    return entry


def test_the_run_of_a_channel_is_kept_with_what_was_counted_and_how_it_was_set_up(tmp_path):
    store = HistoryStore(tmp_path / "history.json")
    entry = channel_entry(
        "@أخبار_القناة", "stopped", (10, 4, 3, 1, 2), period="week", file_types=["pdf", "mp4"], text_words=["خصم"],
    )
    store.add(entry, keep=10)
    [loaded] = store.entries()
    assert isinstance(loaded, TelegramHistoryEntry) and loaded == entry
    assert (loaded.messages, loaded.texts, loaded.files, loaded.skipped, loaded.failed) == (10, 4, 3, 1, 2)
    assert loaded.settings == {"mode": "both", "period": "week", "file_types": ["pdf", "mp4"], "text_words": ["خصم"]}
    assert "خصم" in (tmp_path / "history.json").read_text(encoding="utf-8")  # readable, not escaped


def test_the_file_tells_a_channel_from_a_job_of_articles_and_the_old_entries_do_not_change(tmp_path):
    store = HistoryStore(tmp_path / "history.json")
    store.add(entry("https://a.com/"), keep=10)
    store.add(channel_entry(), keep=10)
    saved = json.loads((tmp_path / "history.json").read_text(encoding="utf-8"))
    assert [item.get("kind") for item in saved] == ["telegram", None]  # an article job has no kind, as ever
    assert "urls" in saved[1] and "channel" in saved[0]


def test_articles_and_channels_share_one_list_newest_first_and_one_limit(tmp_path):
    store = HistoryStore(tmp_path / "history.json")
    items = [
        at(entry("https://a.com/1"), 1), at(channel_entry("@first_channel"), 2), at(entry("https://a.com/3"), 3),
        at(channel_entry("@second_channel"), 4),
    ]
    for item in items:
        store.add(item, keep=3)
    kept = store.entries()
    names = [getattr(e, "channel", None) or e.urls[0] for e in kept]
    assert names == ["@second_channel", "https://a.com/3", "@first_channel"]


def test_a_channel_can_be_forgotten_and_the_history_cleared_with_both_kinds_in_it(tmp_path):
    store = HistoryStore(tmp_path / "history.json")
    keep, drop = at(entry("https://keep.com/"), 1), at(channel_entry(), 2)
    store.add(keep, 10)
    store.add(drop, 10)
    store.delete(drop.id)
    assert store.entries() == [keep]
    store.add(channel_entry("@other_channel"), 10)
    store.clear()
    assert store.entries() == []


def test_a_history_from_before_telegram_was_recorded_is_still_read_and_goes_on_growing(tmp_path):
    path = tmp_path / "history.json"
    old = entry("https://a.com/1")
    path.write_text(json.dumps([{**old.__dict__, "urls": list(old.urls)}]), encoding="utf-8")
    store = HistoryStore(path)
    assert store.entries() == [old]
    store.add(channel_entry(), 10)
    assert len(store.entries()) == 2


def test_channel_entries_that_are_not_valid_are_skipped_and_the_others_stay(tmp_path):
    good = channel_entry()
    path = tmp_path / "history.json"
    saved = {"kind": "telegram", **good.__dict__}
    broken = [
        {**saved, "channel": ""}, {**saved, "channel": 5}, {**saved, "files": True}, {**saved, "texts": "3"},
        {**saved, "settings": "both"}, {**saved, "unknown": 1}, {k: v for k, v in saved.items() if k != "id"},
        {**saved, "kind": "something else"},
    ]
    path.write_text(json.dumps([saved, *broken]), encoding="utf-8")
    assert HistoryStore(path).entries() == [good]

