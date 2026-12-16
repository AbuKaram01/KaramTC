# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Where an archive of a channel goes inside the folder the user chose."""

from pathlib import Path

import pytest

from web.telegram.channel import ChannelError
from web.telegram.layout import channel_folder_name, output_paths
from web.telegram.models import SaveMode


@pytest.mark.parametrize(
    ("typed", "folder"),
    [
        ("@news_channel", "news_channel"),
        ("https://t.me/News_Channel/12", "News_Channel"),
        ("-1001234567890", "channel_1234567890"),
        ("https://t.me/c/1234567890/5", "channel_1234567890"),
        ("1234567890", "channel_1234567890"),
    ],
)
def test_each_channel_gets_a_folder_named_after_it(typed, folder):
    assert channel_folder_name(typed) == folder


def test_what_is_not_a_channel_has_no_folder():
    with pytest.raises(ChannelError):
        channel_folder_name("not a channel!")


@pytest.mark.parametrize(
    ("mode", "text", "files"),
    [
        (SaveMode.BOTH, True, True),
        (SaveMode.TEXT, True, False),
        (SaveMode.FILES, False, True),
    ],
)
def test_the_text_file_and_the_files_folder_are_inside_the_channels_folder(mode, text, files):
    base = Path("archives")
    text_path, files_dir = output_paths(base, "@news_channel", mode)
    assert text_path == (base / "news_channel" / "messages.txt" if text else None)
    assert files_dir == (base / "news_channel" / "files" if files else None)
