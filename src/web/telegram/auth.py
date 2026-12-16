# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Signing in to Telegram, and out: the steps a window walks the user through.

Telegram signs a user in with a code it sends to their Telegram app, and then, only when the account has two-step
verification, with the account's password. Every step is a coroutine, so each can fail on its own and be asked
again (a mistyped code, for example) without starting over.
"""

import re
from dataclasses import dataclass

from telethon import errors

from .client import delete_session, secure_session


@dataclass(frozen=True)
class Account:
    name: str  # what to call the user: their name, else their username, else their number
    detail: str  # their @username or +number, whichever there is


def describe_account(user) -> Account:
    """The ``Account`` of a Telegram user object."""
    name = " ".join(part for part in (user.first_name, user.last_name) if part)
    username = f"@{user.username}" if getattr(user, "username", None) else ""
    phone = f"+{user.phone}" if getattr(user, "phone", None) else ""
    return Account(name or username.lstrip("@") or phone or "Telegram user", username or phone)


def clean_phone(text: str) -> str:
    """The number as Telegram wants it: spaces, dashes and brackets taken out (the + stays)."""
    return re.sub(r"[\s\-().]", "", text)


class SignIn:
    """Signing in, one step at a time. One object goes through all the steps, because it keeps the connection."""

    def __init__(self, client):
        self._client = client
        self._phone = ""
        self._code_hash = ""

    async def send_code(self, phone: str) -> None:
        """Connect, and have Telegram send a code to the account's Telegram app (or by SMS)."""
        phone = clean_phone(phone)
        await self._client.connect()
        sent = await self._client.send_code_request(phone)
        self._phone, self._code_hash = phone, sent.phone_code_hash

    async def enter_code(self, code: str) -> bool:
        """Sign in with the code. True when it is done; False when the account's password is needed next."""
        try:
            await self._client.sign_in(self._phone, code.strip().replace(" ", ""), phone_code_hash=self._code_hash)
        except errors.SessionPasswordNeededError:
            return False
        secure_session()
        return True

    async def enter_password(self, password: str) -> None:
        await self._client.sign_in(password=password)
        secure_session()

    async def account(self) -> Account:
        return describe_account(await self._client.get_me())

    async def close(self) -> None:
        await self._client.disconnect()


async def current_account(client) -> Account | None:
    """Who is signed in with the saved session, or None when nobody is. Connects and disconnects by itself."""
    await client.connect()
    try:
        if not await client.is_user_authorized():
            return None
        return describe_account(await client.get_me())
    finally:
        await client.disconnect()


async def sign_out(client) -> None:
    """Tell Telegram to end the session, then remove it from this computer (even if Telegram cannot be reached)."""
    try:
        await client.connect()
        await client.log_out()
    except Exception:  # offline, or the session was already ended: removing it here is what matters
        pass
    finally:
        try:
            await client.disconnect()
        except Exception:
            pass
        delete_session()
