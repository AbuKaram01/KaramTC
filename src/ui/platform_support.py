# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Access to the helpers that only exist on Windows."""

import sys


def windows_support():
    """Return the ``winsupport`` module on Windows, and None elsewhere.

    The Linux packages do not carry ``winsupport.py``, so it is imported only where it is needed.
    """
    if sys.platform != "win32":
        return None
    import winsupport

    return winsupport
