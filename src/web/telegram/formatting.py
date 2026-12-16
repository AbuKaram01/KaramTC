# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""How a message looks in the text file: its text, then views, reactions, date and link, then a separator."""

from telethon.tl.types import Channel, ReactionEmoji

SEPARATOR_LINE = "_" * 100


def message_link(entity, message_id: int) -> str:
    """The link to a message: the public one when the channel has a username, else the private one.

    A chat that is not a channel (a person, a small group) has no link, and this returns an empty string.
    """
    username = getattr(entity, "username", None)
    if username:
        return f"https://t.me/{username}/{message_id}"
    if isinstance(entity, Channel):
        return f"https://t.me/c/{entity.id}/{message_id}"
    return ""


def human_size(size: int) -> str:
    """``size`` bytes the way a person reads them: 1.5 MB."""
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"  # unreachable; keeps the type checker content


def format_message(message, link: str) -> str:
    """One message as it is written to the text file (the date is Telegram's, in UTC)."""
    text_body = (message.text or "").strip()

    views = f"👁️ Views: {message.views:,}" if message.views is not None else ""

    reactions = ""
    if message.reactions and message.reactions.results:
        emoji = [
            f"{result.reaction.emoticon}×{result.count}"
            for result in message.reactions.results
            if isinstance(result.reaction, ReactionEmoji)
        ]
        if emoji:
            reactions = "❤️ Reactions: " + ", ".join(emoji)

    parts = [
        text_body,
        views,
        reactions,
        f"📅 Date: {message.date.strftime('%Y-%m-%d %H:%M:%S')}",
        f"🔗 Link: {link}" if link else "",
        SEPARATOR_LINE,
    ]
    return "\n".join(part for part in parts if part) + "\n\n"
