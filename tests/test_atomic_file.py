# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Writing a file so that a power cut leaves the old one or the whole new one, and the notes of jobs in progress."""
import threading

import pytest

import atomic_file
import pending
from atomic_file import remove_leftover_temporaries, replace_file, write_atomically


def test_a_file_is_written_whole_and_nothing_else_is_left_in_the_folder(tmp_path):
    target = tmp_path / "out" / "data.json"        # the folder does not exist yet
    write_atomically(target, '{"a": "\u0639\u0631\u0628\u064a"}')
    assert target.read_text(encoding="utf-8") == '{"a": "\u0639\u0631\u0628\u064a"}'
    assert [path.name for path in target.parent.iterdir()] == ["data.json"]


def test_bytes_are_written_as_they_are(tmp_path):
    write_atomically(tmp_path / "a.pdf", b"%PDF-1.7\n\x00\xff")
    assert (tmp_path / "a.pdf").read_bytes() == b"%PDF-1.7\n\x00\xff"


def test_a_new_content_replaces_the_old_one(tmp_path):
    target = tmp_path / "a.txt"
    write_atomically(target, "first")
    write_atomically(target, "second")
    assert target.read_text(encoding="utf-8") == "second"


def test_a_write_that_fails_leaves_the_old_file_untouched_and_no_temporary_file(tmp_path, monkeypatch):
    target = tmp_path / "a.txt"
    write_atomically(target, "old")

    def fails(source, destination):
        raise OSError("disk went away")

    monkeypatch.setattr(atomic_file, "replace_file", fails)
    with pytest.raises(OSError):
        write_atomically(target, "new")
    assert target.read_text(encoding="utf-8") == "old"
    assert [path.name for path in tmp_path.iterdir()] == ["a.txt"]


def test_content_that_cannot_be_encoded_leaves_the_old_file_untouched(tmp_path):
    target = tmp_path / "a.txt"
    write_atomically(target, "old")
    with pytest.raises(UnicodeEncodeError):
        write_atomically(target, "\ud800 lone surrogate")
    assert target.read_text(encoding="utf-8") == "old"


