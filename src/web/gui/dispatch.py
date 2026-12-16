# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Running a function on the GTK main loop, from any thread."""

from collections.abc import Callable

from gi.repository import GLib


def run_on_main_thread(function: Callable, *args) -> None:
    """Call ``function(*args)`` once, soon, on the GTK main loop (the only thread that may touch widgets).

    It runs before the next redraw, not after it. ``GLib.idle_add`` alone queues the call at the lowest priority
    (``PRIORITY_DEFAULT_IDLE``), below GTK's redraws, so while anything keeps the frame clock busy - the spinner a
    window shows exactly while it waits for this call - a slow machine can paint frame after frame and not get to
    the call for seconds. ``PRIORITY_HIGH_IDLE`` still lets input events go first.
    """

    def run_once() -> bool:
        function(*args)
        return GLib.SOURCE_REMOVE

    GLib.idle_add(run_once, priority=GLib.PRIORITY_HIGH_IDLE)
