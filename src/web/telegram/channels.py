# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The channels a user archives, each with settings of its own, and how they are kept and turned into a run.

No GUI here: the tab shows the list and the dialog edits one entry; this module keeps the list in a file, says what
an entry means as settings for the archiver, and describes it in one line.
"""

import json
import os
import uuid
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from ..core.paths import data_dir
from .channel import ChannelError, parse_channel
from .formats import TypeSelection, read_typed
from .layout import output_paths
from .models import ArchiveSettings, SaveMode
from .period import ALL_TIME, CHOICES, CUSTOM, known_key, parse_day, period_bounds
from .words import read_words

MODES = (SaveMode.BOTH, SaveMode.TEXT, SaveMode.FILES)
MODE_LABELS = {SaveMode.BOTH: "Text and files", SaveMode.TEXT: "Text only", SaveMode.FILES: "Files only"}
_VERSION = 1


class ProfileError(ValueError):
    """What stops a channel from being run (an unusable channel name, a period that ends before it starts)."""


@dataclass(frozen=True)
class ChannelProfile:
    """One channel and everything chosen for it. The words are as the user typed them."""

    id: str  # what tells this entry from the others, whatever is changed in it
    channel: str  # username, link or number, as typed
    mode: SaveMode = SaveMode.BOTH
    period: str = ALL_TIME  # a key of ``period.CHOICES``
    period_from: str = ""  # the days of a custom range, as ``2026-12-07``
    period_to: str = ""
    file_types: frozenset[str] = frozenset()  # empty: every kind of file
    name_words: tuple[str, ...] = ()
    text_words: tuple[str, ...] = ()
    resume: bool = True
    enabled: bool = True  # whether "Start" includes it

    def with_(self, **changes) -> "ChannelProfile":
        return replace(self, **changes)


def new_profile(channel: str, **settings) -> ChannelProfile:
    return ChannelProfile(uuid.uuid4().hex, channel.strip(), **settings)


def same_channel(first: str, second: str) -> bool:
    """Whether two ways of writing a channel (``@news``, ``t.me/news``, ``news``) name the same one."""
    return _key(first) == _key(second)


def _key(text: str) -> str:
    try:
        return str(parse_channel(text)).lower()
    except ChannelError:
        return text.strip().lower()


def settings_for(profile: ChannelProfile, folder: Path, now: datetime) -> ArchiveSettings:
    """What the archiver is given for ``profile``: the files go under ``folder`` in a folder named after the channel,
    and a period like "the last 7 days" is counted back from ``now``. Raises ``ProfileError`` for what cannot run."""
    try:
        text_path, files_dir = output_paths(folder, profile.channel.strip(), profile.mode)
    except ChannelError as error:
        raise ProfileError(str(error)) from error
    since, until = period_bounds(
        profile.period, parse_day(profile.period_from), parse_day(profile.period_to), now,
    )
    mode = profile.mode
    settings = ArchiveSettings(
        channel=profile.channel.strip(),
        mode=mode,
        text_path=text_path,
        files_dir=files_dir,
        extensions=profile.file_types if mode.saves_files else frozenset(),
        name_words=profile.name_words if mode.saves_files else (),
        text_words=profile.text_words if mode.saves_text else (),
        resume=profile.resume,
        since=since,
        until=until,
    )
    problem = settings.problem()
    if problem:
        raise ProfileError(problem)
    return settings


def describe_profile(profile: ChannelProfile) -> str:
    """The one line under the channel's name in the list: what it saves, for which period, with which limits."""
    parts = [MODE_LABELS[profile.mode], _period_text(profile)]
    if profile.mode.saves_files and profile.file_types:
        parts.append(TypeSelection(profile.file_types).summary())
    if profile.mode.saves_files and profile.name_words:
        parts.append("names: " + _some(profile.name_words))
    if profile.mode.saves_text and profile.text_words:
        parts.append("words: " + _some(profile.text_words))
    return " · ".join(parts)


def _period_text(profile: ChannelProfile) -> str:
    if profile.period == CUSTOM:
        return f"{profile.period_from or '…'} to {profile.period_to or '…'}"
    return next(choice.label for choice in CHOICES if choice.key == known_key(profile.period))


