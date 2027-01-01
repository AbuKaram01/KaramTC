# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The history of the PDF, Image and Audio/Video tools, and the store all five histories are built on."""

import json
import os

import pytest

from history_store import (
    DEFAULT_HISTORY_LIMIT, MAX_HISTORY_LIMIT, MIN_HISTORY_LIMIT, JsonHistory, LocalEntry, LocalHistory, clamp_limit,
    format_when, job_outcome, local_history_path, new_local_entry,
)
from tools import IMAGE, MEDIA, PDF, TOOLS


def job(source="/books/Book.pdf", outcome="done", summary="12 pages", outputs=("/out/Book.txt",), folder="/out"):
    return new_local_entry(source, folder, tuple(outputs), outcome, summary)


def at(entry, day):
    object.__setattr__(entry, "started_at", f"2026-02-{day:02d}T08:00:00+00:00")
    return entry


def test_every_tool_keeps_its_history_in_a_file_of_its_own(tmp_path):
    paths = {tool: local_history_path(tool, str(tmp_path)) for tool in TOOLS}
    assert len(set(paths.values())) == len(TOOLS)
    assert paths[PDF].name == "pdf.json" and paths[IMAGE].name == "image.json" and paths[MEDIA].name == "media.json"


def test_the_histories_of_two_tools_are_independent(tmp_path):
    pdf, image = LocalHistory(PDF, tmp_path / "pdf.json"), LocalHistory(IMAGE, tmp_path / "image.json")
    pdf.add(job("/books/a.pdf"), 10)
    image.add(job("/pics/a.png"), 10)
    pdf.clear()
    assert pdf.entries() == [] and [e.source for e in image.entries()] == ["/pics/a.png"]


def test_a_job_is_kept_with_its_file_result_and_outcome(tmp_path):
    history = LocalHistory(PDF, tmp_path / "pdf.json")
    entry = job("/كتب/كتاب.pdf", "stopped", "Stopped at page 3 of 9 \u00b7 can be resumed", (), "/كتب")
    history.add(entry, 10)
    [loaded] = history.entries()
    assert loaded == entry and loaded.outputs == () and loaded.outcome == "stopped"
    assert "كتاب" in (tmp_path / "pdf.json").read_text(encoding="utf-8")  # readable, not escaped


def test_newest_first_and_only_the_newest_up_to_the_limit_are_kept(tmp_path):
    history = LocalHistory(MEDIA, tmp_path / "media.json")
    for day in range(1, 6):
        history.add(at(job(f"/a/{day}.mp3"), day), keep=3)
    assert [os.path.basename(e.source) for e in history.entries()] == ["5.mp3", "4.mp3", "3.mp3"]


def test_one_entry_can_be_forgotten_and_all_can_be_cleared(tmp_path):
    history = LocalHistory(PDF, tmp_path / "pdf.json")
    keep, drop = at(job("/a/keep.pdf"), 1), at(job("/a/drop.pdf"), 2)
    history.add(keep, 10)
    history.add(drop, 10)
    history.delete(drop.id)
    assert history.entries() == [keep]
    history.clear()
    assert history.entries() == []


def test_a_file_saved_later_is_added_to_the_entry_and_its_folder_becomes_the_one_to_open(tmp_path):
    history = LocalHistory(IMAGE, tmp_path / "image.json")
    entry = job("/pics/scan.png", summary="40 words", outputs=(), folder="/pics")
    history.add(entry, 10)
    assert history.update(entry.id, lambda found: found.with_output("/docs/scan.txt")) is True
    assert history.update(entry.id, lambda found: found.with_output("/docs/scan.txt")) is True  # the same file twice
    [loaded] = history.entries()
    assert loaded.outputs == ("/docs/scan.txt",) and loaded.output_dir == "/docs"


