# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The PDF tab: choose a book, extract it, resume it.

Handles UI only; all extraction logic lives in core/book. The extraction itself runs on a worker thread; its progress
and completion are handed back to the main thread with GLib.idle_add(), because GTK widgets may only be touched there.
"""

from __future__ import annotations

import os
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk

import pending
import settings as app_settings
from config import PDF_SUPPORTED_EXT
from core.book import BookRequest, CancelledError, find_saved_job, pdf_page_count, run_book_extraction
from history_store import LocalHistory, new_local_entry
from tools import PDF
from ui import dialogs, file_dialogs, saved_settings
from ui.language_selector import LanguageSelector
from ui.ocr_settings import present_ocr_settings
from ui.page_selection import PageSelectionDialog
from ui.pdf_tab import job_setup
from ui.pdf_tab.done_view import DonePage
from ui.pdf_tab.options import BookOptions
from ui.pdf_tab.progress_view import ProgressCard
from ui.pdf_tab.source_rows import SourceRows
from ui.widgets import (
    add_file_drop_target, centered_row, pill_button, scrolled_clamp, set_button_text, status_page,
)

# The three pages of the tab; exactly one is shown at a time (see PdfTab._set_mode).
_MODE_SELECT, _MODE_PROGRESS, _MODE_DONE = "select", "progress", "done"
_START_LABEL = "Start extraction"
_RESTART_LABEL = "Start over"


def _describe_done(result) -> str:
    """The line of the history for an extraction that finished."""
    parts = [f"{result.total_pages} pages"]
    if result.ocr_pages:
        parts.append(f"{result.ocr_pages} via OCR")
    if result.failed_pages:
        parts.append(f"{len(result.failed_pages)} unreadable")
    return " \u00b7 ".join(parts)


class PdfTab(Adw.Bin):
    """Embeddable PDF-extraction tab.

    It has no page-navigation chrome of its own: it lives inside the tab switcher of the main window.

    Args:
        on_open_settings: Called when the settings gear of the language row is pressed. Without it, the tab opens
            its own settings itself.
        on_settings_changed: Called when the settings change in a way that could affect which languages are
            available, so that the parent window can refresh the other tab too. Without it, only this tab is
            refreshed.
        on_running_changed: Called whenever an extraction starts or ends, so that the parent window can lock the
            settings while one runs.
        history: Where the extractions that ended are recorded (the history of this tool); None records nothing.
        on_history_recorded: Called after something was recorded, so that an open history can show it.
        on_finished: Called with a title and a text when a job ends, so that the window can tell the user (it is
            not called when the user turned the tool's notifications off, or stopped the job).
    """

    def __init__(
        self, on_settings_changed=None, on_running_changed=None, history: LocalHistory | None = None,
        on_history_recorded=None, on_open_settings=None, on_finished=None,
    ):
        super().__init__()
        self._on_finished = on_finished
        self._on_open_settings = on_open_settings
        self._on_settings_changed = on_settings_changed
        self._on_running_changed = on_running_changed
        self._history = history
        self._on_history_recorded = on_history_recorded
        # The PDF and the output folder of the extraction under way, as they were when it started.
        self._job: tuple[str, str] | None = None

        self._pdf_path: str | None = None
        self._output_dir: str | None = None
        self._page_count: int | None = None
        self._excluded_pages: set[int] = set()
        # Progress data of an interrupted job for this PDF, if there is one to resume.
        self._resume_data: dict | None = None
        self._cancel_event = threading.Event()
        self._is_running = False

        self._build_layout()
        self._set_mode(_MODE_SELECT)

    # --- Public interface (used by the main window) ---

    def is_running(self) -> bool:
        """Return True while an extraction is in progress.

        The main window checks this before quitting, so that the user is not caught by a silent, unwarned exit.
        """
        return self._is_running

    def set_settings_enabled(self, enabled: bool) -> None:
        """Enable or disable the settings gear of the language selector."""
        self._language.set_settings_enabled(enabled)

    def refresh_languages(self) -> None:
        """Reload the language list; called after the settings change the source or download/delete a language."""
        self._language.refresh()

    def use_history_entry(self, entry) -> bool:
        """Open the PDF of an entry of the history again (an interrupted extraction of it offers to resume).

        Not while an extraction is running. Returns whether it was opened.
        """
        if self._is_running:
            self._toast("An extraction is already running \u2014 stop it first")
            return False
        if not os.path.isfile(entry.source):
            self._toast("That PDF is no longer there")
            return False
        self._set_pdf(entry.source)
        return True

    # --- Layout ---

    def _build_layout(self) -> None:
        self._toast_overlay = Adw.ToastOverlay()
        self.set_child(self._toast_overlay)
        scroll, clamp = scrolled_clamp(maximum_size=620, tightening_threshold=480)
        self._toast_overlay.set_child(scroll)

        self._outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self._outer.set_margin_top(6)
        clamp.set_child(self._outer)
        add_file_drop_target(self, self._on_drop)

        self._build_empty_state()
        self._build_file_group()
        self._build_start_controls()
        self._progress_card = ProgressCard(on_stop=self._on_stop)
        self._outer.append(self._progress_card)
        self._done_page = DonePage(on_new_book=self._on_new_book, on_error=self._toast)
        self._outer.append(self._done_page.widget)

    def _build_empty_state(self) -> None:
        self._intro_page = status_page(
            "x-office-document-symbolic", "Choose a PDF file",
            "Drag a PDF here or press the button below\n"
            "Native text pages are extracted directly — "
            "scanned pages are converted to images and OCR\u2019d\n"
            "Set \u201cForce image mode\u201d to On to OCR every page regardless",
        )
        self._outer.append(self._intro_page)
        self._choose_box = centered_row(
            pill_button("Open PDF…", "document-open-symbolic", self._on_choose_pdf, suggested=True)
        )
        self._outer.append(self._choose_box)

    def _build_file_group(self) -> None:
        self._file_group = Adw.PreferencesGroup()
        self._outer.append(self._file_group)

        self._source = SourceRows(
            on_change_pdf=self._on_choose_pdf, on_change_output=self._on_choose_output,
            on_reset_output=self._on_reset_output, on_choose_pages=self._on_choose_pages,
        )
        self._source.set_reset_visible(bool(app_settings.get(saved_settings.PDF_OUTPUT_DIR, "")))
        self._source.add_to(self._file_group)

        self._language = LanguageSelector(
            PDF, "OCR language", self._on_open_ocr_settings,
            subtitle="Applied to scanned pages only — text pages are extracted directly",
        )
        self._file_group.add(self._language.row)

        self._options = BookOptions(on_image_mode_changed=self._show_image_mode_effect)
        self._options.add_to(self._file_group)
        # The rows end up in this order: source rows, language, format, numbers, contrast, image mode.

    def _build_start_controls(self) -> None:
        self._resume_banner = Adw.Banner(button_label="Resume")
        self._resume_banner.connect("button-clicked", lambda *_: self._on_start(resume=True))
        self._outer.append(self._resume_banner)

        self._start_button = pill_button(
            _START_LABEL, "media-playback-start-symbolic", self._on_start_clicked, suggested=True,
        )
        self._start_button.set_halign(Gtk.Align.CENTER)
        self._outer.append(self._start_button)

    def _show_image_mode_effect(self, choice) -> None:
        """Show on the language row how the selected image mode affects it."""
        self._language.set_subtitle(choice.language_subtitle)

    def _set_mode(self, mode: str) -> None:
        """Show the widgets that belong to *mode* and hide all others."""
        has_pdf = bool(self._pdf_path)
        selecting = mode == _MODE_SELECT
        show_empty = selecting and not has_pdf
        self._intro_page.set_visible(show_empty)
        self._choose_box.set_visible(show_empty)
        self._file_group.set_visible(selecting and has_pdf)
        self._resume_banner.set_revealed(selecting and self._resume_data is not None)
        self._start_button.set_visible(selecting and has_pdf)
        self._progress_card.set_visible(mode == _MODE_PROGRESS)
        self._done_page.set_visible(mode == _MODE_DONE)

    def _set_running(self, running: bool) -> None:
        """Record whether an extraction is running and tell the parent window."""
        self._is_running = running
        if running and self._job is not None:
            # Noted on the disk for as long as the job lasts: a note still there at the next start means a power cut
            # (or a quit in the middle of it) ended it, and the book is offered again with its saved progress.
            pending.begin(PDF, {"pdf": self._job[0], "output_dir": self._job[1]})
        elif not running:
            pending.finish(PDF)
        if self._on_running_changed:
            self._on_running_changed()

    def _toast(self, message: str) -> None:
        dialogs.show_toast(self._toast_overlay, message)

    # --- Settings ---

    def _on_open_ocr_settings(self, *_) -> None:
        if self._on_open_settings is not None:
            self._on_open_settings()
            return
        present_ocr_settings(
            self.get_root(), PDF, on_changed=self._on_settings_changed or self.refresh_languages,
            history=self._history,
        )

    # --- Choosing the PDF ---

    def _on_drop(self, _target, value, _x, _y) -> bool:
        """Accept a dropped PDF file; return whether the drop was accepted."""
        if self._is_running:
            self._toast("An extraction is already running \u2014 stop it first")
            return False
        if isinstance(value, Gio.File):
            path = value.get_path()
            if path and os.path.splitext(path)[1].lower() in PDF_SUPPORTED_EXT:
                self._set_pdf(path)
                return True
        self._toast("Unsupported file — please use a PDF")
        return False

    def _on_choose_pdf(self, *_) -> None:
        pdf_filter = file_dialogs.make_filter(
            "PDF files", mime_types=["application/pdf"], patterns=["*.pdf"], suffixes=PDF_SUPPORTED_EXT,
        )
        file_dialogs.open_file(
            self.get_root(), "Open PDF file", [pdf_filter], self._set_pdf,
            # For example a network location opened through the file portal, which has no local path.
            on_not_local=lambda: self._toast("Please choose a PDF stored on this computer"),
        )

    def _set_pdf(self, path: str) -> None:
        self._pdf_path = path
        self._output_dir = self._remembered_output_dir() or os.path.dirname(os.path.abspath(path)) or None
        # Keep the reset button in step with the stored setting, including when the remembered folder is currently
        # unusable (the user may want to clear it).
        self._source.set_reset_visible(bool(app_settings.get(saved_settings.PDF_OUTPUT_DIR, "")))
        self._done_page.forget_result()
        self._excluded_pages = set()

        self._source.show_pdf_name(os.path.basename(path))
        try:
            self._page_count = pdf_page_count(path)
        except Exception as exc:
            # Encrypted, damaged, empty, or not really a PDF: say so and stay on the "choose a PDF" page rather than
            # offering a Start button that can only fail the same way.
            self._toast(str(exc) or "This file could not be opened as a PDF")
            self._reset()
            return
        self._source.show_pdf_details(self._describe_pdf(path))
        self._source.show_pages(self._page_count, 0)
        self._source.set_output_folder(self._output_dir or "—")
        self._check_resume(search_pdf_folder=True)
        self._set_mode(_MODE_SELECT)

    def _describe_pdf(self, path: str) -> str:
        """Return the details line of the PDF row: file size and page count."""
        details = f"{self._page_count} pages"
        try:
            size_mb = os.path.getsize(path) / (1024 * 1024)
        except OSError:
            return details
        return f"{size_mb:.1f} MB  \u2022  {details}"

    def restore_interrupted(self, job: dict) -> bool:
        """Open again the book of an extraction that a power cut (or a quit) ended, so that it can be resumed.

        Returns whether the book was opened: not when something is running already or the file is gone.
        """
        path = job.get("pdf")
        if self._is_running or not isinstance(path, str) or not os.path.isfile(path):
            return False
        self._set_pdf(path)
        return self._pdf_path == path

    def _on_new_book(self, *_) -> None:
        """Go straight to the file chooser to pick another book.

        Resetting to the empty page first and making the user click "Open PDF…" again would add a needless step
        after finishing a book.
        """
        self._reset()
        self._on_choose_pdf()

    def _reset(self) -> None:
        """Forget the current PDF and return to the empty "choose a PDF" state."""
        self._pdf_path = self._output_dir = self._page_count = None
        self._resume_data = None
        self._done_page.forget_result()
        self._excluded_pages = set()
        self._source.clear()
        self._source.show_pages(None, 0)
        self._resume_banner.set_revealed(False)
        self._set_mode(_MODE_SELECT)

    # --- Output folder ---

    def _on_choose_output(self, *_) -> None:
        initial = self._output_dir if self._output_dir and os.path.isdir(self._output_dir) else None
        file_dialogs.choose_folder(self.get_root(), "Choose output folder", initial, self._on_output_chosen)

    def _on_output_chosen(self, folder: str) -> None:
        self._output_dir = folder
        self._source.set_output_folder(folder)
        # Remembered for every book from now on, until the user picks another folder or presses the reset button.
        app_settings.set(saved_settings.PDF_OUTPUT_DIR, folder)
        self._source.set_reset_visible(True)
        self._check_resume()
        self._set_mode(_MODE_SELECT)

    def _remembered_output_dir(self) -> str | None:
        """Return the folder the user last chose, if it is still usable, else None.

        A folder that has since been deleted or unmounted (USB drive, network share, ...) falls back to saving next
        to the PDF, with a heads-up, instead of failing at the end of a long extraction.
        """
        saved = app_settings.get(saved_settings.PDF_OUTPUT_DIR, "")
        if not saved:
            return None
        if os.path.isdir(saved) and os.access(saved, os.W_OK | os.X_OK):
            return saved
        self._toast("The remembered output folder isn\u2019t available \u2014 saving next to the PDF instead")
        return None

    def _on_reset_output(self, *_) -> None:
        app_settings.remove(saved_settings.PDF_OUTPUT_DIR)
        self._source.set_reset_visible(False)
        if self._pdf_path:
            self._output_dir = os.path.dirname(os.path.abspath(self._pdf_path)) or None
            self._source.set_output_folder(self._output_dir or "\u2014")
            self._check_resume()
            self._set_mode(_MODE_SELECT)
        self._toast("Saving next to each PDF again")

    # --- Pages to extract ---

    def _on_choose_pages(self, *_) -> None:
        if not self._pdf_path or not self._page_count:
            return
        PageSelectionDialog(
            self._pdf_path, self._page_count, self._excluded_pages, on_done=self._on_pages_chosen,
        ).present(self.get_root())

    def _on_pages_chosen(self, excluded_pages: set[int]) -> None:
        self._excluded_pages = excluded_pages
        self._source.show_pages(self._page_count, len(self._excluded_pages))

    # --- Resume ---

    def _check_resume(self, search_pdf_folder: bool = False) -> None:
        """Offer to resume an interrupted job for the current PDF.

        Args:
            search_pdf_folder: Set when a book has just been opened. A job interrupted before an output folder was
                being remembered (or while a different one was) lives next to the PDF, so look there too and switch
                to that folder, rather than silently starting a second job. It is not set after the user picks a
                folder by hand, because that choice stands.
        """
        self._resume_data = None
        if not self._pdf_path:
            return
        job = find_saved_job(self._pdf_path, self._output_dir, also_search_pdf_folder=search_pdf_folder)
        if job is not None and job.output_dir != self._output_dir:
            self._output_dir = job.output_dir
            self._source.set_output_folder(job.output_dir)
        # A saved job exists for this path, but if the file itself has since been replaced with different content
        # (same name, new PDF), resuming would silently mix pages from two different documents. Discard the stale
        # progress instead of offering to resume it.
        if job is not None and job.progress.pdf_was_replaced(self._pdf_path):
            job.progress.delete()
            job = None

        if job is None:
            set_button_text(self._start_button, _START_LABEL)
            self._options.load_remembered()
            return
        self._offer_resume(job.progress.data)

    def _offer_resume(self, data: dict) -> None:
        """Show the resume banner for the saved job described by *data* and restore its settings."""
        self._resume_data = data
        self._restore_options_from_job(data)
        total = data.get("total_pages") or self._page_count or 0
        done = data.get("completed_pages", 0)
        self._resume_banner.set_title(
            f"Interrupted at page {done} of {total} \u2014 Resume uses the "
            "original settings; use \u201cStart over\u201d to change them"
            if total else
            "Interrupted before analysis completed \u2014 you can resume"
        )
        set_button_text(self._start_button, _RESTART_LABEL)

    def _restore_options_from_job(self, data: dict) -> None:
        """Make the options, the language and the excluded pages match those of the saved job."""
        self._options.load_from_job(data)
        saved_lang = data.get("lang")
        if saved_lang:
            self._language.select_code(saved_lang)
        saved_excluded = data.get("excluded_pages")
        if saved_excluded is not None:
            self._excluded_pages = set(saved_excluded)
            self._source.show_pages(self._page_count, len(self._excluded_pages))

    # --- Starting an extraction ---

    def _on_start_clicked(self, *_) -> None:
        if self._resume_data is not None:
            dialogs.confirm(
                self.get_root(), "Start over?",
                "Saved progress will be deleted and extraction restarts from page 1.",
                accept_id="restart", accept_label=_RESTART_LABEL, on_accept=lambda: self._on_start(resume=False),
            )
            return
        # A brand-new run overwrites its output files. If some already exist (a previous extraction of this book, or
        # an unrelated file that just shares the name), never replace them without asking.
        existing = job_setup.existing_outputs(self._pdf_path, self._output_dir, self._options.output_format)
        if existing:
            self._confirm_replace(existing)
            return
        self._on_start(resume=False)

    def _confirm_replace(self, existing: list[str]) -> None:
        """Ask before overwriting the output files that already exist; *existing* holds their names."""
        names = "\n".join(f"\u2022 {name}" for name in existing)
        dialogs.confirm(
            self.get_root(),
            "Replace existing file?" if len(existing) == 1 else "Replace existing files?",
            f"This folder already contains:\n{names}\n\n"
            "Starting will replace it. To keep it, cancel and choose another output folder, "
            "or move or rename the file first.",
            accept_id="replace", accept_label="Replace", on_accept=lambda: self._on_start(resume=False),
        )

    def _on_start(self, resume: bool) -> None:
        """Validate the settings and start the extraction on a worker thread; *resume* continues the saved job."""
        if not self._pdf_path:
            return
        problem = job_setup.problem_blocking_start(
            self._options.image_mode, self._language.has_languages, self._page_count, len(self._excluded_pages),
        )
        if problem:
            self._toast(problem)
            return
        output_dir = self._output_dir or os.path.dirname(os.path.abspath(self._pdf_path))
        if not job_setup.output_folder_is_usable(output_dir):
            self._toast(f"Can\u2019t save to \u201c{output_dir}\u201d \u2014 choose another output folder")
            return

        request = job_setup.build_request(
            self._pdf_path, output_dir, self._language.selected_code(), self._options, self._excluded_pages,
        )
        self._job = (self._pdf_path, output_dir)
        saved_settings.ocr_set(PDF, saved_settings.LAST_OCR_LANG, request.settings.lang)
        # A fresh event per run, so that a Stop pressed during an earlier run cannot cancel this one.
        self._cancel_event = threading.Event()
        self._set_running(True)
        self._progress_card.start(os.path.basename(self._pdf_path))
        self._set_mode(_MODE_PROGRESS)
        threading.Thread(
            target=self._worker, args=(request, resume, self._cancel_event), daemon=True,
        ).start()

    def _worker(self, request: BookRequest, resume: bool, cancel_event: threading.Event) -> None:
        """Run the extraction (on the worker thread) and report the outcome to the main thread."""
        try:
            result = run_book_extraction(request, self._progress_cb, cancel_event, resume=resume)
            GLib.idle_add(self._on_book_done, result, request.paths.output_dir)
        except CancelledError:
            GLib.idle_add(self._on_book_cancelled)
        except Exception as exc:
            GLib.idle_add(self._on_book_error, str(exc))

    def _on_stop(self, *_) -> None:
        self._cancel_event.set()
        self._progress_card.show_stopping()

    # --- The history ---

    def _can_be_resumed(self) -> str:
        """The end of the line of the history of an extraction that did not finish: it left progress to go on from."""
        return " \u00b7 can be resumed" if self._resume_data is not None else ""

    def _describe_stopped(self) -> str:
        """The line of the history for an extraction the user stopped: how far it got."""
        data = self._resume_data
        total = (data.get("total_pages") or self._page_count or 0) if data else 0
        where = f" at page {data.get('completed_pages', 0)} of {total}" if data and total else ""
        return f"Stopped{where}{self._can_be_resumed()}"

    def _record(self, outcome: str, summary: str, outputs: tuple[str, ...] = ()) -> None:
        """Keep a line of the history for the extraction that just ended."""
        job, self._job = self._job, None
        if job is None or self._history is None or not saved_settings.history_enabled(PDF):
            return
        pdf_path, output_dir = job
        self._history.add(
            new_local_entry(pdf_path, output_dir, outputs, outcome, summary), saved_settings.history_keep(PDF),
        )
        if self._on_history_recorded:
            self._on_history_recorded()

    # --- Progress and completion (called on the main thread) ---

    def _progress_cb(self, kind: str, *args) -> None:
        """Receive a progress event from the worker thread and queue it for the main thread."""
        GLib.idle_add(self._on_progress_event, kind, *args)

    def _on_progress_event(self, kind: str, *args) -> bool:
        """Pass a queued progress event to the progress card; runs once, on the main thread."""
        self._progress_card.update(kind, *args)
        return GLib.SOURCE_REMOVE

    def _on_book_done(self, result, output_dir: str) -> bool:
        self._set_running(False)
        self._resume_data = None
        self._done_page.show_result(result, output_dir)
        self._set_mode(_MODE_DONE)
        self._toast("Book extracted successfully ✓")
        outputs = tuple(path for path in (result.txt_path, result.pdf_path) if path)
        self._tell_finished("PDF extraction finished", _describe_done(result))   # before _record forgets the job
        self._record("done", _describe_done(result), outputs)
        return GLib.SOURCE_REMOVE

    def _tell_finished(self, headline: str, detail: str) -> None:
        """Tell the user that the extraction ended, if this tool's switch for that is on (see ui.notifications)."""
        if self._on_finished is None or not saved_settings.notify_when_done(PDF):
            return
        name = os.path.basename(self._job[0]) if self._job else ""
        self._on_finished(f"Textrium: {headline}", f"{name} \u00b7 {detail}" if name else detail)

    def _on_book_cancelled(self) -> bool:
        self._set_running(False)
        self._check_resume()
        self._set_mode(_MODE_SELECT)
        self._toast("Stopped — progress saved, you can resume at any time")
        self._record("stopped", self._describe_stopped())
        return GLib.SOURCE_REMOVE

    def _on_book_error(self, message: str) -> bool:
        self._set_running(False)
        self._check_resume()
        self._set_mode(_MODE_SELECT)
        self._tell_finished("PDF extraction failed", message)
        self._record("error", f"Error: {message}{self._can_be_resumed()}")
        # Only promise a Resume if there really is a saved job: failures before the first page (unreadable PDF, no
        # usable text, folder not writable, ...) leave nothing to resume.
        suffix = "\n\nProgress was saved — press Resume to try again." if self._resume_data is not None else ""
        dialogs.show_message_dialog(self.get_root(), "Extraction error", f"{message}{suffix}")
        return GLib.SOURCE_REMOVE
