# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Turning what a user types for a channel into what the Telegram library accepts."""

import re

_LINK = re.compile(r"^(?:https?://)?(?:www\.)?(?:t|telegram)\.(?:me|dog)/(?P<path>.+)$", re.IGNORECASE)
_USERNAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{4,31}$")


class ChannelError(ValueError):
    """What was typed cannot be a channel; the message is written for the user."""


def parse_channel(text: str) -> str | int:
    """The username (without @) or the number of the channel that ``text`` names.

    Accepted: ``name``, ``@name``, ``t.me/name`` (with or without https and a message number after it), the
    link of a message in a private channel (``t.me/c/123456/7``) and a number. A number without a minus sign is
    a channel's own number, as it appears in those links; a number with one is the long form (``-100123456``).
    """
    text = text.strip()
    if not text:
        raise ChannelError("Type the channel's username, link or number.")
    match = _LINK.match(text)
    if match:
        parts = match["path"].split("?")[0].strip("/").split("/")
        head = parts[0]
        if head == "c" and len(parts) > 1 and parts[1].isdigit():
            return int(f"-100{parts[1]}")
        if head.startswith("+") or head.lower() == "joinchat":
            raise ChannelError(
                "That is an invitation link. Join the channel in Telegram first, then type its username or number."
            )
        if head.lower() == "s" and len(parts) > 1:  # t.me/s/name is the public web preview
            head = parts[1]
        text = head
    text = text.lstrip("@")
    if re.fullmatch(r"-?\d+", text):
        number = int(text)
        return number if number < 0 else int(f"-100{number}")
    if _USERNAME.match(text):
        return text
    raise ChannelError(f"“{text}” does not look like a channel username (5 to 32 letters, digits or underscores).")
