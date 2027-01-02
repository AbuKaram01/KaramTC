# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The settings dialog of an OCR tool: "PDF Settings" and "Image Settings".

The PDF and the Image tool each have their own: their own language source, CPU usage and recognition engine choices
(the PDF one also the page images), and their own history. Only the language data itself is shared, since it is
downloaded once and lies on the disk for both. Everything is persisted through settings.py as soon as it changes.
"""

from __future__ import annotations

import gi

gi.require_version("Adw", "1")
from gi.repository import Adw

from providers.engine_settings import SYSTEM_LANG_SOURCE
from tools import PDF, label
from ui.history_settings import history_group
from ui.notify_settings import notifications_group
from ui.ocr_settings.engine_group import EngineGroup
from ui.ocr_settings.groups import LanguageSourceGroup, PageImagesGroup, PerformanceGroup
from ui.ocr_settings.language_manager import LanguageManagerDialog
from ui.ocr_settings.osd_offer import OsdOffer

# The settings dialog that is open for each tool, if any.
_open_dialogs: dict[str, OcrSettingsDialog] = {}


def present_ocr_settings(parent, tool: str, on_changed=None, history=None, languages_locked=None) -> None:
    """Open the settings dialog of an OCR tool over *parent*, unless its dialog is already open.

    Every entry point goes through here, so a keyboard shortcut pressed while the dialog is showing cannot stack a
    second copy on top of it.

    Args:
        parent: The widget the dialog is presented over.
        tool: The tool (PDF or Image).
        on_changed: Optional callback, passed on to the dialog (see OcrSettingsDialog).
        history: The history of the tool, for the "Clear" row of the History group.
        languages_locked: Optional function that says whether the language data is in use by a running job.
    """
    if tool in _open_dialogs:
        return

    def forget(_dialog):
        _open_dialogs.pop(tool, None)

    dialog = OcrSettingsDialog(tool, on_changed=on_changed, history=history, languages_locked=languages_locked)
    dialog.connect("closed", forget)
    _open_dialogs[tool] = dialog
    dialog.present(parent)


class OcrSettingsDialog(Adw.PreferencesDialog):
    """Preferences dialog for the language source, performance, page images, engine and history of one OCR tool.

    Args:
        tool: The tool (PDF or Image) whose settings these are.
        on_changed: Called without arguments whenever a change here could affect which languages are available to
            select: the language source changed, or a language was downloaded or deleted in the manager. The
            tabs use it to refresh their language combo.
        history: The history of the tool, for the "Clear" row of the History group.
        languages_locked: Called without arguments before the language manager opens; returns True while a job that
            uses the language data is running (the manager then stays closed, because deleting a language under a
            running job could make it fail).
    """

    def __init__(self, tool: str, on_changed=None, history=None, languages_locked=None):
        super().__init__(title=f"{label(tool)} Settings")
        self.set_search_enabled(False)
        # Larger than the libadwaita default because the dialog grew considerably once the Tesseract Options group
        # was added. The page still scrolls internally for anything beyond this size.
        self.set_content_width(560)
        self.set_content_height(720)
        self.tool = tool
        self._on_changed = on_changed
        self._languages_locked = languages_locked or (lambda: False)
        self._osd_offer = OsdOffer(self)

        page = Adw.PreferencesPage()
        self.add(page)
        self._language_source = LanguageSourceGroup(tool, self._on_source_changed, self._open_language_manager)
        self._engine = EngineGroup(tool, on_psm_changed=self._offer_osd_if_needed)
        groups = [self._language_source.group, PerformanceGroup(tool).group]
        if tool == PDF:
            groups.append(PageImagesGroup().group)
        groups.append(self._engine.group)
        groups.append(notifications_group(tool))
        groups.append(history_group(tool, history, self, self._toast))
        for group in groups:
            page.add(group)

    def _toast(self, message: str) -> None:
        self.add_toast(Adw.Toast(title=message))

    def _on_source_changed(self, _source: str) -> None:
        if self._on_changed:
            self._on_changed()
        self._offer_osd_if_needed()

    def _offer_osd_if_needed(self) -> None:
        selected = self._engine.selected_psm()
        if selected is not None:
            psm, label_text = selected
            self._osd_offer.offer_if_needed(psm, label_text, self._language_source.selected_source)

    def _open_language_manager(self) -> None:
        source = self._language_source.selected_source
        if source == SYSTEM_LANG_SOURCE:
            return
        if self._languages_locked():
            self._toast("Languages can\u2019t be changed while an extraction is running")
            return
        LanguageManagerDialog(source, on_changed=self._on_changed).present(self)
