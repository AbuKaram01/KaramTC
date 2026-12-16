# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Where an archive of a channel goes inside the folder the user chose: one folder per channel."""

from pathlib import Path

from .channel import parse_channel
from .models import SaveMode
from .naming import clean_file_name

TEXT_FILE_NAME = "messages.txt"
FILES_FOLDER_NAME = "files"


def channel_folder_name(channel: str) -> str:
    """The name of the channel's folder: its username, or ``channel_<number>`` for a channel known by its number.

    Raises ``ChannelError`` when ``channel`` cannot be a channel.
    """
    reference = parse_channel(channel)
    if isinstance(reference, str):
        return clean_file_name(reference, fallback="channel")
    return f"channel_{str(abs(reference)).removeprefix('100')}"


def output_paths(base: Path, channel: str, mode: SaveMode) -> tuple[Path | None, Path | None]:
    """``(the text file, the folder of files)`` for the channel; None for what the mode does not save."""
    folder = base / channel_folder_name(channel)
    text = folder / TEXT_FILE_NAME if mode.saves_text else None
    files = folder / FILES_FOLDER_NAME if mode.saves_files else None
    return text, files
