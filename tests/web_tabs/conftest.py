# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Fixtures of the tests of the Articles and Telegram tabs (the engine in ``web.core`` and ``web.telegram``, and
the interface in ``web.gui``).

They keep every test away from the real user's data folders and from the operating system's notifications. The
tests of this folder import the helper modules beside them (``pages``, ``telegram_support``) by their plain names.
"""

import pytest

import settings
import winsupport


@pytest.fixture(autouse=True)
def private_user_folders(tmp_path, monkeypatch):
    """Redirect the user's folders (settings, history, Telegram session, downloaded browser) to a temporary one."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local-appdata"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming-appdata"))
    # The settings of the rest of the program (the last tab, the window size) are kept away from the real ones too.
    monkeypatch.setattr(settings, "_config_dir", lambda: str(tmp_path / "textrium-settings"))
    settings._unsaved.clear()
    yield
    settings._unsaved.clear()


@pytest.fixture(autouse=True)
def no_real_toasts(monkeypatch):
    """Replace the Windows toast with a no-op, so that no test runs PowerShell or writes to the registry."""
    monkeypatch.setattr(winsupport, "send_toast", lambda title, body: False)
