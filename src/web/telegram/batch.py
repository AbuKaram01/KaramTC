# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Archiving several channels one after the other, each with its own settings, on one connection.

One after the other and not at the same time: Telegram limits how fast one account may ask for things, and a
channel that is told to wait (a flood wait) should not take the others' turn. What one channel does never stops the
next: a channel that cannot be found or opened is reported and the run goes on. Stopping ends the channel that is
under way (what it saved stays saved) and leaves the rest unstarted.

No GUI and no clock here: the caller gives each job a function that makes its settings when its turn comes, so a
period such as "the last 24 hours" is counted back from the moment that channel starts.
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum

from .archiver import Archiver
from .channels import ProfileError
from .models import ArchiveEvent, ArchiveResult, ArchiveSettings, ArchiveStats, Outcome
from .problems import describe_error
from .state import StateStore


@dataclass(frozen=True)
class BatchJob:
    profile_id: str
    label: str  # the channel as the user typed it
    prepare: Callable[[], ArchiveSettings]  # makes the settings; raises ProfileError for what cannot run


class BatchEventKind(Enum):
    STARTED = "started"  # a channel's turn came
    EVENT = "event"  # what the archiver of that channel reports
    FINISHED = "finished"  # a channel is done, stopped, failed, or was not started


@dataclass(frozen=True)
class BatchEvent:
    kind: BatchEventKind
    index: int  # the position of the channel in the run, from 0
    total: int  # how many channels the run has
    job: BatchJob
    settings: ArchiveSettings | None = None  # with STARTED and EVENT: None when the channel could not be run
    event: ArchiveEvent | None = None  # with EVENT
    result: ArchiveResult | None = None  # with FINISHED


@dataclass(frozen=True)
class JobResult:
    job: BatchJob
    result: ArchiveResult
    started: bool  # False for a channel left alone because the run was stopped before its turn
    settings: ArchiveSettings | None = None  # None when the channel could not be run


NOT_STARTED = "Not started: the run was stopped."


async def run_batch(
    client,
    jobs: list[BatchJob],
    store: StateStore,
    emit: Callable[[BatchEvent], None],
    stop: asyncio.Event,
    **archiver_options,
) -> list[JobResult]:
    """Archive the jobs in order with the connected, signed-in ``client``; the result of every job, in order."""
    results: list[JobResult] = []
    total = len(jobs)
    for index, job in enumerate(jobs):
        if stop.is_set():
            skipped = ArchiveResult(Outcome.STOPPED, ArchiveStats(), NOT_STARTED)
            results.append(JobResult(job, skipped, started=False))
            emit(BatchEvent(BatchEventKind.FINISHED, index, total, job, result=skipped))
            continue
        try:
            settings = job.prepare()
        except ProfileError as error:
            failed = ArchiveResult(Outcome.FAILED, ArchiveStats(), str(error))
            emit(BatchEvent(BatchEventKind.STARTED, index, total, job))
            emit(BatchEvent(BatchEventKind.FINISHED, index, total, job, result=failed))
            results.append(JobResult(job, failed, started=True))
            continue
        emit(BatchEvent(BatchEventKind.STARTED, index, total, job, settings))

        def relay(event: ArchiveEvent, index=index, job=job, settings=settings) -> None:
            emit(BatchEvent(BatchEventKind.EVENT, index, total, job, settings, event=event))

        try:
            result = await Archiver(client, settings, store, relay, stop, **archiver_options).run()
        except Exception as error:  # noqa: BLE001 - the archiver reports what it understands; this is what is around it
            result = ArchiveResult(Outcome.FAILED, ArchiveStats(), describe_error(error))
        emit(BatchEvent(BatchEventKind.FINISHED, index, total, job, settings, result=result))
        results.append(JobResult(job, result, started=True, settings=settings))
    return results