def _some(words: tuple[str, ...]) -> str:
    """The first two words, and how many more there are."""
    shown = ", ".join(words[:2])
    return f"{shown} +{len(words) - 2}" if len(words) > 2 else shown


class ChannelStore:
    """The list of channels, in ``telegram_channels.json`` of the data folder."""

    def __init__(self, path: Path | None = None):
        self._path = path or data_dir() / "telegram_channels.json"

    def load(self) -> list[ChannelProfile]:
        """The channels in the order they were saved. A file that cannot be read is set aside and gives none; an entry
        that is not one (a hand-edited file) is left out; what is wrong inside an entry falls back to its default."""
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            entries = data["channels"]
            if not isinstance(entries, list):
                raise ValueError("not a list")
        except FileNotFoundError:
            return []
        except (OSError, ValueError, KeyError, TypeError):
            self._set_aside()
            return []
        profiles: list[ChannelProfile] = []
        for entry in entries:
            profile = _profile_from(entry)
            if profile is not None and all(profile.id != other.id for other in profiles):
                profiles.append(profile)
        return profiles

    def save(self, profiles: list[ChannelProfile]) -> None:
        """Write the list so that a failure half way leaves the old file. Raises ``OSError`` when it cannot."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_name(self._path.name + ".tmp")
        saved = {"version": _VERSION, "channels": [_saved(profile) for profile in profiles]}
        temporary.write_text(json.dumps(saved, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, self._path)

    def _set_aside(self) -> None:
        try:
            os.replace(self._path, self._path.with_name(self._path.name + ".broken"))
        except OSError:
            pass


def chosen_settings(profile: ChannelProfile) -> dict:
    """What was chosen for a channel (everything but who it is and whether Start includes it), as it is kept in a
    file: the history keeps this much of a run, so that the channel can be set up the same way again."""
    return {name: value for name, value in _saved(profile).items() if name not in ("id", "channel", "enabled")}


def profile_from_settings(channel: str, settings: dict) -> ChannelProfile:
    """A channel to add with the choices of ``chosen_settings``. Its id is empty: it is not in the list yet."""
    profile = _profile_from({**settings, "channel": channel}) or ChannelProfile(id="", channel=channel)
    return profile.with_(id="", enabled=True)


def _saved(profile: ChannelProfile) -> dict:
    return {
        "id": profile.id,
        "channel": profile.channel,
        "mode": profile.mode.value,
        "period": profile.period,
        "period_from": profile.period_from,
        "period_to": profile.period_to,
        "file_types": sorted(profile.file_types),
        "name_words": list(profile.name_words),
        "text_words": list(profile.text_words),
        "resume": profile.resume,
        "enabled": profile.enabled,
    }


def _profile_from(data) -> ChannelProfile | None:
    if not isinstance(data, dict):
        return None
    channel = data.get("channel")
    if not isinstance(channel, str) or not channel.strip():
        return None
    identity = data.get("id")
    return ChannelProfile(
        id=identity if isinstance(identity, str) and identity else uuid.uuid4().hex,
        channel=channel.strip(),
        mode=next((mode for mode in MODES if mode.value == data.get("mode")), SaveMode.BOTH),
        period=known_key(data["period"]) if isinstance(data.get("period"), str) else ALL_TIME,
        period_from=_day(data.get("period_from")),
        period_to=_day(data.get("period_to")),
        file_types=frozenset(read_typed(" ".join(_strings(data.get("file_types"))))[0]),
        name_words=read_words("\n".join(_strings(data.get("name_words")))),
        text_words=read_words("\n".join(_strings(data.get("text_words")))),
        resume=data["resume"] if isinstance(data.get("resume"), bool) else True,
        enabled=data["enabled"] if isinstance(data.get("enabled"), bool) else True,
    )


def _strings(value) -> list[str]:
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def _day(value) -> str:
    """A saved day, or nothing when it is not one."""
    return value if isinstance(value, str) and parse_day(value) is not None else ""


__all__ = [
    "MODES", "MODE_LABELS", "ChannelProfile", "ChannelStore", "ProfileError",
    "describe_profile", "new_profile", "same_channel", "settings_for",
]
