# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Which job each tool was in the middle of, so that one the power cut short is offered again at the next start.

A tool writes a short note when it starts a job and takes it away when the job ends in any way the program itself
saw: done, failed or stopped by the user. A note that is still there when the program starts was therefore left by a
job that nobody ended: the power went, the system crashed, or the user quit in the middle of it. The note holds what
the tool needs to offer that job again (which file, which folder, which links). The work the job had done is kept by
the job itself (its progress file, its journal, its ``.part`` files); this note only says where to look.

It imports nothing of the application but the data folder, so every layer may use it.
"""

from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path

from atomic_file import write_atomically
from config import pending_dir


def _path(tool: str) -> Path:
    return Path(pending_dir()) / f"{tool}.json"


def begin(tool: str, data: dict) -> None:
    """Note that *tool* started a job described by *data* (anything that JSON can hold).

    A note that cannot be written is not an error: the job goes on, it just cannot be offered again after a cut.
    """
    with contextlib.suppress(OSError, TypeError, ValueError):
        write_atomically(_path(tool), json.dumps({"tool": tool, "job": data}, ensure_ascii=False))


def finish(tool: str) -> None:
    """Take away the note of *tool*: its job ended (or the user chose to forget it)."""
    with contextlib.suppress(OSError):
        _path(tool).unlink()


def interrupted(tool: str) -> dict | None:
    """The job that *tool* left unfinished, as it was given to ``begin``, or None when there is none.

    A note that cannot be read (it is damaged) counts as none, and is taken away.
    """
    path = _path(tool)
    try:
        note = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        finish(tool)
        return None
    job = note.get("job") if isinstance(note, dict) and note.get("tool") == tool else None
    if isinstance(job, dict):
        return job
    finish(tool)
    return None


def forget_all() -> None:
    """Take away every note (used by tests)."""
    folder = Path(pending_dir())
    for note in folder.glob("*.json") if folder.is_dir() else ():
        with contextlib.suppress(OSError):
            os.remove(note)