def test_updating_an_entry_that_is_gone_says_so_and_changes_nothing(tmp_path):
    history = LocalHistory(IMAGE, tmp_path / "image.json")
    history.add(job(), 10)
    assert history.update("nothing", lambda found: found.with_output("/x/y.txt")) is False
    assert history.entries()[0].outputs == ("/out/Book.txt",)


def test_a_damaged_file_is_set_aside_and_gives_an_empty_history(tmp_path):
    path = tmp_path / "pdf.json"
    path.write_text("[oops")
    assert LocalHistory(PDF, path).entries() == []
    assert (tmp_path / "pdf.json.broken").read_text() == "[oops"


def test_entries_that_are_not_valid_are_skipped(tmp_path):
    path = tmp_path / "pdf.json"
    good = job()
    saved = {**good.__dict__, "outputs": list(good.outputs)}
    path.write_text(json.dumps([
        saved, "text", {"id": 1}, {**saved, "source": ""}, {**saved, "outputs": "x"}, {**saved, "outputs": [1]},
        {**saved, "summary": None}, {**saved, "extra": 1},
    ]))
    assert LocalHistory(PDF, path).entries() == [good]


def test_a_long_message_is_cut_so_that_the_history_stays_a_list(tmp_path):
    entry = job(summary="error " * 200)
    assert len(entry.summary) <= 160 and "\n" not in entry.summary


def test_the_file_is_written_whole_and_no_temporary_file_is_left(tmp_path):
    history = LocalHistory(PDF, tmp_path / "pdf.json")
    history.add(job(), 10)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["pdf.json"]


def test_the_folder_of_the_history_is_made_when_the_first_entry_is_added(tmp_path):
    history = LocalHistory(PDF, tmp_path / "deeper" / "history" / "pdf.json")
    history.add(job(), 10)
    assert history.path.is_file()


def test_a_limit_out_of_range_is_brought_back_inside_it():
    assert clamp_limit(0) == MIN_HISTORY_LIMIT and clamp_limit(10**9) == MAX_HISTORY_LIMIT
    assert clamp_limit(DEFAULT_HISTORY_LIMIT) == DEFAULT_HISTORY_LIMIT


def test_how_a_job_ended_is_named_from_the_flags_of_the_worker():
    assert job_outcome(False, None) == "done" and job_outcome(True, None) == "stopped"
    assert job_outcome(True, "boom") == "error"


def test_a_time_that_cannot_be_read_is_shown_as_it_is():
    assert format_when("not a time") == "not a time"
    assert len(format_when("2026-02-01T08:00:00+00:00")) == 16


def test_the_generic_store_works_for_any_entry_with_an_id_and_a_time(tmp_path):
    history = JsonHistory(tmp_path / "x.json", lambda data: LocalEntry(**{**data, "outputs": ()}), lambda e: e.__dict__)
    history.add(job(outputs=()), 5)
    assert len(history.entries()) == 1


@pytest.mark.parametrize("tool", TOOLS)
def test_every_tool_has_a_readable_name(tool):
    from tools import label
    assert label(tool)


def test_a_history_file_that_is_refused_for_a_moment_is_neither_set_aside_nor_written_over(tmp_path, monkeypatch):
    history = LocalHistory("pdf", tmp_path / "pdf.json")
    history.add(new_local_entry("/books/a.pdf", "/out", (), "done", ""), 200)
    path = tmp_path / "pdf.json"
    before = path.read_text(encoding="utf-8")

    def refused(*args, **kwargs):
        raise PermissionError("in use by another program")

    with monkeypatch.context() as refusing:
        refusing.setattr(type(path), "read_text", refused)
        assert history.entries() == []                 # nothing can be read now ...
        history.add(new_local_entry("/books/b.pdf", "/out", (), "done", ""), 200)   # ... and nothing is overwritten
    assert path.read_text(encoding="utf-8") == before
    assert not (tmp_path / "pdf.json.broken").exists()
    assert [entry.source for entry in history.entries()] == ["/books/a.pdf"]
