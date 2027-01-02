# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Image tab: one picture in, its text out.

The tab switches between the form (choose an image, pick a language, extract) and the result view. OCR runs in a
worker thread; its outcome is handed back to the GTK main loop with GLib.idle_add.
"""

from __future__ import annotations

import os
import threading

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk

import pending
import settings as app_settings
from atomic_file import write_atomically
from config import PDF_SUPPORTED_EXT, PROVIDER_TESSERACT, SUPPORTED_EXT, SUPPORTED_MIME
from history_store import LocalHistory, new_local_entry
from providers.registry import run_ocr
from tools import IMAGE
from ui import dialogs, file_dialogs, saved_settings
from ui.image_tab.form import ImageForm
from ui.image_tab import recovery
from ui.image_tab.preview import build_preview_texture
from ui.image_tab.result_view import ImageResultView

# Pages of the tab's stack.
_FORM, _RESULT = "form", "result"
_BUSY_MESSAGE = "An extraction is already running \u2014 wait for it to finish"
_NOT_LOCAL_MESSAGE = "Only local files are supported"


def _describe_result(result) -> str:
    """The line of the history for an image whose text was read: how much, and how sure the engine was."""
    words = len(result.text.split())
    line = f"{words} word" + ("" if words == 1 else "s")
    if result.confidence is not None:
        line += f" \u00b7 confidence {result.confidence:.0f}%"
    return line


class ImageTab(Gtk.Stack):
    """The Image tab: choose one image, run OCR on it, then copy or save the text.

    Args:
        on_open_settings: Called when the settings gear is pressed.
        on_busy_changed: Called whenever an extraction starts or ends, so that the window can lock its settings
            meanwhile.
        show_toast: Shows a short message (the window owns the toast overlay).
        history: Where the images that were recognised are recorded (the history of this tool); None records nothing.
        on_history_recorded: Called after the history changed, so that an open history can show it.
        on_finished: Called with a title and a text when a job ends, so that the window can tell the user (it is
            not called when the user turned the tool's notifications off, or stopped the job).
    """

    def __init__(
        self, on_open_settings, on_busy_changed, show_toast, history: LocalHistory | None = None,
        on_history_recorded=None, on_finished=None,
    ):
        super().__init__()
        self._on_finished = on_finished
        self._on_busy_changed = on_busy_changed
        self._show_toast = show_toast
        self._history = history
        self._on_history_recorded = on_history_recorded
        # The image the extraction under way is for, and the line of the history of the result on show (what the
        # user saves from it is added to that line).
        self._job_image: str | None = None
        self._entry_id: str | None = None
        self._image_path: str | None = None
        self._searchable_pdf: bytes | None = None
        self._extracting = False

        self._form = ImageForm(
            on_choose_image=self._on_choose_image, on_extract=self._on_extract,
            on_open_settings=on_open_settings, on_drop=self._on_drop,
        )
        self._result = ImageResultView(
            on_new_image=self._on_new_image, on_copy=self._on_copy,
            on_save_text=self._on_save_text, on_save_pdf=self._on_save_pdf,
        )
        self.add_named(self._form.widget, _FORM)
        self.add_named(self._result, _RESULT)
        self._update_extract_button()

    # --- Public interface (used by the main window) ---

    def is_busy(self) -> bool:
        """Whether an extraction is running."""
        return self._extracting

    def set_settings_enabled(self, enabled: bool) -> None:
        """Enable or disable the settings gear of the language row."""
        self._form.language.set_settings_enabled(enabled)

    def refresh_languages(self) -> None:
        """Re-read the available languages, after the settings changed them."""
        self._form.language.refresh()
        self._update_extract_button()

    def use_history_entry(self, entry) -> bool:
        """Open the image of an entry of the history again. Not while an extraction is running."""
        if self._extracting:
            self._show_toast(_BUSY_MESSAGE)
            return False
        if not os.path.isfile(entry.source):
            self._show_toast("That image is no longer there")
            return False
        self._set_image(entry.source)
        return True

    def restore_interrupted(self, job: dict | None) -> bool:
        """Bring back what a power cut (or a quit) took from the tab: a result that was not saved, or an image that
        was being read. *job* is the note of the reading that was under way, if there was one.

        Returns whether something was brought back. Not while a reading is running.
        """
        if self._extracting:
            return False
        kept = recovery.load()
        if kept is not None:
            if os.path.isfile(kept.image):
                self._select_image(kept.image)
            else:
                self._image_path = kept.image
            self._searchable_pdf = kept.pdf
            self._result.show_result(kept.text, bool(kept.pdf), kept.confidence)
            self.set_visible_child_name(_RESULT)
            return True
        image = job.get("image") if job else None
        if isinstance(image, str) and os.path.isfile(image):
            self._select_image(image)
            return True
        return False

    # --- Choosing an image ---

    def _on_drop(self, _target, value, _x, _y) -> bool:
        if self._extracting:
            self._show_toast(_BUSY_MESSAGE)
            return False
        if isinstance(value, Gio.File):
            path = value.get_path()
            if path and os.path.splitext(path)[1].lower() in SUPPORTED_EXT:
                self._set_image(path)
                return True
        self._show_toast("Unsupported file \u2014 use JPEG, PNG, or WebP")
        return False

    def _on_choose_image(self, *_) -> None:
        if self._extracting:
            self._show_toast(_BUSY_MESSAGE)
            return
        image_filter = file_dialogs.make_filter(
            "Images (JPEG, PNG, WebP)", mime_types=SUPPORTED_MIME, suffixes=SUPPORTED_EXT,
        )
        all_filter = file_dialogs.make_filter("All files", patterns=["*"])
        file_dialogs.open_file(
            self.get_root(), "Open image", [image_filter, all_filter], self._set_image,
            on_not_local=lambda: self._show_toast(_NOT_LOCAL_MESSAGE),
        )

    def _on_new_image(self, *_) -> None:
        """Start over with a file chooser, as the PDF tab's "New book" does."""
        self._reset()
        self._on_choose_image()

    def _reset(self) -> None:
        recovery.drop()
        self._image_path = None
        self._searchable_pdf = None
        self._entry_id = None
        self._form.clear()
        self.set_visible_child_name(_FORM)

    def _set_image(self, path: str) -> None:
        recovery.drop()  # a result that was kept belongs to the image that is being replaced
        self._select_image(path)

    def _select_image(self, path: str) -> None:
        self._image_path = path
        self._searchable_pdf = None
        self._entry_id = None
        try:
            preview = build_preview_texture(path)
        except Exception:
            # A preview that cannot be built is not fatal: the image can still be extracted without one.
            preview = None
        self._form.show_image(os.path.basename(path), self._size_text(path), preview)
        self._update_extract_button()
        # Make sure the form is showing, not a stale result from a previous image.
        self.set_visible_child_name(_FORM)

    @staticmethod
    def _size_text(path: str) -> str:
        try:
            return f"{os.path.getsize(path) // 1024} KB"
        except OSError:
            # The file could have vanished (unplugged drive, network hiccup, deleted externally) between being
            # picked and landing here: show no size rather than crashing out of the whole selection flow.
            return ""

    def _update_extract_button(self) -> None:
        self._form.set_extract_enabled(self._form.language.has_languages and bool(self._image_path))

    # --- OCR extraction ---

    def _on_extract(self, *_) -> None:
        if not self._image_path or not self._form.language.has_languages or self._extracting:
            return
        self._extracting = True
        self._job_image = self._image_path
        self._entry_id = None
        recovery.drop()
        pending.begin(IMAGE, {"image": self._image_path})
        self._on_busy_changed()
        self._form.set_extract_enabled(False)
        self._form.show_progress(True)
        lang = self._form.language.selected_code()
        saved_settings.ocr_set(IMAGE, saved_settings.LAST_OCR_LANG, lang)
        # The image path is passed to the worker instead of being re-read later: should a different image become
        # selected before this finishes, the worker must still process the one that was selected here.
        threading.Thread(target=self._worker, args=(self._image_path, lang), daemon=True).start()

    def _worker(self, image_path: str, lang: str) -> None:
        """Run OCR on a worker thread; the outcome goes back to the main loop through GLib.idle_add."""
        try:
            # Always ask for a confidence score and a searchable-PDF sidecar: both come out of the same Tesseract
            # invocation as the plain text, so they cost nothing extra for a single image.
            options = saved_settings.build_ocr_options(IMAGE, want_pdf=True, want_confidence=True)
            result = run_ocr(
                image_path, PROVIDER_TESSERACT, lang, progress_cb=self._report_progress, options=options,
            )
            GLib.idle_add(self._on_ocr_done, result, None)
        except Exception as exc:
            GLib.idle_add(self._on_ocr_done, None, str(exc))

    def _report_progress(self, message: str) -> None:
        """Forward a progress message from the worker thread to the main loop."""
        GLib.idle_add(self._form.set_progress_message, message)

    def _on_ocr_done(self, result, error: str | None) -> bool:
        self._extracting = False
        pending.finish(IMAGE)
        self._on_busy_changed()
        self._form.show_progress(False)
        self._form.set_extract_enabled(True)

        if error:
            dialogs.show_error_dialog(self.get_root(), error)
            self._tell_finished("Reading the image failed", error)   # before _record forgets the image
            self._record("error", f"Error: {error}")
        elif not result or not result.text:
            self._show_toast("No text found in the image")
            self._tell_finished("No text found in the image", "")
            self._record("done", "No text found")
        else:
            self._searchable_pdf = result.pdf_bytes
            # Kept until the user saves it: the text is what the reading produced, and a power cut must not take it.
            recovery.keep(self._job_image or self._image_path or "", result.text, result.confidence, result.pdf_bytes)
            self._result.show_result(result.text, bool(result.pdf_bytes), result.confidence)
            self.set_visible_child_name(_RESULT)
            self._tell_finished("Image text ready", _describe_result(result))
            self._record("done", _describe_result(result))
        return GLib.SOURCE_REMOVE

    def _tell_finished(self, headline: str, detail: str) -> None:
        """Tell the user that the reading ended, if this tool's switch for that is on (see ui.notifications)."""
        if self._on_finished is None or not saved_settings.notify_when_done(IMAGE):
            return
        name = os.path.basename(self._job_image) if self._job_image else ""
        self._on_finished(f"Textrium: {headline}", " \u00b7 ".join(part for part in (name, detail) if part))

    # --- The history ---

    def _record(self, outcome: str, summary: str) -> None:
        """Keep a line of the history for the image that was just recognised."""
        image, self._job_image = self._job_image, None
        if image is None or self._history is None or not saved_settings.history_enabled(IMAGE):
            return
        entry = new_local_entry(image, os.path.dirname(os.path.abspath(image)), (), outcome, summary)
        self._history.add(entry, saved_settings.history_keep(IMAGE))
        self._entry_id = entry.id
        self._changed_history()

    def _remember_saved_file(self, path: str) -> None:
        """Add a file the user saved to the line of the history of the result on show, so that it can be opened."""
        if self._history is None or self._entry_id is None:
            return
        if self._history.update(self._entry_id, lambda entry: entry.with_output(path)):
            self._changed_history()

    def _changed_history(self) -> None:
        if self._on_history_recorded:
            self._on_history_recorded()

    # --- Copy / save ---

    def _suggested_name(self, suffix: str) -> str | None:
        if not self._image_path:
            return None
        return os.path.splitext(os.path.basename(self._image_path))[0] + suffix

    def _on_copy(self, *_) -> None:
        self.get_clipboard().set(self._result.text)
        self._show_toast("Text copied to clipboard")

    def _on_save_text(self, *_) -> None:
        file_dialogs.save_file(
            self.get_root(), "Save text", self._suggested_name(".txt"),
            file_dialogs.make_filter("Text files (*.txt)", mime_types=["text/plain"], suffixes=[".txt"]),
            self._write_text, on_not_local=lambda: self._show_toast(_NOT_LOCAL_MESSAGE),
        )

    def _write_text(self, path: str) -> None:
        if self._write_file(path, self._result.text, "File saved successfully \u2713"):
            self._remember_saved_file(path)
            recovery.drop()  # what was kept for a power cut is on the disk where the user wanted it now

    def _on_save_pdf(self, *_) -> None:
        if not self._searchable_pdf:
            return
        file_dialogs.save_file(
            self.get_root(), "Save searchable PDF", self._suggested_name("_searchable.pdf"),
            file_dialogs.make_filter("PDF files (*.pdf)", mime_types=["application/pdf"], suffixes=PDF_SUPPORTED_EXT),
            self._write_pdf, on_not_local=lambda: self._show_toast(_NOT_LOCAL_MESSAGE),
        )

    def _write_pdf(self, path: str) -> None:
        if self._write_file(path, self._searchable_pdf, "Searchable PDF saved \u2713"):
            self._remember_saved_file(path)
            recovery.drop()

    def _write_file(
        self, path: str, content: str | bytes, success_message: str,
    ) -> bool:
        """Write the file and say so. Returns whether it was written."""
        try:
            # Whole or not at all: a power cut in the middle must not leave half a file where a good one may have been.
            write_atomically(path, content)
        except OSError as exc:
            dialogs.show_error_dialog(self.get_root(), str(exc))
            return False
        self._show_toast(success_message)
        return True
