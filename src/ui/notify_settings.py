# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The "Notifications" group that the settings dialog of the PDF, Image and Audio/Video tools share.

Each tool has its own switch (Articles and Telegram have the same group in ``web.gui.preferences``, saved with their
other settings).
"""

from __future__ import annotations

import gi

gi.require_version("Adw", "1")
from gi.repository import Adw

import settings as app_settings
from ui import saved_settings


def notifications_group(tool: str) -> Adw.PreferencesGroup:
    """The Notifications group of the settings of one tool."""
    group = Adw.PreferencesGroup(title="Notifications")
    row = Adw.SwitchRow(
        title="Notify me when it finishes",
        subtitle="Tells you when a job ends while you are looking at another tool or another window",
        active=saved_settings.notify_when_done(tool),
    )
    row.connect(
        "notify::active",
        lambda switch, _param: app_settings.set(saved_settings.notify_key(tool), switch.get_active()),
    )
    group.add(row)
    return group
