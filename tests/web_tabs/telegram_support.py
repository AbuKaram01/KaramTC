# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Stand-ins for Telegram: a fake client and real Telethon objects, so nothing needs a network or an account."""

import asyncio
import datetime
from dataclasses import dataclass
from pathlib import Path

from telethon import errors
from telethon.tl.types import (
    Channel,
    ChatPhotoEmpty,
    Document,
    DocumentAttributeFilename,
    MessageMediaDocument,
    MessageMediaPhoto,
    MessageReactions,
    Photo,
    PhotoSizeEmpty,
    ReactionCount,
    ReactionEmoji,
)

DATE = datetime.datetime(2026, 1, 2, 3, 4, 5, tzinfo=datetime.timezone.utc)
PHOTO_SIZE = 7


def channel(username: str | None = "news_channel", channel_id: int = 1234567890) -> Channel:
    return Channel(id=channel_id, title="News", photo=ChatPhotoEmpty(), date=DATE, username=username)


def photo_media() -> MessageMediaPhoto:
    photo = Photo(id=1, access_hash=2, file_reference=b"", date=DATE, sizes=[PhotoSizeEmpty("s")], dc_id=1)
    return MessageMediaPhoto(photo=photo)


def document_media(name: str | None, size: int = 10, mime: str = "application/pdf") -> MessageMediaDocument:
    attributes = [DocumentAttributeFilename(name)] if name else []
    document = Document(
        id=1, access_hash=2, file_reference=b"", date=DATE, mime_type=mime, size=size, dc_id=1, attributes=attributes,
    )
    return MessageMediaDocument(document=document)


def reactions(**counts: int) -> MessageReactions:
    return MessageReactions(
        results=[ReactionCount(reaction=ReactionEmoji(emoticon=emoji), count=count) for emoji, count in counts.items()]
    )


@dataclass
class FakeMessage:
    id: int
    text: str = ""
    media: object = None
    views: int | None = None
    reactions: object = None
    date: datetime.datetime = DATE
    raw_text: str = ""  # the text without the marks of bold, links and so on; Telethon has it, empty here means none


class FakeClient:
    """Serves a channel's messages and 'downloads' files by writing as many bytes as the media says it has."""

    def __init__(self, messages, entity=None):
        self.messages = sorted(messages, key=lambda message: message.id)
        self.entity = entity or channel()
        self.downloaded: list[Path] = []
        self.download_errors: dict[int, list[Exception]] = {}  # message id -> exceptions to raise, one per attempt
        self.flood_waits: dict[int, int] = {}  # message id -> the walk is told to wait once it reaches it
        self.not_found = False
        self.download_delay = 0.0
        self.on_download = None  # called as on_download(message_id) when a download starts
        self.running = 0
        self.most_running = 0
        self.served: list[int] = []  # the number of every message handed out, in order: shows what was read
        self._media_owner: dict[int, int] = {}

    async def get_entity(self, reference):
        if self.not_found or reference not in (self.entity.username, self.entity.id, -1000000000000 - self.entity.id):
            raise ValueError("Cannot find any entity corresponding to the input")
        return self.entity

    async def iter_messages(self, entity, reverse=True, min_id=0, offset_date=None, limit=None):
        """Like Telethon's with ``reverse``: oldest first, after ``min_id`` and after ``offset_date`` (not included)."""
        assert reverse, "the archiver reads from the oldest message"
        handed_out = 0
        for message in self.messages:
            if message.id <= min_id:
                continue
            if offset_date is not None and not message.date > offset_date:
                continue
            if message.id in self.flood_waits:
                raise errors.FloodWaitError(request=None, capture=self.flood_waits.pop(message.id))
            self.served.append(message.id)
            yield message
            handed_out += 1
            if limit is not None and handed_out >= limit:
                return

    async def get_messages(self, entity, ids):
        return next(message for message in self.messages if message.id == ids)

    async def download_media(self, media, file):
        owner = next((message.id for message in self.messages if message.media is media), None)
        if self.on_download:
            self.on_download(owner)
        self.running += 1
        self.most_running = max(self.most_running, self.running)
        try:
            await asyncio.sleep(self.download_delay)
            pending = self.download_errors.get(owner)
            if pending:
                raise pending.pop(0)
            size = media.document.size if isinstance(media, MessageMediaDocument) else PHOTO_SIZE
            Path(file).write_bytes(b"x" * size)
            self.downloaded.append(Path(file))
            return file
        finally:
            self.running -= 1


class SignedInClient(FakeClient):
    """A fake client that can also be asked who is signed in (what the Telegram tab and its worker ask first)."""

    def __init__(self, messages=(), entity=None, *, authorized=True):
        super().__init__(list(messages), entity)
        self.authorized = authorized
        self.connected = False
        self.logged_out = False

    async def connect(self):
        self.connected = True

    async def disconnect(self):
        self.connected = False

    async def is_user_authorized(self):
        return self.authorized

    async def get_me(self):
        from types import SimpleNamespace

        return SimpleNamespace(first_name="Ali", last_name="Karam", username="ali", phone="201001234567")

    async def log_out(self):
        self.logged_out = True
        self.authorized = False


class ManyChannelsClient(SignedInClient):
    """A signed-in client that serves several channels, ``{username: messages}``, each with a number of its own.

    A channel is opened by asking for it, so what it serves is that of the channel asked for last: the runs of the
    archiver do not overlap, so that is the one being archived.
    """

    def __init__(self, channels: dict[str, list]):
        super().__init__([], None)
        self._entities = {name: channel(name, channel_id=1000 + number) for number, name in enumerate(channels, 1)}
        self._served = {
            self._entities[name].id: sorted(messages, key=lambda message: message.id)
            for name, messages in channels.items()
        }
        self.opened: list[str] = []  # the channels asked for, in order

    async def get_entity(self, reference):
        name = str(reference).lstrip("@")
        if name not in self._entities:
            raise ValueError("Cannot find any entity corresponding to the input")
        self.opened.append(name)
        self.entity = self._entities[name]
        self.messages = self._served[self.entity.id]
        return self.entity
