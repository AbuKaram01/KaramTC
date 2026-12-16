# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The names the archived files get, and what the user can type to choose which files to take."""

import mimetypes
import re

_FORBIDDEN = re.compile(r'[\x00-\x1f<>:"/\\|?*]')
_WINDOWS_RESERVED = {"con", "prn", "aux", "nul", *(f"com{n}" for n in range(1, 10)), *(f"lpt{n}" for n in range(1, 10))}
_EXTENSION = re.compile(r"\.[^\W_]{1,10}$")  # a dot and up to ten letters or digits at the very end
_MAX_NAME_BYTES = 200  # a file name may be 255 bytes on most file systems, and Arabic letters take two each


def clean_file_name(name: str, fallback: str = "file") -> str:
    """``name`` made safe to use as a file name on any system.

    Telegram lets a sender choose any file name, including ``../../something`` or ``a/b.pdf``: separators and the
    characters Windows refuses become ``_``, a leading dot (hidden files, ``..``) is dropped, and a name that is
    too long is shortened from the middle of its stem, never losing the extension.
    """
    name = _FORBIDDEN.sub("_", name).strip().lstrip(".").strip()
    stem, extension = _split_extension(name)
    if stem.lower() in _WINDOWS_RESERVED:
        stem = f"_{stem}"
    while stem and len((stem + extension).encode("utf-8")) > _MAX_NAME_BYTES:
        stem = stem[:-1]
    stem = stem.rstrip(" .")  # Windows silently drops these at the end
    return (stem + extension) if stem else fallback


def _split_extension(name: str) -> tuple[str, str]:
    """``name`` as (stem, extension); what follows a dot only counts as an extension when it looks like one."""
    match = _EXTENSION.search(name)
    return (name[: match.start()], match.group()) if match else (name, "")


def attachment_name(document, message_id: int) -> str:
    """The name Telegram gives an attachment, or ``unnamed_file_<message id>.<extension>`` when it has none."""
    for attribute in document.attributes:
        file_name = getattr(attribute, "file_name", None)
        if file_name:
            return clean_file_name(file_name, fallback=f"file_{message_id}")
    mime = (getattr(document, "mime_type", None) or "application/octet-stream").split(";")[0].strip()
    extension = (mimetypes.guess_extension(mime) or "").lstrip(".") or (mime.split("/")[-1] if "/" in mime else "bin")
    return clean_file_name(f"unnamed_file_{message_id}.{extension}")


def with_message_id(name: str, message_id: int) -> str:
    """``name`` with the message's number before the extension: how two different files of one name are told apart."""
    stem, extension = _split_extension(name)
    return clean_file_name(f"{stem}_{message_id}{extension}")
