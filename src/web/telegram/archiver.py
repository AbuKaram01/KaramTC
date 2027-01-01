# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Archives a Telegram channel: its messages into a text file and its attachments into a folder.

The archiver does not connect to Telegram or print anything: it is given a connected client and a function to tell
what happens to, so a window or a test can drive it the same way.

What it promises when a run is stopped, fails or the computer dies half way:

* nothing is written twice and no file is lost when the archive is continued: progress is only remembered up to the
  oldest message whose download has not finished, and only after the text written so far has reached the disk;
* a file is only ever in the folder under its final name when it was downloaded completely (it is downloaded to a
  ``.part`` file and renamed);
* two different attachments with the same name are both kept, and the same attachment is never downloaded again.

A time period (``since`` and ``until`` of the settings) limits what is saved. The walk starts at the first message of
the period instead of reading the channel from its beginning, and ends at the first message after it. A saved part
remembers when its messages begin: a later run goes on from where it stopped when that reaches back as far as the
period asks, and starts the part over when it does not.

The same goes for the filters (the types and name words of the files, the words of the texts): what did not pass a
filter was counted as dealt with, so a run that asks for more than the last one did has to look at it again. One that
asks for the same or for less simply goes on.
"""

import asyncio
import os
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path

from telethon import errors
from telethon.tl.types import MessageMediaDocument, MessageMediaPhoto

from atomic_file import fsync_file

from .channel import ChannelError, parse_channel
from .formatting import format_message, human_size, message_link
from .models import ArchiveEvent, ArchiveResult, ArchiveSettings, ArchiveStats, EventKind, Outcome
from .naming import attachment_name, with_message_id
from .problems import TelegramProblem, describe_error
from .state import FROM_THE_BEGINNING, ChannelState, Frontier, PartFilter, PartState, StateStore
from .words import folded, matches

MAX_CONCURRENT_DOWNLOADS = 5
INTER_MESSAGE_DELAY = 0.05  # seconds; keeps a long channel from being asked for too fast
TEXT_FLUSH_EVERY = 50  # texts written between two flushes to the disk
SAVE_EVERY = 200  # messages between two saves of the progress
PROGRESS_EVERY = 10  # messages between two reports of the counts
FLOOD_RETRIES = 3  # how many times a download waits out Telegram's "slow down" before it gives up

Emit = Callable[[ArchiveEvent], None]


# What the user is told when a part that could go on has to start over, by the part and the reason.
_RESTARTS = {
    ("text", "period"): (
        "The time period starts earlier than the text saved before, so the text is saved again from the new start."
    ),
    ("text", "filter"): (
        "The words for the texts let more through than last time, so the text is saved again from the start."
    ),
    ("files", "period"): (
        "The time period starts earlier than the files saved before, so the files are checked again from the new "
        "start. The ones already in the folder stay."
    ),
    ("files", "filter"): (
        "The filter of the files lets more through than last time, so the files are checked again from the start. "
        "The ones already in the folder stay."
    ),
}


def _moment(when: datetime | None) -> str:
    """How a part remembers when its messages begin: an ISO moment in UTC, or from the beginning of the channel."""
    return FROM_THE_BEGINNING if when is None else when.astimezone(timezone.utc).isoformat()


class Archiver:
    def __init__(
        self,
        client,
        settings: ArchiveSettings,
        store: StateStore,
        emit: Emit,
        stop: asyncio.Event | None = None,
        *,
        max_downloads: int = MAX_CONCURRENT_DOWNLOADS,
        message_delay: float = INTER_MESSAGE_DELAY,
    ):
        """`client` must be connected and signed in. Setting `stop` ends the run cleanly (see :meth:`run`)."""
        self._client = client
        self._settings = settings
        self._store = store
        self._emit = emit
        self._stop = stop if stop is not None else asyncio.Event()
        self._slots = asyncio.Semaphore(max_downloads)
        self._message_delay = message_delay

        self._messages = self._texts = self._files = self._skipped = self._failed = 0
        self._entity = None
        self._key = ""
        self._state = ChannelState()
        self._frontier = Frontier(0)
        self._text = None  # the open text file
        self._text_mark = 0  # messages up to this number are already in the text file
        self._text_words = folded(settings.text_words)  # as they are compared with the text of a message
        self._name_words = folded(settings.name_words)  # and with the name of a file
        self._rewrite_text = False  # the period reaches further back than the saved text: write it again
        self._files_mark = 0  # messages up to this number have had their files dealt with
        self._last_id = 0  # the last message handed out in this run
        self._tasks: set[asyncio.Task] = set()
        self._reserved: set[str] = set()  # lower-case names of the files claimed in the folder during this run

    @property
    def stats(self) -> ArchiveStats:
        return ArchiveStats(self._messages, self._texts, self._files, self._skipped, self._failed)

    async def run(self) -> ArchiveResult:
        """Archive the channel. Stopping (the ``stop`` event) lets the downloads under way be cancelled and the
        progress be saved: the result says STOPPED and what was saved stays saved. Never raises for a problem the
        user can act on: the result says FAILED, with the explanation."""
        try:
            stopped = await self._archive()
            return ArchiveResult(Outcome.STOPPED if stopped else Outcome.DONE, self.stats)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            return ArchiveResult(Outcome.FAILED, self.stats, describe_error(error))

    # --- One run ---

    async def _archive(self) -> bool:
        """Returns True when the run was stopped before the end of the channel."""
        settings = self._settings
        problem = settings.problem()
        if problem:
            raise TelegramProblem(problem)
        try:
            reference = parse_channel(settings.channel)
        except ChannelError as error:
            raise TelegramProblem(str(error)) from error

        self._entity = await self._resolve(reference)
        self._key = str(self._entity.id)
        self._state = self._store.load(self._key)
        start = self._begin_parts()
        self._open_outputs()

        watcher = asyncio.create_task(self._cancel_downloads_when_stopped())
        completed = False
        try:
            first = await self._start_of_period(start)
            if first is not None:
                await self._walk(first)
            if not self._stop.is_set():
                await asyncio.gather(*self._tasks, return_exceptions=True)  # let the last downloads finish
            completed = True
        finally:
            watcher.cancel()
            if not completed or self._stop.is_set():
                for task in list(self._tasks):
                    task.cancel()
            await asyncio.gather(*self._tasks, return_exceptions=True)
            self._close_text()
            self._checkpoint()
        self._progress()
        return self._stop.is_set()

    async def _resolve(self, reference):
        try:
            return await self._client.get_entity(reference)
        except (ValueError, errors.UsernameInvalidError, errors.UsernameNotOccupiedError) as error:
            raise TelegramProblem(f"Telegram has no channel called “{self._settings.channel.strip()}”.") from error

    def _begin_parts(self) -> int:
        """Decide, for the text and the files, whether this run continues the last one or starts over; return the
        message number to start after."""
        settings, state = self._settings, self._state
        since = _moment(settings.since)
        starts = []
        if settings.mode.saves_text:
            target = str(settings.text_path)
            wanted = self._text_filter()
            keep = settings.resume and state.text.target == target and settings.text_path.is_file()
            reason = self._why_start_over("text", state.text, wanted) if keep else None
            if reason:
                if state.text.done:
                    self._notice(reason)
                keep = False
                self._rewrite_text = True
            if keep:
                state.text.filter = wanted  # the same or narrower: from now on it is what the part was limited to
            else:
                state.text = PartState(target, 0, since, wanted)
            self._text_mark = state.text.done
            starts.append(state.text.done)
        if settings.mode.saves_files:
            target = str(settings.files_dir)
            wanted = self._files_filter()
            keep = settings.resume and state.files.target == target and settings.files_dir.is_dir()
            reason = self._why_start_over("files", state.files, wanted) if keep else None
            if reason:
                if state.files.done:
                    self._notice(reason)
                keep = False
            if keep:
                state.files.filter = wanted
            else:
                state.files = PartState(target, 0, since, wanted)
                state.downloaded.clear()
            self._files_mark = state.files.done
            starts.append(state.files.done)
            self._frontier = Frontier(state.files.done)
        start = min(starts)
        self._last_id = start
        return start

    def _why_start_over(self, which: str, part: PartState, wanted: PartFilter) -> str | None:
        """For a part that could go on from where it stopped: why it has to start over (what to tell the user), or
        None when what it saved before covers what is asked now."""
        if part.filter is None:
            part.filter = wanted  # saved before filters were remembered: taken as unchanged
        if not part.covers_from(self._settings.since):
            return _RESTARTS[which, "period"]
        if not part.filter.covers(wanted):
            return _RESTARTS[which, "filter"]
        return None

    def _text_filter(self) -> PartFilter:
        return PartFilter(words=frozenset(self._text_words))

    def _files_filter(self) -> PartFilter:
        return PartFilter(self._settings.extensions, frozenset(self._name_words))

    def _open_outputs(self) -> None:
        settings = self._settings
        try:
            if settings.mode.saves_files:
                settings.files_dir.mkdir(parents=True, exist_ok=True)
            if settings.mode.saves_text:
                settings.text_path.parent.mkdir(parents=True, exist_ok=True)
                append = settings.resume and not self._rewrite_text
                self._text = open(settings.text_path, "a" if append else "w", encoding="utf-8")
        except OSError as error:
            raise TelegramProblem(f"Cannot write there: {error.strerror or error}") from error

    async def _start_of_period(self, start: int) -> int | None:
        """The message number to walk after: ``start``, or the one before the period's first message when that is
        later. None when no message of the channel is in the period (or the run was stopped meanwhile).

        A part that has not reached that far begins again at the period, so what it remembers stays true: every
        message from its ``since`` to its ``done`` is saved.
        """
        since = self._settings.since
        if since is None:
            return start
        first = await self._first_message_since(since)
        if first is None:
            return None
        reach = first.id - 1
        if reach > start:
            for part in self._parts():
                if part.done < reach:
                    part.since = _moment(since)
            start = self._last_id = reach
        return start

    def _parts(self) -> list[PartState]:
        mode = self._settings.mode
        return ([self._state.text] if mode.saves_text else []) + ([self._state.files] if mode.saves_files else [])

    async def _first_message_since(self, since: datetime):
        """The oldest message sent at or after ``since``, or None."""
        before = since - timedelta(seconds=1)  # Telegram's offset leaves out its own moment; this keeps ``since`` in
        while not self._stop.is_set():
            try:
                messages = self._client.iter_messages(self._entity, reverse=True, offset_date=before, limit=1)
                async for message in messages:
                    return message
                return None
            except errors.FloodWaitError as wait:
                self._notice(f"Telegram asked to wait {wait.seconds} seconds. The archive goes on afterwards.")
                if not await self._pause(wait.seconds):
                    return None
        return None

    async def _walk(self, start: int) -> None:
        """Go through the messages after ``start``, oldest first, until the end of the channel (or of the period)
        or a stop."""
        position = start
        since, until = self._settings.since, self._settings.until
        while not self._stop.is_set():
            try:
                async for message in self._client.iter_messages(self._entity, reverse=True, min_id=position):
                    if self._stop.is_set():
                        break
                    if since is not None and message.date < since:
                        continue  # Telegram should not send these; if it does, they are not in the period
                    if until is not None and message.date >= until:
                        return  # oldest first: everything after this message is after the period too
                    await self._handle(message)
                    position = self._last_id = message.id
                    await self._after_message()
                return
            except errors.FloodWaitError as wait:
                self._notice(f"Telegram asked to wait {wait.seconds} seconds. The archive goes on afterwards.")
                if not await self._pause(wait.seconds):
                    return  # the user stopped it while it waited

    async def _handle(self, message) -> None:
        self._messages += 1
        settings = self._settings
        if self._text is not None and message.text and message.id > self._text_mark and self._has_the_words(message):
            self._text.write(format_message(message, message_link(self._entity, message.id)))
            self._texts += 1
            if self._texts % TEXT_FLUSH_EVERY == 0:
                self._flush_text()

        is_file = isinstance(message.media, (MessageMediaPhoto, MessageMediaDocument))
        if settings.mode.saves_files and is_file and message.id > self._files_mark:
            await self._slots.acquire()  # at most a few downloads at once: the walk waits when they are all busy
            if self._stop.is_set():
                self._slots.release()
                return
            self._frontier.begin(message.id)
            task = asyncio.create_task(self._download(message))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        else:
            self._frontier.seen(message.id)

    def _has_the_words(self, message) -> bool:
        """Whether the text of the message has one of the words asked for (always, when none were)."""
        if not self._text_words:
            return True
        plain = getattr(message, "raw_text", None) or message.text  # without the marks of bold, links and so on
        return matches(self._text_words, plain)

    async def _after_message(self) -> None:
        if self._messages % PROGRESS_EVERY == 0:
            self._progress()
        if self._messages % SAVE_EVERY == 0:
            self._checkpoint()
        if self._message_delay:
            await asyncio.sleep(self._message_delay)

    async def _cancel_downloads_when_stopped(self) -> None:
        await self._stop.wait()
        for task in list(self._tasks):
            task.cancel()

    # --- Files ---

    async def _download(self, message) -> None:
        try:
            finished = await self._download_file(message)
        except asyncio.CancelledError:
            raise  # not finished: the progress stays before this message, so the next run does it
        except Exception as error:  # a surprise with this one file must not vanish with its task
            self._failed += 1
            self._event(EventKind.FAILED, f"Message {message.id}", describe_error(error))
            finished = False
        finally:
            self._slots.release()
        if finished:
            self._frontier.finish(message.id)
        # A download that failed also stays unfinished: the next run tries it again.

    async def _download_file(self, message) -> bool:
        """Download the message's file. False only when that failed; filtered-out and already-there files are done."""
        settings = self._settings
        media = message.media
        if isinstance(media, MessageMediaPhoto):
            name, size, is_document = f"photo_{message.id}.jpg", None, False
        else:
            name = attachment_name(media.document, message.id)
            size, is_document = getattr(media.document, "size", None), True
        lower = name.lower()
        if settings.extensions and not any(lower.endswith(f".{extension}") for extension in settings.extensions):
            return True
        if is_document and self._name_words and not matches(self._name_words, name):
            return True

        path = self._claim(message.id, name, size)
        if path is None:
            self._skipped += 1
            return True

        part = path.with_name(path.name + ".part")
        try:
            await self._fetch(message, media, part)
            # Onto the disk before it gets its real name: a file with its final name is taken as whole on the next
            # run, so a power cut must not leave one whose content never reached the disk.
            await asyncio.to_thread(fsync_file, part)
            os.replace(part, path)
        except asyncio.CancelledError:
            part.unlink(missing_ok=True)
            raise
        except Exception as error:
            part.unlink(missing_ok=True)
            self._failed += 1
            self._event(EventKind.FAILED, name, describe_error(error))
            return False
        self._state.downloaded[str(message.id)] = path.name
        self._files += 1
        self._event(EventKind.SAVED, path.name, human_size(path.stat().st_size))
        return True

    async def _fetch(self, message, media, part: Path) -> None:
        """Download to ``part``, waiting out Telegram's requests to slow down and renewing an expired reference."""
        waits = 0
        renewed = False
        while True:
            try:
                await self._client.download_media(media, file=str(part))
                return
            except errors.FloodWaitError as wait:
                waits += 1
                if waits > FLOOD_RETRIES:
                    raise
                self._notice(f"Telegram asked to wait {wait.seconds} seconds before the next download.")
                if not await self._pause(wait.seconds):
                    raise asyncio.CancelledError from wait
            except errors.FileReferenceExpiredError:
                if renewed:
                    raise
                renewed = True
                fresh = await self._client.get_messages(self._entity, ids=message.id)
                media = getattr(fresh, "media", None)
                if media is None:
                    raise

    def _claim(self, message_id: int, name: str, size: int | None) -> Path | None:
        """Choose where the file goes, or None when it is already there.

        The same name from a different message is told apart by adding the message's number. A file already in the
        folder under the name counts as the same file when it has the size Telegram says; a photo's name already
        contains the message's number, so a photo that exists is the same photo.
        """
        folder = self._settings.files_dir
        recorded = self._state.downloaded.get(str(message_id))
        if recorded and (folder / recorded).is_file():
            self._reserved.add(recorded.lower())
            return None

        candidates = (name, with_message_id(name, message_id))
        for position, candidate in enumerate(candidates):
            key = candidate.lower()
            path = folder / candidate
            if key in self._reserved:
                continue  # another file of this run has the name
            if path.exists():
                if path.is_file() and (size is None or path.stat().st_size == size):
                    self._reserved.add(key)
                    self._state.downloaded[str(message_id)] = candidate
                    return None  # the very same file is already there
                if position == 0:
                    continue  # a different file has the name: try the one with the message's number
            self._reserved.add(key)
            return path
        return folder / candidates[-1]  # both names are taken by files of this run: the number's name wins

    # --- Waiting, reporting and remembering ---

    async def _pause(self, seconds: float) -> bool:
        """Wait; False when the user stopped the run meanwhile."""
        try:
            await asyncio.wait_for(self._stop.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            return True
        return False

    def _event(self, kind: EventKind, title: str = "", detail: str = "") -> None:
        self._emit(ArchiveEvent(kind, title, detail, self.stats))

    def _notice(self, text: str) -> None:
        self._event(EventKind.NOTICE, text)

    def _progress(self) -> None:
        self._event(EventKind.PROGRESS)

    def _close_text(self) -> None:
        if self._text is not None:
            self._flush_text()
            self._text.close()
            self._text = None

    def _flush_text(self) -> None:
        """Push the texts written so far all the way onto the disk, not only out of this program's buffer."""
        if self._text is None:
            return
        self._text.flush()
        try:
            os.fsync(self._text.fileno())
        except (OSError, ValueError):
            pass  # a file the system cannot sync (or one already closed) keeps what it got

    def _checkpoint(self) -> None:
        """Remember how far the archive has got. The text is flushed first, so the progress never gets ahead of it."""
        self._flush_text()
        settings, state = self._settings, self._state
        if settings.mode.saves_text:
            state.text.done = max(state.text.done, self._last_id)
        if settings.mode.saves_files:
            state.files.done = max(state.files.done, self._frontier.value)
        try:
            self._store.save(self._key, state)
        except OSError:
            pass  # the archive itself is fine; only continuing it later would start earlier than it could
