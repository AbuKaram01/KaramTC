# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Per-user and per-installation filesystem locations of the Articles and Telegram tabs, for Linux and Windows.

The tabs keep their files in the same folders as the rest of Textrium: the application id below the user's config
and data folders. Linux follows the XDG Base Directory specification; on Windows the config folder is ``%APPDATA%``
and the data folder ``%LOCALAPPDATA%`` (where GLib puts them). On either system an explicit ``XDG_CONFIG_HOME`` or
``XDG_DATA_HOME`` wins, which also makes a portable setup possible.
"""

import os
import sys
from pathlib import Path

from config import APP_ID, fallback_base_dir

# The environment variable Playwright reads to know where its browsers are.
BROWSERS_ENV = "PLAYWRIGHT_BROWSERS_PATH"
_BROWSERS_FOLDER = "browsers"


def is_windows() -> bool:
    return sys.platform == "win32"


def config_dir() -> Path:
    """The per-user configuration directory of the Articles and Telegram tabs (the Telegram credentials)."""
    return Path(os.environ.get("XDG_CONFIG_HOME") or fallback_base_dir("config")) / APP_ID


def data_dir() -> Path:
    """The per-user data directory (the history, the Telegram session and channels, a Chromium that was downloaded)."""
    return Path(os.environ.get("XDG_DATA_HOME") or fallback_base_dir("data")) / APP_ID


def install_dir() -> Path:
    """The folder that holds the virtual environment: /opt/textrium, the Windows install folder or a checkout."""
    return Path(sys.prefix).parent


def bundled_browsers_dir() -> Path | None:
    """The Chromium that the installation carries (``browsers`` beside the virtual environment), if there is one."""
    folder = install_dir() / _BROWSERS_FOLDER
    return folder if folder.is_dir() and any(folder.iterdir()) else None


def user_browsers_dir() -> Path:
    """Where a Chromium that the user downloaded from the program goes when the installation itself is read-only."""
    return data_dir() / _BROWSERS_FOLDER
