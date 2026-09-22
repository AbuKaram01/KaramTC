# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Runs the archive of one or more channels on the Telegram thread and reports back on the GTK main loop."""

import asyncio
from collections.abc import Callable

from ..telegram import ArchiveResult, ArchiveStats, Outcome
from ..telegram.batch import NOT_STARTED, BatchEvent, BatchJob, JobResult, run_batch
from ..telegram.client import new_client, state_dir
from ..telegram.credentials import Credentials
from ..telegram.problems import describe_error
from ..telegram.runner import AsyncThread
from ..telegram.state import StateStore
from .dispatch import run_on_main_thread


class BatchWorker:
    """One run of the ``jobs``, one channel after the other. ``on_event`` gets every ``BatchEvent`` and
    ``on_finished`` the result of every job, both on the main thread."""

    def __init__(
        self,
        credentials: Credentials,
        jobs: list[BatchJob],
        on_event: Callable[[BatchEvent], None],
        on_finished: Callable[[list[JobResult]], None],
        client_factory: Callable[[Credentials], object] = new_client,
    ):
        self._credentials = credentials
        self._jobs = jobs
        self._on_event = on_event
        self._on_finished = on_finished
        self._client_factory = client_factory
        self._thread: AsyncThread | None = None
        self._stop = asyncio.Event()  # Python 3.10+ binds an Event to its loop only when it is first awaited
        self.cancelled = False

    def start(self) -> None:
        self._thread = AsyncThread()
        self._thread.submit(self._run()).add_done_callback(self._deliver)

    def _deliver(self, future) -> None:
        """Hand the results to the main thread, whatever way the run ended (it can have been cancelled)."""
        try:
            results = future.result()
        except BaseException:  # noqa: BLE001 - nothing may keep the window waiting for a result
            results = None
        run_on_main_thread(self._finish, results)

    def cancel(self) -> None:
        """Ask the run to stop: the downloads under way are cancelled, what was saved stays saved, and the channels
        that have not had their turn are left alone."""
        self.cancelled = True
        if self._thread is not None:
            self._thread.call_soon(self._stop.set)

    async def _run(self) -> list[JobResult]:
        client = self._client_factory(self._credentials)
        try:
            await client.connect()
            if not await client.is_user_authorized():
                return self._all(Outcome.FAILED, "You are not signed in to Telegram.")
            return await run_batch(client, self._jobs, StateStore(state_dir()), self._emit, self._stop)
        except Exception as error:  # run_batch reports what each channel meets; this is for what is around it
            return self._all(Outcome.FAILED, describe_error(error))
        finally:
            await client.disconnect()

    def _all(self, outcome: Outcome, reason: str) -> list[JobResult]:
        """The same ending for every job: the run could not even begin."""
        return [JobResult(job, ArchiveResult(outcome, ArchiveStats(), reason), started=True) for job in self._jobs]

    def _emit(self, event: BatchEvent) -> None:
        run_on_main_thread(self._on_event, event)

    def _finish(self, results: list[JobResult] | None) -> None:
        if self._thread is not None:
            self._thread.close()
            self._thread = None
        if results is None:  # cancelled before it could say anything
            results = [
                JobResult(job, ArchiveResult(Outcome.STOPPED, ArchiveStats(), NOT_STARTED), started=False)
                for job in self._jobs
            ]
        self._on_finished(results)
