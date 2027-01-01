# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The "Recognition engine" group of the OCR Settings dialog.

Raw Tesseract tuning: engine mode, page segmentation, internal variables and free-form custom parameters.
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from providers.ocr_types import DEFAULT_OEM, DEFAULT_PSM, TESSERACT_TOGGLE_VARIABLES
from providers.tesseract import OEM_OPTIONS, PSM_OPTIONS, psm_index
from ui import saved_settings
from ui.widgets import string_list, switch_row

_EDGES_SCALE_RANGE = (1, 100)
_EDGES_SCALE_STEP = 1
# Position of the "Default" entry in OEM_OPTIONS, used when the saved engine mode is not in the list.
_DEFAULT_OEM_INDEX = 3


class EngineGroup:
    """Preferences group for the Tesseract engine mode, page segmentation mode and advanced options.

    Every control writes its value to the settings as soon as it changes.

    Args:
        tool: The tool (PDF or Image) whose choices these are.
        on_psm_changed: Called without arguments after a new page segmentation mode was saved.
    """

    def __init__(self, tool: str, on_psm_changed):
        self._tool = tool
        self._on_psm_changed = on_psm_changed
        self.group = Adw.PreferencesGroup(
            title="Recognition engine",
            description="Advanced Tesseract tuning \u2014 the defaults work well for most pages",
        )
        self._build_oem_row()
        self._build_psm_row()
        self.group.add(self._build_tesseract_options())
        self._build_custom_parameters()

    def selected_psm(self) -> tuple[int, str] | None:
        """Return the selected page segmentation mode as (mode number, short label), or None if nothing is selected."""
        index = self._psm_row.get_selected()
        if not 0 <= index < len(PSM_OPTIONS):
            return None
        value, label, _description = PSM_OPTIONS[index]
        return value, label

    # --- Engine mode and page segmentation ---

    def _build_oem_row(self) -> None:
        self._oem_row = Adw.ComboRow()
        self._oem_row.set_title("Engine mode (OEM)")
        self._oem_row.set_model(string_list(label for _value, label, _description in OEM_OPTIONS))
        saved = saved_settings.ocr_get(self._tool, saved_settings.OCR_OEM, DEFAULT_OEM)
        self._oem_row.set_selected(
            next((i for i, (value, _l, _d) in enumerate(OEM_OPTIONS) if value == saved), _DEFAULT_OEM_INDEX)
        )
        self._oem_row.connect("notify::selected", self._on_oem_selected)
        self.group.add(self._oem_row)
        self._update_subtitle(self._oem_row, OEM_OPTIONS)

    def _build_psm_row(self) -> None:
        self._psm_row = Adw.ComboRow()
        self._psm_row.set_title("Page segmentation (PSM)")
        self._psm_row.set_model(string_list(label for _value, label, _description in PSM_OPTIONS))
        # psm_index() maps removed or unknown values (for example PSM 0 or 2 saved by an earlier version) to the
        # default mode instead of a wrong list position.
        self._psm_row.set_selected(psm_index(saved_settings.ocr_get(self._tool, saved_settings.OCR_PSM, DEFAULT_PSM)))
        self._psm_row.connect("notify::selected", self._on_psm_selected)
        self.group.add(self._psm_row)
        self._update_subtitle(self._psm_row, PSM_OPTIONS)

    @staticmethod
    def _update_subtitle(row: Adw.ComboRow, options) -> None:
        index = row.get_selected()
        if 0 <= index < len(options):
            row.set_subtitle(options[index][2])

    def _on_oem_selected(self, row, _param) -> None:
        saved_settings.ocr_set(self._tool, saved_settings.OCR_OEM, OEM_OPTIONS[row.get_selected()][0])
        self._update_subtitle(row, OEM_OPTIONS)

    def _on_psm_selected(self, row, _param) -> None:
        saved_settings.ocr_set(self._tool, saved_settings.OCR_PSM, PSM_OPTIONS[row.get_selected()][0])
        self._update_subtitle(row, PSM_OPTIONS)
        self._on_psm_changed()

    # --- Tesseract Options (internal variables) ---

    def _build_tesseract_options(self) -> Adw.ExpanderRow:
        expander = Adw.ExpanderRow()
        expander.set_title("Tesseract Options")
        expander.set_subtitle(
            "Advanced, internal Tesseract tuning variables \u2014 leave off unless "
            "you know what a specific one does"
        )
        expander.add_row(self._setting_switch_row(saved_settings.OCR_PRESERVE_SPACES, "preserve_interword_spaces"))
        for variable in TESSERACT_TOGGLE_VARIABLES:
            expander.add_row(self._setting_switch_row(saved_settings.toggle_setting_key(variable), variable))
        self._add_edges_rows(expander)
        return expander

    def _setting_switch_row(self, setting_key: str, title: str) -> Adw.ActionRow:
        """Build one switch row bound to a boolean setting.

        Titles are the raw variable names rather than friendly prose: that is exactly what a user tuning these
        already looks for, and guessing a description for an internal variable risks being subtly wrong.
        """
        row, _switch = switch_row(
            title, bool(saved_settings.ocr_get(self._tool, setting_key, False)),
            lambda switch, _param: saved_settings.ocr_set(self._tool, setting_key, switch.get_active()),
        )
        return row

    def _add_edges_rows(self, expander: Adw.ExpanderRow) -> None:
        edges_row, edges_switch = switch_row(
            "edges_max_children_per_outline",
            bool(saved_settings.ocr_get(self._tool, saved_settings.OCR_EDGES_ENABLED, False)),
        )
        expander.add_row(edges_row)

        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, *_EDGES_SCALE_RANGE, _EDGES_SCALE_STEP)
        scale.set_value(
            saved_settings.ocr_get(self._tool, saved_settings.OCR_EDGES_VALUE, saved_settings.EDGES_DEFAULT_VALUE))
        scale.set_draw_value(True)
        scale.set_value_pos(Gtk.PositionType.RIGHT)
        scale.set_hexpand(True)
        scale.set_sensitive(edges_switch.get_active())
        scale.connect(
            "value-changed",
            lambda widget: saved_settings.ocr_set(self._tool, saved_settings.OCR_EDGES_VALUE, int(widget.get_value())),
        )
        edges_switch.connect("notify::active", lambda switch, _param: self._on_edges_toggled(switch, scale))
        scale.set_margin_start(12)
        scale.set_margin_end(12)
        scale.set_margin_top(4)
        scale.set_margin_bottom(8)
        expander.add_row(scale)

    def _on_edges_toggled(self, switch: Gtk.Switch, scale: Gtk.Scale) -> None:
        enabled = switch.get_active()
        saved_settings.ocr_set(self._tool, saved_settings.OCR_EDGES_ENABLED, enabled)
        scale.set_sensitive(enabled)

    # --- Custom parameters ---

    def _build_custom_parameters(self) -> None:
        entry = Adw.EntryRow()
        entry.set_title("Custom parameters")
        entry.set_text(saved_settings.ocr_get(self._tool, saved_settings.OCR_CUSTOM_PARAMS, ""))
        entry.connect(
            "changed", lambda row: saved_settings.ocr_set(self._tool, saved_settings.OCR_CUSTOM_PARAMS, row.get_text()))
        self.group.add(entry)

        hint = Adw.ActionRow()
        hint.set_title("Format")
        hint.set_subtitle(
            "key=value pairs, separated by semicolons \u2014 "
            "e.g. tessedit_char_whitelist=0123456789; user_defined_dpi=300"
        )
        hint.set_subtitle_lines(0)
        hint.add_css_class("dim-label")
        self.group.add(hint)
