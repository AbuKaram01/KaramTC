# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The API ID and API hash that Telegram gives each user at https://my.telegram.org, and where they are kept.

They identify the program to Telegram (they are free, and the user's own), so they are not shared with anyone and
are written to a file only the user can read.
"""

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from ..core.paths import config_dir, is_windows

_API_HASH = re.compile(r"[0-9a-fA-F]{32}")


@dataclass(frozen=True)
class Credentials:
    api_id: int
    api_hash: str

    @staticmethod
    def parse(api_id: str, api_hash: str) -> "Credentials":
        """The credentials typed by the user. Raises ValueError, with a message for the user, when they are wrong."""
        api_id, api_hash = api_id.strip(), api_hash.strip()
        if not api_id.isdigit() or int(api_id) <= 0:
            raise ValueError("The API ID is a number, like 1234567.")
        if not _API_HASH.fullmatch(api_hash):
            raise ValueError("The API hash is 32 letters and digits, like the one on my.telegram.org.")
        return Credentials(int(api_id), api_hash.lower())


def credentials_file() -> Path:
    return config_dir() / "telegram.json"


def load_credentials() -> Credentials | None:
    """The saved credentials, or None when there are none (or the file is not usable)."""
    try:
        data = json.loads(credentials_file().read_text(encoding="utf-8"))
        return Credentials.parse(str(data["api_id"]), str(data["api_hash"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def save_credentials(credentials: Credentials) -> None:
    """Write them to a file that only the user can read (it is created that way, never readable first)."""
    path = credentials_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    with os.fdopen(os.open(path, flags, 0o600), "w", encoding="utf-8") as handle:
        json.dump({"api_id": credentials.api_id, "api_hash": credentials.api_hash}, handle)
    make_private(path)


def clear_credentials() -> None:
    credentials_file().unlink(missing_ok=True)


def make_private(path: Path) -> None:
    """Take away every other user's access to ``path`` (Windows keeps a user's files private by itself)."""
    if not is_windows():
        try:
            path.chmod(0o600)
        except OSError:
            pass
