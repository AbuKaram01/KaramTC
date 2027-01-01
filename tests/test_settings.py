# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The settings store: round trips, type checks, damaged files and a settings folder that cannot be written."""

import json

import pytest

import settings


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "_config_dir", lambda: str(tmp_path / "cfg"))
    settings._unsaved.clear()
    yield tmp_path / "cfg" / settings.SETTINGS_FILE_NAME
    settings._unsaved.clear()


def test_values_round_trip_and_can_be_removed():
    assert settings.get("missing", 5) == 5
    settings.set("a", 7)
    assert settings.get("a", 0) == 7
    settings.remove("a")
    assert settings.get("a", 0) == 0


def test_a_stored_value_of_the_wrong_type_falls_back_to_the_default(isolated_settings):
    settings.set("seed", 1)
    isolated_settings.write_text(json.dumps({"n": "text", "flag": 1, "ratio": 2, "whole": 3.0, "items": {}}))
    assert settings.get("n", 10) == 10
    assert settings.get("flag", False) is False          # an int is not a bool
    assert settings.get("ratio", 0.5) == 2.0
    assert settings.get("whole", 0) == 3
    assert settings.get("items", []) == []


def test_a_damaged_file_is_set_aside_not_destroyed(isolated_settings):
    settings.set("seed", 1)
    isolated_settings.write_text("{not json")
    assert settings.load() == {}
    assert isolated_settings.with_name(isolated_settings.name + ".corrupt").exists()


def test_unwritable_settings_still_apply_for_the_session(tmp_path, monkeypatch):
    blocker = tmp_path / "blocker"
    blocker.write_text("a file, not a folder")
    monkeypatch.setattr(settings, "_config_dir", lambda: str(blocker / "sub"))
    settings.set("k", "v")
    assert settings.get("k", "") == "v"


def test_a_read_that_is_refused_never_sets_a_good_file_aside(isolated_settings, monkeypatch):
    """On Windows a read that meets the moment of a replacement is refused; the file is fine and must stay."""
    settings.set("seed", 1)
    real_open = open

    def refused(*args, **kwargs):
        raise PermissionError("in use by another process")

    with monkeypatch.context() as refusing:
        refusing.setattr(settings, "open", refused, raising=False)
        assert settings.load() == {}                  # nothing could be read, so nothing is claimed
    assert not isolated_settings.with_name(isolated_settings.name + ".corrupt").exists()
    assert json.loads(real_open(isolated_settings, encoding="utf-8").read()) == {"seed": 1}
    assert settings.get("seed", 0) == 1


def test_a_read_that_is_refused_for_a_moment_is_tried_again_where_that_happens(isolated_settings, monkeypatch):
    settings.set("seed", 7)
    real_open, refusals = open, []

    def refused_twice(*args, **kwargs):
        if len(refusals) < 2:
            refusals.append(1)
            raise PermissionError("in use by another process")
        return real_open(*args, **kwargs)

    monkeypatch.setattr(settings, "open", refused_twice, raising=False)
    monkeypatch.setattr(settings, "_retries_reads", lambda: True)
    monkeypatch.setattr(settings, "_READ_WAIT", 0)
    assert settings.get("seed", 0) == 7
    assert len(refusals) == 2


def test_a_reader_never_meets_the_file_in_the_middle_of_its_replacement(isolated_settings):
    import threading

    settings.set("seed", 0)
    stop, misses = threading.Event(), []

    def reader():
        while not stop.is_set():
            if settings.load().get("seed") != 0:
                misses.append(1)

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    for number in range(80):
        settings.set(f"key{number}", number)
    stop.set()
    thread.join(5)
    assert misses == []
    assert not isolated_settings.with_name(isolated_settings.name + ".corrupt").exists()
