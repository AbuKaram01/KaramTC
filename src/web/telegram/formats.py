# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The file formats offered when only some files are to be saved, and what a choice of them means.

No GUI here: the dialog shows the groups and the user ticks formats; this module knows which extensions each format
stands for, reads what a user types for a format that is not offered, and keeps the selection.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class Format:
    label: str  # what the user reads
    extensions: tuple[str, ...]  # lower case, without the dot; ticking the format chooses all of them

    @property
    def shown(self) -> str:
        return "  ".join(f".{extension}" for extension in self.extensions)


GROUPS: tuple[tuple[str, tuple[Format, ...]], ...] = (
    ("Documents", (
        Format("PDF", ("pdf",)),
        Format("Word", ("doc", "docx")),
        Format("Excel and tables", ("xls", "xlsx", "csv")),
        Format("PowerPoint", ("ppt", "pptx")),
        Format("Text", ("txt", "rtf", "md")),
        Format("E-books", ("epub", "mobi", "azw3", "fb2")),
        Format("OpenDocument", ("odt", "ods", "odp")),
    )),
    ("Images", (
        Format("JPEG (photos)", ("jpg", "jpeg")),
        Format("PNG", ("png",)),
        Format("GIF", ("gif",)),
        Format("WebP (and stickers)", ("webp",)),
        Format("Other images", ("bmp", "tif", "tiff", "svg", "heic")),
    )),
    ("Video", (
        Format("MP4", ("mp4", "m4v")),
        Format("MKV", ("mkv",)),
        Format("AVI", ("avi",)),
        Format("MOV", ("mov",)),
        Format("WebM", ("webm",)),
        Format("Other video", ("3gp", "wmv", "flv")),
    )),
    ("Audio", (
        Format("MP3", ("mp3",)),
        Format("Voice messages and Opus", ("ogg", "oga", "opus")),
        Format("M4A and AAC", ("m4a", "aac")),
        Format("FLAC", ("flac",)),
        Format("WAV", ("wav",)),
    )),
    ("Archives", (
        Format("ZIP", ("zip",)),
        Format("RAR", ("rar",)),
        Format("7-Zip", ("7z",)),
        Format("TAR and compressed", ("tar", "gz", "tgz", "bz2", "xz")),
    )),
    ("Programs and disks", (
        Format("Android (APK)", ("apk", "xapk")),
        Format("Windows", ("exe", "msi")),
        Format("Linux packages", ("deb", "rpm", "appimage")),
        Format("Disk images", ("iso", "img", "dmg")),
    )),
)

ALL_FORMATS = tuple(format_ for _title, formats in GROUPS for format_ in formats)
KNOWN = frozenset(extension for format_ in ALL_FORMATS for extension in format_.extensions)

_VALID = re.compile(r"^[\w+-]{1,20}$")
_SEPARATORS = re.compile(r"[,\s;\u060c\u061b]+")  # a comma, a space, a semicolon, and their Arabic forms


def read_typed(text: str) -> tuple[list[str], list[str]]:
    """The formats in ``text`` (``epub, .djvu mobi``) as lower case names without dots, in the order typed and
    without repeats, and the pieces that cannot be the end of a file name (a slash, a very long word...)."""
    accepted: list[str] = []
    ignored: list[str] = []
    for piece in _SEPARATORS.split(text.strip().lower()):
        name = piece.lstrip(".")
        if not name:
            continue
        if not _VALID.match(name):
            ignored.append(piece)
        elif name not in accepted:
            accepted.append(name)
    return accepted, ignored


def join_types(types: Iterable[str]) -> str:
    """Formats as they are kept in the settings file: ``jpg,mp4,pdf``."""
    return ",".join(sorted(set(types)))


def split_types(text: str) -> frozenset[str]:
    """The formats of a settings value written by ``join_types`` (anything unreadable in it is left out)."""
    return frozenset(read_typed(text)[0])


class TypeSelection:
    """The formats ticked so far, and the formats the user added that are not in the list.

    ``selected`` is what the archiver is given; empty means every kind of file. A format typed by the user stays
    offered afterwards (under "My types"), ticked or not, until the user removes it.
    """

    def __init__(self, selected: Iterable[str] = (), extras: Iterable[str] = ()):
        self._selected = {name for name in selected if _VALID.match(name)}
        self._extras = {name for name in (*extras, *self._selected) if _VALID.match(name) and name not in KNOWN}

    @property
    def selected(self) -> frozenset[str]:
        return frozenset(self._selected)

    @property
    def extras(self) -> tuple[str, ...]:
        """The formats the user added, in alphabetical order."""
        return tuple(sorted(self._extras))

    def is_checked(self, format_: Format) -> bool:
        return all(extension in self._selected for extension in format_.extensions)

    def is_partly_checked(self, format_: Format) -> bool:
        """Some of the format's extensions are chosen (for example only ``epub`` of the e-books), not all."""
        chosen = [extension in self._selected for extension in format_.extensions]
        return any(chosen) and not all(chosen)

    def set_checked(self, format_: Format, checked: bool) -> None:
        for extension in format_.extensions:
            (self._selected.add if checked else self._selected.discard)(extension)

    def is_extra_checked(self, name: str) -> bool:
        return name in self._selected

    def set_extra_checked(self, name: str, checked: bool) -> None:
        (self._selected.add if checked else self._selected.discard)(name)

    def add(self, text: str) -> tuple[list[str], list[str]]:
        """Tick what the user typed, offering the formats that are not in the list. Returns what was understood and
        what was not."""
        accepted, ignored = read_typed(text)
        for name in accepted:
            self._selected.add(name)
            if name not in KNOWN:
                self._extras.add(name)
        return accepted, ignored

    def forget(self, name: str) -> None:
        """Stop offering a format the user added (and stop choosing it)."""
        self._extras.discard(name)
        self._selected.discard(name)

    def clear(self) -> None:
        self._selected.clear()

    def summary(self) -> str:
        """What the row of the form says: ``All types``, or the first few formats and how many more."""
        if not self._selected:
            return "All types"
        shown: list[str] = []
        covered: set[str] = set()
        for format_ in ALL_FORMATS:
            if self.is_checked(format_):
                shown.append(format_.extensions[0])
                covered.update(format_.extensions)
        shown.extend(sorted(self._selected - covered))
        text = ", ".join(shown[:3])
        return f"{text} +{len(shown) - 3}" if len(shown) > 3 else text
