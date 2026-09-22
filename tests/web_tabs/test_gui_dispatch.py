# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Handing work from another thread to the GTK main loop. Needs PyGObject installed, not a display."""

import threading
import time

import pytest

pytest.importorskip("gi")

from gi.repository import GLib  # noqa: E402

from web.gui.dispatch import run_on_main_thread  # noqa: E402

# GTK paints at GDK_PRIORITY_REDRAW, which is GLib's PRIORITY_HIGH_IDLE + 20.
REDRAW_PRIORITY = GLib.PRIORITY_HIGH_IDLE + 20


def iterate_until(condition, timeout=2.0):
    """Run the main loop's pending work until ``condition()`` holds or ``timeout`` seconds pass."""
    end = time.monotonic() + timeout
    while not condition() and time.monotonic() < end:
        GLib.MainContext.default().iteration(False)
        time.sleep(0.001)
    return condition()


def test_a_call_from_another_thread_runs_once_on_the_main_thread():
    calls = []

    def record(*args):
        calls.append((threading.current_thread(), args))

    worker = threading.Thread(target=run_on_main_thread, args=(record, 1, 2))
    worker.start()
    worker.join()
    assert iterate_until(lambda: calls)
    iterate_until(lambda: False, timeout=0.05)  # a second call, if there were one, would show up here
    assert calls == [(threading.main_thread(), (1, 2))]


def test_a_call_is_not_held_back_by_a_window_that_keeps_repainting():
    """The spinner of a window that waits for a Telegram step repaints all the time; on a slow machine the paints
    can be ready every time the loop looks. The call that ends the wait (and stops the spinner) must not queue
    behind them, or the window seems to hang for seconds (it made the sign-in test fail on slow CI runners).
    """
    calls = []

    def repaint() -> bool:
        return GLib.SOURCE_CONTINUE  # always ready again, the way a busy frame clock is

    painting = GLib.idle_add(repaint, priority=REDRAW_PRIORITY)
    try:
        worker = threading.Thread(target=run_on_main_thread, args=(calls.append, "done"))
        worker.start()
        worker.join()
        assert iterate_until(lambda: calls)
    finally:
        GLib.source_remove(painting)
