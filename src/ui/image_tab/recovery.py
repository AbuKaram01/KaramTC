# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The text read from an image, kept on the disk until the user has saved it.

The Image tab holds one result at a time, in memory. Without this, a power cut would take a result away that the
user has not saved yet (and a reading of a large image can take a while). So the result is written when it is
ready and taken away when it is saved or replaced; at the next start the tab shows it again.

The searchable PDF goes to its own file first and the file with the text after it, so a cut in between leaves no
result rather than a result with its PDF missing. Both are written atomically.
"""

from __future__ import annotations

import contextlib
import json
from dataclasses import dataclass
from pathlib import Path

from atomic_file import write_atomically
from config import pending_dir

_FOLDER = "image-result"


@dataclass(frozen=True)
class KeptResult:
    """A result that was kept: the image it is for, its text, how sure the engine was and the searchable PDF."""

    image: str
    text: str
    confidence: float | None
    pdf: bytes | None


def _folder() -> Path:
    return Path(pending_dir()) / _FOLDER


def keep(image: str, text: str, confidence: float | None, pdf: bytes | None) -> None:
    """Write the result down. A result that cannot be written is not an error: it is just not kept."""
    folder = _folder()
    try:
        if pdf:
            write_atomically(folder / "result.pdf", pdf)
        else:
            (folder / "result.pdf").unlink(missing_ok=True)
        write_atomically(
            folder / "result.json",
            json.dumps(
                {"image": image, "text": text, "confidence": confidence, "has_pdf": bool(pdf)}, ensure_ascii=False,
            ),
        )
    except (OSError, TypeError, ValueError):
        drop()


def load() -> KeptResult | None:
    """Return the result that was kept, or None when there is none (or it is damaged, which takes it away)."""
    folder = _folder()
    try:
        note = json.loads((folder / "result.json").read_text(encoding="utf-8"))
        pdf = (folder / "result.pdf").read_bytes() if note.get("has_pdf") else None
        confidence = note.get("confidence")
        kept = KeptResult(
            str(note["image"]), str(note["text"]), float(confidence) if confidence is not None else None, pdf,
        )
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        drop()
        return None
    return kept if kept.text else None


def drop() -> None:
    """Take the kept result away (the file with the text first, so that no half of it is ever read)."""
    folder = _folder()
    for name in ("result.json", "result.pdf"):
        with contextlib.suppress(OSError):
            (folder / name).unlink()
