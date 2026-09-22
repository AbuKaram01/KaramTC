# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""GTK4 + libadwaita front-end of the Articles and Telegram tabs.

Requires GTK 4.10+ and libadwaita 1.5+ (for Gtk.FileDialog, Adw.Dialog, Adw.PreferencesDialog, Adw.ToolbarView,
Adw.EntryRow / Adw.SpinRow / Adw.SwitchRow). The main window that holds the tabs, and the start-up of the GTK
runtime on Windows, are Textrium's own (``main.py`` and ``ui.main_window``).
"""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
