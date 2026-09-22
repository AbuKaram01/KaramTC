# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A thread that runs an asyncio event loop, so the program's windows can use Telegram's asynchronous library."""

import asyncio
import threading
from collections.abc import Callable, Coroutine
from concurrent.futures import Future
from typing import Any


class AsyncThread:
    """Coroutines are handed in with :meth:`submit` from any thread and run, one event loop, on this thread."""

    def __init__(self):
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run, name="telegram", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()
        self._loop.close()

    def submit(self, coroutine: Coroutine) -> Future:
        """Start the coroutine on the loop; the future gives its result (or its exception) when it is done."""
        return asyncio.run_coroutine_threadsafe(coroutine, self._loop)

    def call_soon(self, function: Callable[..., Any], *args) -> None:
        """Call a plain function on the loop's thread; the way to touch an ``asyncio.Event`` from another thread."""
        self._loop.call_soon_threadsafe(function, *args)

    def close(self) -> None:
        """Cancel whatever still runs (its cleanup runs first), stop the loop and wait for its thread."""
        if not self._thread.is_alive():
            return

        async def cancel_everything() -> None:
            current = asyncio.current_task()
            tasks = [task for task in asyncio.all_tasks() if task is not current]
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

        try:
            self.submit(cancel_everything()).result(timeout=10)
        except Exception:  # a task that refuses to stop must not keep the program from closing
            pass
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=10)
