# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Articles and Telegram tabs of Textrium: saving web articles as Markdown files from their links, and the
messages and files of Telegram channels.

Everything runs on your own computer. The article engine is in ``web.core``, the Telegram archiver in
``web.telegram`` and the graphical interface in ``web.gui``. The windows around the tabs (the main window, the menu,
the welcome guide) belong to Textrium itself, in ``ui``.
"""

from config import APP_ID, VERSION as __version__

__all__ = ["APP_ID", "__version__"]