def test_threads_writing_the_same_file_never_share_a_temporary_file(tmp_path):
    target = tmp_path / "shared.txt"
    errors = []

    def writer(number):
        try:
            for _ in range(15):
                write_atomically(target, str(number) * 500)
        except BaseException as error:  # noqa: BLE001 - the test reports it
            errors.append(error)

    threads = [threading.Thread(target=writer, args=(number,)) for number in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert errors == []
    content = target.read_text(encoding="utf-8")
    assert len(content) == 500 and len(set(content)) == 1          # one writer's whole content, never a mix
    assert [path.name for path in tmp_path.iterdir()] == ["shared.txt"]


def test_the_temporaries_that_a_cut_write_left_behind_are_removed_and_nothing_else(tmp_path):
    target = tmp_path / "a.md"
    for name in ("a.md.123.456.tmp", "a.md.9.9.tmp", "b.md.1.1.tmp", "a.md", "a.md.bak"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    remove_leftover_temporaries(target)
    assert sorted(path.name for path in tmp_path.iterdir()) == ["a.md", "a.md.bak", "b.md.1.1.tmp"]


def test_a_name_with_wildcard_characters_only_matches_itself(tmp_path):
    for name in ("[a].md", "[a].md.5.5.tmp", "a.md.1.1.tmp"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    remove_leftover_temporaries(tmp_path / "[a].md")
    assert sorted(path.name for path in tmp_path.iterdir()) == ["[a].md", "a.md.1.1.tmp"]


def test_a_replacement_that_windows_refuses_for_a_moment_is_tried_again(tmp_path, monkeypatch):
    source, target = tmp_path / "source", tmp_path / "target"
    source.write_text("new", encoding="utf-8")
    real, refusals = atomic_file.os.replace, []

    def refused_twice(first, second):
        if len(refusals) < 2:
            refusals.append(1)
            raise PermissionError("in use")
        return real(first, second)

    monkeypatch.setattr(atomic_file.os, "replace", refused_twice)
    monkeypatch.setattr(atomic_file, "_retries_replacement", lambda: True)
    monkeypatch.setattr(atomic_file, "_REPLACE_WAIT", 0)
    replace_file(source, target)
    assert target.read_text(encoding="utf-8") == "new" and len(refusals) == 2


def test_a_replacement_that_is_always_refused_is_reported_in_the_end(tmp_path, monkeypatch):
    (tmp_path / "source").write_text("new", encoding="utf-8")

    def refused(first, second):
        raise PermissionError("in use")

    monkeypatch.setattr(atomic_file.os, "replace", refused)
    monkeypatch.setattr(atomic_file, "_retries_replacement", lambda: True)
    monkeypatch.setattr(atomic_file, "_REPLACE_WAIT", 0)
    with pytest.raises(PermissionError):
        replace_file(tmp_path / "source", tmp_path / "target")


def test_where_a_refusal_is_final_it_is_not_tried_again(tmp_path, monkeypatch):
    calls = []

    def refused(first, second):
        calls.append(1)
        raise PermissionError("read-only")

    monkeypatch.setattr(atomic_file.os, "replace", refused)
    monkeypatch.setattr(atomic_file, "_retries_replacement", lambda: False)
    with pytest.raises(PermissionError):
        replace_file(tmp_path / "source", tmp_path / "target")
    assert len(calls) == 1


# --- The notes of jobs in progress ---

def test_a_job_that_was_never_ended_is_found_again_at_the_next_start():
    pending.begin("pdf", {"pdf": "/books/a.pdf", "output_dir": "/out"})
    assert pending.interrupted("pdf") == {"pdf": "/books/a.pdf", "output_dir": "/out"}


def test_a_job_that_ended_leaves_no_note():
    pending.begin("media", {"media": "/a.mp3"})
    pending.finish("media")
    assert pending.interrupted("media") is None
    pending.finish("media")                         # ending it again is harmless


def test_every_tool_has_a_note_of_its_own():
    pending.begin("pdf", {"n": 1})
    pending.begin("articles", {"n": 2})
    pending.finish("pdf")
    assert pending.interrupted("pdf") is None and pending.interrupted("articles") == {"n": 2}


def test_a_note_in_arabic_keeps_its_letters():
    pending.begin("articles", {"urls": ["https://example.com/\u0645\u0642\u0627\u0644"], "output_dir": "/\u0645\u062c\u0644\u062f"})
    assert pending.interrupted("articles")["output_dir"] == "/\u0645\u062c\u0644\u062f"


@pytest.mark.parametrize("content", ["{not json", "[]", '"text"', '{"tool": "pdf"}', '{"tool": "pdf", "job": 3}',
                                     '{"tool": "media", "job": {"a": 1}}'])
def test_a_note_that_is_damaged_or_belongs_to_another_tool_counts_as_none_and_is_taken_away(content):
    from config import pending_dir
    from pathlib import Path
    folder = Path(pending_dir())
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "pdf.json").write_text(content, encoding="utf-8")
    assert pending.interrupted("pdf") is None
    assert not (folder / "pdf.json").exists()


def test_a_note_that_cannot_be_written_does_not_stop_the_job(tmp_path, monkeypatch):
    blocker = tmp_path / "blocker"
    blocker.write_text("a file, not a folder", encoding="utf-8")
    monkeypatch.setenv("XDG_DATA_HOME", str(blocker))
    pending.begin("pdf", {"a": 1})                  # no error
    assert pending.interrupted("pdf") is None
    pending.finish("pdf")


def test_a_note_that_cannot_be_serialised_does_not_stop_the_job():
    pending.begin("pdf", {"a": object()})           # no error
    assert pending.interrupted("pdf") is None


def test_every_note_can_be_forgotten_at_once():
    pending.begin("pdf", {"a": 1})
    pending.begin("media", {"a": 1})
    pending.forget_all()
    assert pending.interrupted("pdf") is None and pending.interrupted("media") is None


def test_a_process_killed_in_the_middle_of_writing_leaves_a_whole_file(tmp_path):
    """The real thing: a program is killed with no warning while it rewrites a file again and again."""
    import json
    import os
    import subprocess
    import sys
    import time
    from pathlib import Path

    source = Path(atomic_file.__file__).parent
    target = tmp_path / "data.json"
    script = (
        "import json, sys\n"
        f"sys.path.insert(0, {str(source)!r})\n"
        "from atomic_file import write_atomically\n"
        f"target = {str(target)!r}\n"
        "number = 0\n"
        "print('ready', flush=True)\n"
        "while True:\n"
        "    number += 1\n"
        "    write_atomically(target, json.dumps({'number': number, 'padding': 'x' * 200000}))\n"
    )
    process = subprocess.Popen([sys.executable, "-I", "-c", script], stdout=subprocess.PIPE, text=True)
    try:
        assert process.stdout.readline().strip() == "ready"
        deadline = time.monotonic() + 5
        while not target.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        time.sleep(0.3)
    finally:
        process.kill()                              # no chance to clean up, as in a power cut
        process.wait(10)
        process.stdout.close()
    content = json.loads(target.read_text(encoding="utf-8"))
    assert content["number"] >= 1 and len(content["padding"]) == 200000
    leftovers = [path.name for path in tmp_path.iterdir() if path.name != "data.json"]
    assert all(name.startswith("data.json.") and name.endswith(".tmp") for name in leftovers)
    remove_leftover_temporaries(target)
    assert [path.name for path in tmp_path.iterdir()] == ["data.json"]
    assert os.path.getsize(target) > 200000
