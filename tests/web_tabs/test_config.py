# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The saved settings of the Articles and Telegram tabs, kept in the settings file of the whole program."""

import json
import os

import pytest

import settings
from web.config import (
    DEFAULT_HISTORY_LIMIT,
    MAX_HISTORY_LIMIT,
    MIN_HISTORY_LIMIT,
    AppConfig,
    update_saved_config,
)


def write_settings_file(data: dict) -> None:
    """Put *data* in the settings file as a hand edit would."""
    path = settings._config_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False)


def test_without_a_file_the_defaults_apply():
    config = AppConfig.load()
    assert config == AppConfig()
    assert config.respect_robots and config.notify_when_done


def test_saved_settings_come_back():
    AppConfig(output_dir="/tmp/articles", history_limit=25, request_delay_seconds=2.5, notify_when_done=False).save()
    loaded = AppConfig.load()
    assert (loaded.output_dir, loaded.history_limit, loaded.request_delay_seconds) == ("/tmp/articles", 25, 2.5)
    assert loaded.notify_when_done is False


def test_the_settings_share_the_file_of_the_program_under_their_own_keys():
    settings.set("window_width", 900)
    AppConfig(history_limit=25).save()
    saved = settings.load()
    assert saved["window_width"] == 900                        # what belongs to the rest of the program stays
    assert saved["web_history_limit"] == 25
    assert all(key.startswith("web_") or key == "window_width" for key in saved)


def test_saving_these_settings_leaves_the_rest_of_the_program_alone():
    write_settings_file({"ocr_language": "ara", "window_width": 640})
    update_saved_config(notify_when_done=False)
    saved = settings.load()
    assert (saved["ocr_language"], saved["window_width"]) == ("ara", 640)
    assert saved["web_notify_when_done"] is False


def test_arabic_text_is_saved_readably():
    AppConfig(output_dir="/home/محمد/Articles").save()
    with open(settings._config_path(), encoding="utf-8") as file:
        assert "محمد" in file.read()
    assert AppConfig.load().output_dir == "/home/محمد/Articles"


def test_a_field_of_the_wrong_kind_falls_back_to_its_default_and_the_rest_is_kept():
    write_settings_file({"web_history_limit": "many", "web_respect_robots": 1, "web_output_dir": "/x"})
    loaded = AppConfig.load()
    assert loaded.history_limit == AppConfig().history_limit and loaded.respect_robots is True  # a bool refuses an int
    assert loaded.output_dir == "/x"


def test_a_key_that_is_not_a_setting_of_these_tabs_is_ignored():
    write_settings_file({"web_colour": "red", "web_history_limit": 30})
    assert AppConfig.load().history_limit == 30


def test_updating_writes_only_what_changed_so_that_other_changes_survive():
    AppConfig(history_limit=7).save()
    settings.set("web_output_dir", "/changed/elsewhere")      # another window changed this one meanwhile
    update_saved_config(notify_when_done=False)
    loaded = AppConfig.load()
    assert loaded.history_limit == 7 and loaded.notify_when_done is False
    assert loaded.output_dir == "/changed/elsewhere"


def test_updating_a_setting_that_does_not_exist_is_a_bug():
    with pytest.raises(AttributeError):
        update_saved_config(colour="red")


def test_the_engine_is_told_what_the_settings_say():
    scraper = AppConfig(request_delay_seconds=0.5, respect_robots=False, use_browser_fallback=False).scraper_config()
    assert scraper.request_delay_seconds == 0.5
    assert scraper.respect_robots is False and scraper.use_browser_fallback is False


def test_the_history_limit_is_kept_in_its_range():
    assert AppConfig().history_keep == DEFAULT_HISTORY_LIMIT
    assert AppConfig(history_limit=-5).history_keep == MIN_HISTORY_LIMIT
    assert AppConfig(history_limit=10**9).history_keep == MAX_HISTORY_LIMIT


def test_the_file_formats_the_user_added_are_saved():
    assert AppConfig().telegram_extra_types == ""
    AppConfig(telegram_extra_types="djvu,fb3").save()
    assert AppConfig.load().telegram_extra_types == "djvu,fb3"
