# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Telling the user what went wrong with Telegram in words they can act on."""

import asyncio
import socket

from telethon import errors


class TelegramProblem(Exception):
    """Something went wrong in a way the user can understand: the message is written for them."""


_BY_TYPE: tuple[tuple[tuple[type[BaseException], ...], str], ...] = (
    (
        (errors.ApiIdInvalidError,),
        "Telegram does not accept the API ID and hash. Check them in Articles and Telegram Settings.",
    ),
    ((errors.ChannelPrivateError,), "This channel is private, or you are not a member of it."),
    (
        (errors.UsernameInvalidError, errors.UsernameNotOccupiedError),
        "Telegram has no channel with that username.",
    ),
    (
        (
            errors.AuthKeyUnregisteredError,
            errors.SessionRevokedError,
            errors.SessionExpiredError,
            errors.UserDeactivatedError,
            errors.UserDeactivatedBanError,
        ),
        "Your Telegram session is no longer valid. Sign in again.",
    ),
    (
        (errors.PhoneNumberInvalidError,),
        "That phone number is not valid. Use the international form, like +201001234567.",
    ),
    ((errors.PhoneNumberBannedError,), "Telegram does not allow this phone number to sign in."),
    ((errors.PhoneCodeInvalidError, errors.PhoneCodeEmptyError), "That code is not right. Check it and try again."),
    ((errors.PhoneCodeExpiredError,), "That code has expired. Ask for a new one."),
    ((errors.PasswordHashInvalidError,), "That password is not right."),
    (
        (errors.PhoneNumberFloodError, errors.PhonePasswordFloodError),
        "Too many attempts. Wait a while before trying again.",
    ),
    (
        (ConnectionError, TimeoutError, asyncio.TimeoutError, socket.gaierror, socket.herror),
        "Could not reach Telegram. Check the internet connection.",
    ),
)


def describe_error(error: BaseException) -> str:
    """A sentence for the user about error; Telegram's own wording only when nothing better is known."""
    if isinstance(error, TelegramProblem):
        return str(error)
    if isinstance(error, errors.FloodWaitError):
        return f"Telegram asks to wait {error.seconds} seconds before trying again."
    for types, message in _BY_TYPE:
        if isinstance(error, types):
            return message
    if isinstance(error, OSError):  # not the network (that is above): the disk, the folder, a permission
        return f"Could not write the file: {error.strerror or error}"
    return str(error) or type(error).__name__
