# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The history of the Articles tool and the history of the Telegram tool, and the move from the one history of
earlier versions to one for each."""

import json

from web.core.history import (
    ArticleHistory, TelegramHistory, TelegramHistoryEntry, migrate_legacy_history, new_entry, new_telegram_entry,
)


def entry(*urls: str, saved: int = 1, outcome: str = "done"):
    return new_entry(urls, "/tmp/out", saved, 0, 0, outcome)


def test_a_new_history_is_empty(tmp_path):
    assert ArticleHistory(tmp_path / "history.json").entries() == []


def test_entries_come_back_newest_first(tmp_path):
    store = ArticleHistory(tmp_path / "history.json")
    first, second = entry("https://a.com/"), entry("https://b.com/")
    object.__setattr__(first, "started_at", "2026-01-01T10:00:00+00:00")
    object.__setattr__(second, "started_at", "2026-01-02T10:00:00+00:00")
    store.add(first, keep=10)
    store.add(second, keep=10)
    assert [e.urls for e in store.entries()] == [("https://b.com/",), ("https://a.com/",)]


def test_only_the_newest_entries_are_kept(tmp_path):
    store = ArticleHistory(tmp_path / "history.json")
    for number in range(5):
        item = entry(f"https://site.com/{number}")
        object.__setattr__(item, "started_at", f"2026-01-0{number + 1}T00:00:00+00:00")
        store.add(item, keep=3)
    assert [e.urls for e in store.entries()] == [(f"https://site.com/{n}",) for n in (4, 3, 2)]


def test_one_entry_can_be_deleted_and_all_can_be_cleared(tmp_path):
    store = ArticleHistory(tmp_path / "history.json")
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
    assert ArticleHistory(path).entries() == []
    assert (tmp_path / "history.json.broken").read_text() == "{not json"


def test_entries_that_are_not_valid_are_skipped(tmp_path):
    path = tmp_path / "history.json"
    good = entry("https://ok.com/")
    path.write_text(json.dumps([good.__dict__, {"id": 1}, "nonsense", {**good.__dict__, "saved": "many"}]))
    assert [e.id for e in ArticleHistory(path).entries()] == [good.id]


def test_arabic_urls_and_folders_survive(tmp_path):
    store = ArticleHistory(tmp_path / "history.json")
    store.add(new_entry(("https://موقع.مصر/مقال",), "/home/محمد/Articles", 1, 0, 0, "done"), keep=5)
    assert store.entries()[0].output_dir == "/home/محمد/Articles"
    assert store.entries()[0].urls == ("https://موقع.مصر/مقال",)


def test_a_job_of_several_links_keeps_them_in_the_order_they_were_added(tmp_path):
    store = ArticleHistory(tmp_path / "history.json")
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
    [loaded] = ArticleHistory(path).entries()
    assert loaded.urls == ("https://site.com/news/",) and (loaded.saved, loaded.skipped) == (4, 1)
    assert not hasattr(loaded, "kind")


def test_entries_without_a_usable_list_of_links_are_skipped(tmp_path):
    path = tmp_path / "history.json"
    good = entry("https://ok.com/")
    path.write_text(json.dumps([
        good.__dict__, {**good.__dict__, "urls": []}, {**good.__dict__, "urls": "https://x.com/"},
        {**good.__dict__, "urls": ["https://x.com/", 5]},
    ]))
    assert [e.id for e in ArticleHistory(path).entries()] == [good.id]


# --- the runs of Telegram channels: a history of their own ---

def channel_entry(channel="@news_channel", outcome="done", counts=(10, 4, 3, 1, 0), **settings):
    return new_telegram_entry(channel, "/tmp/out/news_channel", outcome, counts, {"mode": "both", **settings})


def at(entry, moment):
    object.__setattr__(entry, "started_at", f"2026-01-{moment:02d}T10:00:00+00:00")
    return entry


def test_the_run_of_a_channel_is_kept_with_what_was_counted_and_how_it_was_set_up(tmp_path):
    store = TelegramHistory(tmp_path / "telegram.json")
    entry = channel_entry(
        "@أخبار_القناة", "stopped", (10, 4, 3, 1, 2), period="week", file_types=["pdf", "mp4"], text_words=["خصم"],
    )
    store.add(entry, keep=10)
    [loaded] = store.entries()
    assert isinstance(loaded, TelegramHistoryEntry) and loaded == entry
    assert (loaded.messages, loaded.texts, loaded.files, loaded.skipped, loaded.failed) == (10, 4, 3, 1, 2)
    assert loaded.settings == {"mode": "both", "period": "week", "file_types": ["pdf", "mp4"], "text_words": ["خصم"]}
    assert "خصم" in (tmp_path / "telegram.json").read_text(encoding="utf-8")  # readable, not escaped


def test_the_telegram_file_holds_channels_only(tmp_path):
    store = TelegramHistory(tmp_path / "telegram.json")
    store.add(channel_entry(), keep=10)
    [saved] = json.loads((tmp_path / "telegram.json").read_text(encoding="utf-8"))
    assert "channel" in saved and "urls" not in saved and "kind" not in saved


def test_the_two_tools_never_see_each_others_entries(tmp_path):
    articles = ArticleHistory(tmp_path / "articles.json")
    telegram = TelegramHistory(tmp_path / "telegram.json")
    articles.add(entry("https://a.com/"), keep=10)
    telegram.add(channel_entry(), keep=10)
    assert [e.urls for e in articles.entries()] == [("https://a.com/",)]
    assert [e.channel for e in telegram.entries()] == ["@news_channel"]
    telegram.clear()  # clearing one leaves the other alone
    assert len(articles.entries()) == 1 and telegram.entries() == []


def test_a_channel_entry_found_in_the_articles_file_is_skipped_and_the_other_way_round(tmp_path):
    job, run = entry("https://a.com/"), channel_entry()
    (tmp_path / "articles.json").write_text(json.dumps([job.__dict__ | {"urls": list(job.urls)}, run.__dict__]))
    (tmp_path / "telegram.json").write_text(json.dumps([run.__dict__, job.__dict__ | {"urls": list(job.urls)}]))
    assert [e.id for e in ArticleHistory(tmp_path / "articles.json").entries()] == [job.id]
    assert [e.id for e in TelegramHistory(tmp_path / "telegram.json").entries()] == [run.id]


def test_the_newest_channel_runs_are_kept_up_to_the_limit(tmp_path):
    store = TelegramHistory(tmp_path / "telegram.json")
    for moment, name in enumerate(("@first_channel", "@second_channel", "@third_channel", "@fourth_channel"), 1):
        store.add(at(channel_entry(name), moment), keep=3)
    assert [e.channel for e in store.entries()] == ["@fourth_channel", "@third_channel", "@second_channel"]


def test_a_channel_can_be_forgotten_and_the_history_cleared(tmp_path):
    store = TelegramHistory(tmp_path / "telegram.json")
    keep, drop = at(channel_entry("@keep_channel"), 1), at(channel_entry("@drop_channel"), 2)
    store.add(keep, 10)
    store.add(drop, 10)
    store.delete(drop.id)
    assert store.entries() == [keep]
    store.clear()
    assert store.entries() == []


def test_channel_entries_that_are_not_valid_are_skipped_and_the_others_stay(tmp_path):
    good = channel_entry()
    path = tmp_path / "telegram.json"
    saved = {"kind": "telegram", **good.__dict__}
    broken = [
        {**saved, "channel": ""}, {**saved, "channel": 5}, {**saved, "files": True}, {**saved, "texts": "3"},
        {**saved, "settings": "both"}, {**saved, "unknown": 1}, {k: v for k, v in saved.items() if k != "id"},
        {**saved, "kind": "something else"},
    ]
    path.write_text(json.dumps([saved, *broken]), encoding="utf-8")
    assert TelegramHistory(path).entries() == [good]  # the "kind" of the old single file is still accepted


# --- the one history of earlier versions, split between the two tools ---

def write_legacy(folder, *items):
    (folder / "history.json").write_text(json.dumps(list(items)), encoding="utf-8")


def test_the_old_history_is_split_between_articles_and_telegram_without_losing_anything(tmp_path):
    job, run = at(entry("https://a.com/1", "https://a.com/2"), 3), at(channel_entry("@old_channel"), 4)
    write_legacy(tmp_path, {"kind": "telegram", **run.__dict__}, {**job.__dict__, "urls": list(job.urls)})
    assert migrate_legacy_history(tmp_path) is True
    assert ArticleHistory(tmp_path / "history" / "articles.json").entries() == [job]
    assert TelegramHistory(tmp_path / "history" / "telegram.json").entries() == [run]
    assert not (tmp_path / "history.json").exists()
    assert (tmp_path / "history.json.migrated").is_file()  # kept, in case something went wrong


def test_the_move_happens_once_and_keeps_what_the_new_files_already_hold(tmp_path):
    job = entry("https://a.com/1")
    write_legacy(tmp_path, {**job.__dict__, "urls": list(job.urls)})
    newer = entry("https://a.com/new")
    articles = ArticleHistory(tmp_path / "history" / "articles.json")
    articles.add(newer, 10)
    migrate_legacy_history(tmp_path)
    assert {e.id for e in articles.entries()} == {job.id, newer.id}
    assert migrate_legacy_history(tmp_path) is False  # nothing left to move
    assert len(articles.entries()) == 2


def test_an_old_entry_that_is_already_in_the_new_file_is_not_added_twice(tmp_path):
    job = entry("https://a.com/1")
    articles = ArticleHistory(tmp_path / "history" / "articles.json")
    articles.add(job, 10)
    write_legacy(tmp_path, {**job.__dict__, "urls": list(job.urls)})
    migrate_legacy_history(tmp_path)
    assert articles.entries() == [job]


def test_an_old_entry_of_the_single_url_form_moves_as_a_job_of_its_one_link(tmp_path):
    old = {
        "id": "abc123", "started_at": "2026-01-01T10:00:00+00:00", "url": "https://site.com/news/", "kind": "section",
        "output_dir": "/x", "saved": 4, "skipped": 1, "failed": 0, "outcome": "done",
    }
    write_legacy(tmp_path, old)
    migrate_legacy_history(tmp_path)
    [loaded] = ArticleHistory(tmp_path / "history" / "articles.json").entries()
    assert loaded.urls == ("https://site.com/news/",)


def test_a_damaged_old_history_is_set_aside_and_nothing_is_made_up(tmp_path):
    (tmp_path / "history.json").write_text("{not json")
    assert migrate_legacy_history(tmp_path) is True
    assert (tmp_path / "history.json.broken").read_text() == "{not json"
    assert not (tmp_path / "history").exists()


def test_with_no_old_history_there_is_nothing_to_move(tmp_path):
    assert migrate_legacy_history(tmp_path) is False
