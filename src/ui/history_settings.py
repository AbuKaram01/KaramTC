# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The "History" group that the settings dialog of the PDF, Image and Audio/Video tools share.

Each tool has its own switch, its own number of jobs to keep and its own "Clear" (Articles and Telegram have the same
group in ``web.gui.preferences``, saved with their other settings).
"""

from __future__ import annotations

import gi

gi.require_version("Adw", "1")
from gi.repository import Adw

import settings as app_settings
from history_store import MAX_HISTORY_LIMIT, MIN_HISTORY_LIMIT, JsonHistory
from ui import dialogs, saved_settings
from ui.histories import clear_body, history_title

_LIMIT_STEP = 10


def history_group(tool: str, history: JsonHistory | None, confirm_parent, show_toast) -> Adw.PreferencesGroup:
    """The History group of the settings of one tool.

    Args:
        tool: The tool whose history it is (PDF, Image or Audio/Video).
        history: Where the jobs of the tool are kept; the "Clear" row is left out when there is none.
        confirm_parent: What the confirmation of "Clear" is shown over (the settings dialog).
        show_toast: Shows a short message in the settings dialog.
    """
    group = Adw.PreferencesGroup(
        title="History",
        description=f"Menu > {history_title(tool)} lists the jobs of this tool that ended.",
    )
    enabled = Adw.SwitchRow(
        title="Keep a history of finished jobs", subtitle="Lets you open a job again, or its folder",
        active=saved_settings.history_enabled(tool),
    )
    enabled.connect(
        "notify::active",
        lambda switch, _param: app_settings.set(saved_settings.history_enabled_key(tool), switch.get_active()),
    )
    group.add(enabled)

    keep = Adw.SpinRow.new_with_range(MIN_HISTORY_LIMIT, MAX_HISTORY_LIMIT, _LIMIT_STEP)
    keep.set_title("Jobs to keep")
    keep.set_subtitle("The oldest are removed first")
    keep.set_value(saved_settings.history_keep(tool))
    keep.connect(
        "notify::value",
        lambda spin, _param: app_settings.set(saved_settings.history_limit_key(tool), int(spin.get_value())),
    )
    group.add(keep)

    if history is not None:
        clear = Adw.ActionRow(
            title="Clear the history", subtitle="Removes the list only, never what was saved", activatable=True,
        )
        clear.connect("activated", lambda _row: dialogs.confirm(
            confirm_parent, "Clear the history?", clear_body(tool), accept_id="clear", accept_label="Clear",
            on_accept=lambda: (history.clear(), show_toast("History cleared.")),
        ))
        group.add(clear)
    return group
