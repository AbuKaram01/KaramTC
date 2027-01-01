# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Writing a file so that a power cut leaves either the old file or the whole new one, never half of it.

The content goes to a temporary file of its own next to the target, is forced onto the disk, and only then takes the
place of the target in one step. The folder is synced afterwards, so that the new name survives the cut as well. It
imports nothing of the application, so every layer may use it.
"""

from __future__ import annotations

import contextlib
import os
import threading
import time
from pathlib import Path

# Windows refuses to replace a file that another program (or a reader of ours) has open at that very moment, and gives
# it back a moment later. So a replacement is tried a few times before it is given up.
_REPLACE_ATTEMPTS = 8
_REPLACE_WAIT = 0.02  # seconds, times the number of the attempt


def fsync_folder(folder: str | os.PathLike) -> None:
    """Force the names in a folder onto the disk (where the system can: Windows cannot, and nothing is lost there)."""
    descriptor = None
    try:
        descriptor = os.open(folder, os.O_RDONLY)
        os.fsync(descriptor)
    except (OSError, AttributeError):
        pass
    finally:
        if descriptor is not None:
            with contextlib.suppress(OSError):
                os.close(descriptor)


def _retries_replacement() -> bool:
    """Whether a refused replacement is tried again (Windows, where the refusal lasts a moment)."""
    return os.name == "nt"


def replace_file(source: str | os.PathLike, target: str | os.PathLike) -> None:
    """Move *source* over *target* in one step, trying again for a moment where the system says \"in use\" (Windows).

    Raises:
        OSError: The file could not be replaced.
    """
    for attempt in range(1, _REPLACE_ATTEMPTS + 1):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if not _retries_replacement() or attempt == _REPLACE_ATTEMPTS:
                raise
            time.sleep(_REPLACE_WAIT * attempt)


def fsync_file(path: str | os.PathLike) -> None:
    """Force the content of an existing file onto the disk."""
    with open(path, "rb+") as handle:
        handle.flush()
        os.fsync(handle.fileno())


def write_atomically(path: str | os.PathLike, content: str | bytes, encoding: str = "utf-8") -> None:
    """Replace the file at *path* with *content* (text or bytes) so that it is never seen half written.

    Raises:
        OSError: The file could not be written; the old one, if there was one, is untouched.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    # A name of its own for each writer, so that two threads writing the same file never share a temporary one.
    temporary = target.with_name(f"{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    data = content.encode(encoding) if isinstance(content, str) else content
    try:
        with open(temporary, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        replace_file(temporary, target)
    except BaseException:
        with contextlib.suppress(OSError):
            temporary.unlink()
        raise
    fsync_folder(target.parent)


def remove_leftover_temporaries(path: str | os.PathLike) -> None:
    """Delete the temporary files that a write of *path* left behind when the program was cut off in the middle of it."""
    target = Path(path)
    for leftover in target.parent.glob(f"{glob_escape(target.name)}.*.tmp"):
        with contextlib.suppress(OSError):
            leftover.unlink()


def glob_escape(name: str) -> str:
    """*name* with the characters that a glob pattern would read as wildcards made literal."""
    return "".join(f"[{character}]" if character in "*?[" else character for character in name)
