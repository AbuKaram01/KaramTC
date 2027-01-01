# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The settings the user can change in Articles and Telegram Settings.

They are kept with the rest of the settings of the program (``settings.py``), under keys that start with
``web_``: there is one settings file, not one for each part of the program. Reading one that is missing, or holding
the wrong kind of value (a hand-edited file), gives the default.

Not to be mixed up with ``web.core.config.ScraperConfig``: that is what the engine is told for one run, and
``AppConfig.scraper_config()`` makes it from these saved settings.
"""

from dataclasses import asdict, dataclass

import settings
from history_store import DEFAULT_HISTORY_LIMIT, MAX_HISTORY_LIMIT, MIN_HISTORY_LIMIT  # noqa: F401  (offered from here)

from .core.config import ScraperConfig

# What every key of these settings starts with in the settings file.
_KEY_PREFIX = "web_"


@dataclass
class AppConfig:
    """The user's saved settings, as one flat record.

    Use ``load()`` to read them and ``save()`` to write them all. To change a few settings from a window, prefer
    ``update_saved_config()``, which writes only those, so that edits made elsewhere are not lost.
    """

    # Where the articles are saved; empty = the default folder (Documents/Articles), chosen by the interface.
    output_dir: str = ""
    request_delay_seconds: float = 1.0
    respect_robots: bool = True
    use_browser_fallback: bool = True
    # A desktop notification when a job ends while the window is not in front. On by default: a long job is the very
    # case where nobody is watching the window.
    notify_when_done: bool = True
    # Keep a list of the jobs that ended (Menu > Articles and Telegram History), up to this many.
    history_enabled: bool = True
    history_limit: int = DEFAULT_HISTORY_LIMIT
    # Where the Telegram archives are saved (empty = the default folder, Documents/Telegram), and the file formats the
    # user added to the list of formats (``djvu,fb3``). What is saved from each channel is kept with the channel, in
    # ``telegram_channels.json`` (see ``web.telegram.channels``).
    telegram_output_dir: str = ""
    telegram_extra_types: str = ""

    @property
    def history_keep(self) -> int:
        """How many jobs to keep: the saved limit, clamped to the allowed range.

        Clamping means that a hand-edited file cannot make the history delete everything.
        """
        return min(max(self.history_limit, MIN_HISTORY_LIMIT), MAX_HISTORY_LIMIT)

    def scraper_config(self) -> ScraperConfig:
        """What the engine is told for a run, from these settings."""
        return ScraperConfig(
            request_delay_seconds=max(self.request_delay_seconds, 0.0),
            respect_robots=self.respect_robots,
            use_browser_fallback=self.use_browser_fallback,
        )

    @classmethod
    def load(cls) -> "AppConfig":
        """Return the saved settings: never raises, and never returns a value of the wrong type."""
        defaults = asdict(cls())
        return cls(**{name: settings.get(_KEY_PREFIX + name, default) for name, default in defaults.items()})

    def save(self) -> None:
        """Write all the settings."""
        for name, value in asdict(self).items():
            settings.set(_KEY_PREFIX + name, value)


def update_saved_config(**changes) -> AppConfig:
    """Change some settings and save only those. A name that is not a setting is a bug."""
    config = AppConfig.load()
    for name, value in changes.items():
        if not hasattr(config, name):
            raise AttributeError(f"{name!r} is not a setting")
        setattr(config, name, value)
        settings.set(_KEY_PREFIX + name, value)
    return config
