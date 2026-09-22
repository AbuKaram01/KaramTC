# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Telegram client and where its session lives.

The session file is what keeps the user signed in, and it gives full access to their account: it lives in the
program's data folder, readable only by the user, and is removed when the user signs out.
"""

from pathlib import Path

from telethon import TelegramClient

from ..core.paths import data_dir
from .credentials import Credentials, make_private


def telegram_dir() -> Path:
    return data_dir() / "telegram"


def state_dir() -> Path:
    """Where the progress of each channel's archive is remembered."""
    return telegram_dir() / "channels"


def session_files() -> list[Path]:
    """The files of the session (the library adds ``.session`` to the name, and SQLite may leave a journal)."""
    base = telegram_dir() / "session"
    return [base.with_name("session.session"), base.with_name("session.session-journal")]


def has_session() -> bool:
    return session_files()[0].is_file()


def new_client(credentials: Credentials) -> TelegramClient:
    """A client that is not connected yet. Use it as ``async with``, from the thread that runs its event loop."""
    telegram_dir().mkdir(parents=True, exist_ok=True)
    return TelegramClient(str(telegram_dir() / "session"), credentials.api_id, credentials.api_hash)


def secure_session() -> None:
    """Make the session file private. Call it after signing in, when the library has written it."""
    for path in session_files():
        if path.exists():
            make_private(path)


def delete_session() -> None:
    for path in session_files():
        path.unlink(missing_ok=True)
