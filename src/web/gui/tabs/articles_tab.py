# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Articles tab: the links of the articles to save, the Start/Stop button and the results."""

from pathlib import Path

from gi.repository import Adw, Gtk

import pending
from tools import ARTICLES

from ...config import AppConfig
from ...core import ScrapeStatus
from ...core.history import ArticleHistory, HistoryEntry, new_entry
from ..form import LinkForm
from ..presentation import finish_headline, finish_notification, job_outcome
from ..request import ScrapeRequest
from ..results import ResultsView
from ..worker import ScrapeWorker
from .base import Host, show_start, show_stop, tab_page


class ArticlesTab(Adw.Bin):
    """Saves the articles whose links the user adds. ``on_history_recorded`` is told when a job was recorded."""

    def __init__(self, host: Host, history: ArticleHistory, on_history_recorded):
        super().__init__()
        self._host = host
        self._history = history
        self._on_history_recorded = on_history_recorded
        self._worker: ScrapeWorker | None = None
        self._request: ScrapeRequest | None = None

        self._form = LinkForm(notify=host.notify)
        self._results = ResultsView(on_open_folder=lambda: host.open_folder(str(self._form.output_dir)))
        self._action_button = Gtk.Button(halign=Gtk.Align.CENTER)
        self._action_button.connect("clicked", lambda _button: self._on_action_clicked())
        show_start(self._action_button)
        self.set_child(tab_page([self._form, self._action_button, self._results]))

    @property
    def running(self) -> bool:
        return self._worker is not None

    def cancel(self) -> None:
        """Stop the job that is running, if any (used when the window is closed)."""
        if self._worker is not None:
            self._worker.cancel()

    def use_history_entry(self, entry: HistoryEntry) -> bool:
        """Put an entry of the history back in the form. Not while a job is running."""
        if self._worker is not None:
            self._host.notify("Wait for the current job to finish.")
            return False
        self._form.set_fields(entry.urls, Path(entry.output_dir))
        return True

    def restore_interrupted(self, job: dict) -> bool:
        """Put the links of a job that a power cut (or a quit) ended back in the form. Not while a job is running.

        Running it again skips the articles that were saved already, so nothing is fetched twice.
        """
        urls, folder = job.get("urls"), job.get("output_dir")
        if self._worker is not None or not isinstance(folder, str) or not isinstance(urls, list):
            return False
        urls = [url for url in urls if isinstance(url, str)]
        if not urls:
            return False
        self._form.set_fields(urls, Path(folder))
        return True

    # --- Running a job ---

    def _on_action_clicked(self) -> None:
        if self._worker is None:
            self._start()
        else:
            self._stop()

    def _start(self) -> None:
        request = self._form.build_request()
        if request is None:
            return
        self._request = request
        # Noted for as long as the job lasts: a note still there at the next start means a power cut (or a quit)
        # ended it, and its links are put back in the form (what was saved already is skipped when it runs again).
        pending.begin(ARTICLES, {"urls": list(request.urls), "output_dir": str(request.output_dir)})
        self._form.set_busy(True)
        self._results.start()
        show_stop(self._action_button)
        self._worker = ScrapeWorker(request, self._results.add, self._on_finished)
        self._worker.start()

    def _stop(self) -> None:
        self._worker.cancel()
        self._action_button.set_sensitive(False)
        self._results.show_stopping()

    def _on_finished(self, error: str | None) -> None:
        cancelled = self._worker.cancelled
        headline = finish_headline(cancelled, error)
        self._worker = None
        pending.finish(ARTICLES)
        self._form.set_busy(False)
        show_start(self._action_button)
        self._results.finish(headline)
        config = AppConfig.load()
        self._record_in_history(config, job_outcome(cancelled, error))
        if config.notify_when_done:
            self._host.notify_finished(*finish_notification(headline, self._results.counts))

    def _record_in_history(self, config: AppConfig, outcome: str) -> None:
        counts = self._results.counts
        if not config.history_enabled or sum(counts.values()) == 0:
            return
        request = self._request
        entry = new_entry(
            request.urls, str(request.output_dir),
            counts[ScrapeStatus.SAVED], counts[ScrapeStatus.SKIPPED], counts[ScrapeStatus.FAILED], outcome,
        )
        self._history.add(entry, config.history_keep)
        self._on_history_recorded()
