# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Main application window: header, tabs, and what spans them.

The tabs themselves live in ui/pdf_tab, ui/image_tab and ui/media_tab; the Articles and Telegram tabs are looked
after by ui/web_tabs. The window only wires them together: the toast overlay, the entry points of the settings
dialogs, the guard against quitting mid-job, and remembering where the user left off (size, maximized state, last
tab).
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

import pending
import settings as app_settings
from config import APP_NAME
from providers.tesseract import is_installed
from tools import ARTICLES, IMAGE, MEDIA, PDF, TELEGRAM, TOOLS, label
from ui import dialogs, saved_settings
from ui.histories import LOCAL_TOOLS, build_histories, clear_body, describe_local_entry, history_title
from ui.history_dialog import HistoryDialog
from ui.image_tab import ImageTab
from ui.install_warning import build_install_warning_page
from ui.media_tab import MediaTab
from ui.notifications import JobNotifier
from ui.ocr_settings import present_ocr_settings
from ui.pdf_tab import PdfTab
from ui.platform_support import windows_support
from ui.speech_settings import present_speech_settings
from ui.web_tabs import TAB_IDS, WebTabs
from ui.welcome import WelcomeDialog

# Tab identifiers: names of the pages in the tab stack and values stored as the "last tab" setting.
_TAB_PDF, _TAB_IMAGE, _TAB_MEDIA = PDF, IMAGE, MEDIA
# (tab id, header icon, header label), in display order. The first tab is the default.
_TABS = [
    (_TAB_PDF, "x-office-document-symbolic", "PDF"),
    (_TAB_IMAGE, "image-x-generic-symbolic", "Image"),
    (_TAB_MEDIA, "audio-x-generic-symbolic", "Audio/Video"),
    (ARTICLES, "web-browser-symbolic", "Articles"),
    (TELEGRAM, "mail-send-symbolic", "Telegram"),
]
# The tabs that need Tesseract. The Audio/Video, Articles and Telegram tabs do not.
_OCR_TABS = (_TAB_PDF, _TAB_IMAGE)
# At this width or below the tab buttons of the header show only their icons, so that five tabs fit a narrow window.
_COMPACT_WIDTH_SP = 640
# Pages of the root stack: the tabs, or the install-Tesseract warning shown in their place.
_CONTENT_TABS, _CONTENT_WARNING = "tabs", "warning"
# Resizing fires many times a second; the window state is written once it settles.
_STATE_SAVE_DELAY_MS = 400

# Bodies of the "still running" dialog, one per kind of job that quitting would interrupt.
_PDF_RUNNING_BODY = (
    "A PDF extraction is still running. Progress is saved as it "
    "goes, so you can resume from where it left off next time you "
    "open this file \u2014 but quitting now stops it partway."
)
_IMAGE_RUNNING_BODY = (
    "An image is still being processed. Quitting now discards "
    "that result \u2014 it hasn't been saved anywhere yet."
)
_MEDIA_RUNNING_BODY = (
    "A recording is still being transcribed. The text so far is saved as it goes, so it can be picked up "
    "again next time \u2014 but quitting now stops it partway."
)
_MEDIA_RUNNING_BODY_NO_RESUME = (
    "A recording is still being transcribed. Quitting now stops it "
    "partway \u2014 turn on \u201cContinue interrupted transcriptions\u201d in "
    "Audio/Video Settings to pick it up again next time."
)

# One line for each kind of job, for the prompt that lists several jobs that quitting would interrupt.
_RUNNING_LINES = {
    PDF: "PDF: an extraction. Progress is saved, so it can be resumed next time.",
    IMAGE: "Image: a text extraction. Its result is not saved anywhere yet and would be lost.",
    MEDIA: "Audio/Video: a transcription. The text so far is saved, so it can be picked up again next time.",
    ARTICLES: "Articles: a run. The articles already saved stay, and running again skips them.",
    TELEGRAM: "Telegram: a channel run. What was saved stays, and the next run continues where it stopped.",
}


class OcrWindow(Adw.ApplicationWindow):
    """The application window: a header with the tab switcher and main menu above the five tabs.

    The tabs are PDF, Image, Audio/Video, Articles and Telegram. On start-up the window restores its saved size,
    maximized state and last tab. It locks the settings of a tool while a job of that tool is running and asks for
    confirmation before quitting in the middle of one. Every tab has a settings dialog and a history of its own,
    opened from the main menu.
    """

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.set_title(APP_NAME)
        self._state_save_id = 0
        self._welcome_dialog = None
        # The history of each tool. A window made without the application (a test) makes its own.
        self._histories = getattr(self.get_application(), "histories", None) or build_histories()
        self._history_dialogs: dict[str, HistoryDialog | None] = {tool: None for tool in LOCAL_TOOLS}
        self._web = WebTabs(self, self.show_toast, self._select_tab, self._notify_finished)
        self.set_default_size(*self._size_that_fits_the_screen(*saved_settings.window_size()))
        self.set_size_request(*saved_settings.WINDOW_MIN_SIZE)
        if saved_settings.window_maximized():
            self.maximize()

        self._toast_overlay = Adw.ToastOverlay()
        self.set_content(self._toast_overlay)
        toolbar_view = Adw.ToolbarView()
        self._toast_overlay.set_child(toolbar_view)
        toolbar_view.add_top_bar(self._build_header())

        # Root content: either the install-Tesseract warning or the tabs.
        self._content_stack = Gtk.Stack()
        self._content_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        toolbar_view.set_content(self._content_stack)
        self._content_stack.add_named(build_install_warning_page(), _CONTENT_WARNING)
        self._content_stack.add_named(self._build_tabs(), _CONTENT_TABS)

        self.connect("close-request", self._on_close_request)
        # GTK 4 has no icon API on Windows: the title bar and the taskbar get the icon of the program otherwise.
        self.connect("map", self._on_map)
        self._tesseract_installed = is_installed()
        self._select_tab(self._remembered_tab(), remember=False)
        self._notifier = JobNotifier(self, lambda: self._current_tab, self.show_toast, self.show_tool)
        self._recover_interrupted_jobs()
        # Connected last, so restoring the window above doesn't count as the user changing it.
        for signal in ("notify::default-width", "notify::default-height", "notify::maximized"):
            self.connect(signal, self._on_window_state_changed)

    def show_toast(self, message: str, timeout: int = dialogs.TOAST_TIMEOUT_S, button=None) -> None:
        """Show *message* as a toast over the window content (with a (label, function) button if one is given)."""
        dialogs.show_toast(self._toast_overlay, message, timeout, button)

    def show_tool(self, tool: str) -> None:
        """Show a tool and bring the window forward (what a click on the notification of a finished job does)."""
        if tool in TOOLS:          # the name comes from a notification, which may be an old one
            self._select_tab(tool)
        self.present()

    def _notify_finished(self, tool: str, title: str, body: str) -> None:
        """Tell the user that a job of *tool* ended, in the way that fits where they are (see ``ui.notifications``)."""
        self._notifier.notify(tool, title, body)

    # --- What a power cut (or a quit in the middle of a job) interrupted ---

    def _recover_interrupted_jobs(self) -> None:
        """Offer again the jobs the last run of the program was in the middle of when it ended without finishing them.

        Every tool notes its job on the disk while it runs and takes the note away when the job ends in any way the
        program saw (done, failed, stopped). A note that is still there belongs to a job that a power cut, a crash or
        "Quit anyway" ended. Each tool puts back what it can (the book or the recording with its Resume banner, the
        links in the form, the text of an image that was not saved), and one toast tells the user which tools have
        something to go on with.
        """
        tabs = {PDF: self._pdf_tab, IMAGE: self._image_tab, MEDIA: self._media_tab}
        restored = []
        for tool in TOOLS:
            job = pending.interrupted(tool)
            # The Image tab also keeps a result that was not saved, which needs no note to be found.
            if job is None and tool != IMAGE:
                continue
            # The Articles and Telegram tabs are built when first opened; one is built now only because there is
            # something to put back in it.
            tab = tabs.get(tool) or self._web.ensure(tool)
            if tab is not None and tab.restore_interrupted(job):
                restored.append(tool)
            # The note has done its work: the tool shows the rest (its own banner, the filled form). Left there it
            # would be offered again at every start until a new job of that tool ended.
            pending.finish(tool)
        if not restored:
            return
        names = ", ".join(label(tool) for tool in restored)
        first = restored[0]
        dialogs.show_toast(
            self._toast_overlay,
            f"The last session ended in the middle of work: {names}. What was saved is kept.",
            timeout=0, button=("Show", lambda: self._select_tab(first)),
        )

    # --- Construction ---

    def _build_header(self) -> Adw.HeaderBar:
        header = Adw.HeaderBar()
        header.set_title_widget(self._build_tab_switcher())
        # Each tool has its own settings, in the main menu (reachable before any file is chosen) and, for the two OCR
        # tools, as a shortcut in the language row of the tab. Ctrl+, opens those of the tab that is showing; it is
        # bound in ui/app.py.
        self._settings_actions: dict[str, Gio.SimpleAction] = {}
        for tool in TOOLS:
            settings_action = Gio.SimpleAction.new(f"{tool}-settings", None)
            settings_action.connect("activate", lambda *_, tool=tool: self._open_settings(tool))
            self.add_action(settings_action)
            self._settings_actions[tool] = settings_action
        current_settings = Gio.SimpleAction.new("current-settings", None)
        current_settings.connect("activate", lambda *_: self._open_settings(self._current_tab))
        self.add_action(current_settings)
        for tool in TOOLS:
            history_action = Gio.SimpleAction.new(f"{tool}-history", None)
            history_action.connect("activate", lambda *_, tool=tool: self._open_history(tool))
            self.add_action(history_action)
        # Ctrl+H: the history of the tab that is showing.
        current_history = Gio.SimpleAction.new("current-history", None)
        current_history.connect("activate", lambda *_: self._open_history(self._current_tab))
        self.add_action(current_history)
        welcome_action = Gio.SimpleAction.new("welcome", None)
        welcome_action.connect("activate", self._on_open_welcome)
        self.add_action(welcome_action)
        header.pack_end(self._build_main_menu())
        self._add_compact_layout()
        return header

    @staticmethod
    def _build_main_menu() -> Gtk.MenuButton:
        menu = Gio.Menu()
        settings_section = Gio.Menu()
        for tool in TOOLS:
            settings_section.append(f"{label(tool)} Settings", f"win.{tool}-settings")
        menu.append_section(None, settings_section)
        history_section = Gio.Menu()
        for tool in TOOLS:
            history_section.append(history_title(tool), f"win.{tool}-history")
        menu.append_section(None, history_section)
        about_section = Gio.Menu()
        about_section.append("Welcome Guide", "win.welcome")
        about_section.append("About", "app.about")
        about_section.append("Quit", "app.quit")
        menu.append_section(None, about_section)

        button = Gtk.MenuButton()
        button.set_icon_name("open-menu-symbolic")
        button.set_menu_model(menu)
        button.set_tooltip_text("Main menu")
        return button

    def _build_tab_switcher(self) -> Gtk.Box:
        """Build the linked tab buttons that take the place of the title in the header."""
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        box.add_css_class("linked")
        box.set_halign(Gtk.Align.CENTER)
        self._tab_contents: dict[str, Adw.ButtonContent] = {}
        self._tab_buttons = {tab: self._tab_button(icon, label, tab) for tab, icon, label in _TABS}
        self._current_tab = _TAB_PDF
        self._tab_buttons[_TAB_PDF].set_active(True)  # PDF is the first (default) tab.
        for button in self._tab_buttons.values():
            box.append(button)
        return box

    def _tab_button(self, icon_name: str, label: str, tab: str) -> Gtk.ToggleButton:
        content = Adw.ButtonContent()
        content.set_icon_name(icon_name)
        content.set_label(label)
        button = Gtk.ToggleButton()
        button.set_child(content)
        # The name is also the tooltip, for when a narrow window leaves only the icon.
        button.set_tooltip_text(label)
        button.connect("clicked", lambda *_: self._select_tab(tab))
        self._tab_contents[tab] = content
        return button

    def _on_map(self, *_) -> None:
        windows = windows_support()
        if windows is not None:
            windows.apply_icon_to_own_windows()

    def _add_compact_layout(self) -> None:
        """Hide the labels of the tab buttons in a narrow window, so that all five tabs fit the header."""
        compact = Adw.Breakpoint.new(Adw.BreakpointCondition.parse(f"max-width: {_COMPACT_WIDTH_SP}sp"))
        for content in self._tab_contents.values():
            compact.add_setter(content, "label", "")
        self.add_breakpoint(compact)

    def _build_tabs(self) -> Gtk.Stack:
        self._tab_stack = Gtk.Stack()
        self._tab_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self._pdf_tab = PdfTab(
            on_open_settings=lambda: self._open_settings(PDF),
            on_settings_changed=self._on_ocr_settings_changed,
            on_running_changed=self._update_settings_access,
            history=self._histories[PDF], on_history_recorded=lambda: self._refresh_history_dialog(PDF),
            on_finished=lambda title, body: self._notify_finished(PDF, title, body),
        )
        self._image_tab = ImageTab(
            on_open_settings=lambda: self._open_settings(IMAGE),
            on_busy_changed=self._update_settings_access,
            show_toast=self.show_toast,
            history=self._histories[IMAGE], on_history_recorded=lambda: self._refresh_history_dialog(IMAGE),
            on_finished=lambda title, body: self._notify_finished(IMAGE, title, body),
        )
        self._media_tab = MediaTab(
            on_running_changed=self._update_settings_access,
            on_open_speech_settings=lambda: self._open_settings(MEDIA),
            history=self._histories[MEDIA], on_history_recorded=lambda: self._refresh_history_dialog(MEDIA),
            on_finished=lambda title, body: self._notify_finished(MEDIA, title, body),
        )
        self._tab_stack.add_named(self._pdf_tab, _TAB_PDF)
        self._tab_stack.add_named(self._image_tab, _TAB_IMAGE)
        self._tab_stack.add_named(self._media_tab, _TAB_MEDIA)
        for tab in TAB_IDS:
            self._tab_stack.add_named(self._web.page(tab), tab)
        self._tab_stack.set_visible_child_name(_TAB_PDF)
        return self._tab_stack

    def _select_tab(self, tab: str, remember: bool = True) -> None:
        self._current_tab = tab
        if remember:
            self._remember(saved_settings.LAST_TAB, tab)
        for name, button in self._tab_buttons.items():
            button.set_active(name == tab)
        if tab in TAB_IDS:
            self._web.open(tab)
        self._tab_stack.set_visible_child_name(tab)
        self._update_content()

    def _update_content(self) -> None:
        """Show the install-Tesseract page instead of an OCR tab when Tesseract is missing.

        The Audio/Video tab does not need Tesseract and is always shown.
        """
        needs_tesseract = self._current_tab in _OCR_TABS and not self._tesseract_installed
        self._content_stack.set_visible_child_name(_CONTENT_WARNING if needs_tesseract else _CONTENT_TABS)

    # --- Remembering where the user left off ---

    @staticmethod
    def _remember(key: str, value) -> None:
        """Save *value* under *key* unless it is already what is saved.

        Without the check, resizing the window would rewrite the settings file endlessly.
        """
        if app_settings.get(key, None) != value:
            app_settings.set(key, value)

    def _remembered_tab(self) -> str:
        saved = app_settings.get(saved_settings.LAST_TAB, _TAB_PDF)
        return saved if saved in self._tab_buttons else _TAB_PDF

    @staticmethod
    def _size_that_fits_the_screen(width: int, height: int) -> tuple[int, int]:
        """Return the saved size, cut down to the biggest screen there is now.

        A size saved on a bigger screen (or on a monitor that is no longer connected) would otherwise make the
        window open larger than anything it could be shown on.
        """
        display = Gdk.Display.get_default()
        monitors = display.get_monitors() if display is not None else None
        areas = (
            [monitors.get_item(index).get_geometry() for index in range(monitors.get_n_items())]
            if monitors is not None else []
        )
        if not areas:
            return width, height
        min_width, min_height = saved_settings.WINDOW_MIN_SIZE
        return (
            max(min_width, min(width, max(area.width for area in areas))),
            max(min_height, min(height, max(area.height for area in areas))),
        )

    def _on_window_state_changed(self, *_) -> None:
        if self._state_save_id:
            GLib.source_remove(self._state_save_id)
        self._state_save_id = GLib.timeout_add(_STATE_SAVE_DELAY_MS, self._save_window_state_when_settled)

    def _save_window_state_when_settled(self) -> bool:
        self._state_save_id = 0
        self.save_window_state()
        return GLib.SOURCE_REMOVE

    def save_window_state(self) -> None:
        """Save the maximized state and the size for the next launch.

        While the window is maximized (or fullscreen) the saved size is left alone: it is the normal size that
        un-maximizing goes back to.
        """
        if self._state_save_id:
            GLib.source_remove(self._state_save_id)
            self._state_save_id = 0
        maximized = self.is_maximized()
        self._remember(saved_settings.WINDOW_MAXIMIZED, maximized)
        if maximized or self.is_fullscreen():
            return
        width, height = self.get_default_size()
        if width > 0 and height > 0:
            self._remember(saved_settings.WINDOW_WIDTH, width)
            self._remember(saved_settings.WINDOW_HEIGHT, height)

    # --- The history of each tool ---

    def _open_history(self, tool: str) -> None:
        """Open the history of one tool over the window; one that is already open stays."""
        if tool in TAB_IDS:
            self._web.open_history(tool)
            return
        if self._history_dialogs[tool] is not None:
            return
        dialog = HistoryDialog(
            history_title(tool), self._histories[tool], lambda entry: describe_local_entry(tool, entry),
            lambda entry: self._use_history_entry(tool, entry), self._open_path, on_open_file=self._open_path,
            clear_body=clear_body(tool),
        )
        dialog.connect("closed", lambda _dialog: self._history_dialogs.__setitem__(tool, None))
        self._history_dialogs[tool] = dialog
        dialog.present(self)

    def _refresh_history_dialog(self, tool: str) -> None:
        dialog = self._history_dialogs[tool]
        if dialog is not None:
            dialog.refresh()

    def _use_history_entry(self, tool: str, entry) -> bool:
        """Open the file of an entry of the PDF, Image or Audio/Video history again, and show its tab."""
        tab = {PDF: self._pdf_tab, IMAGE: self._image_tab, MEDIA: self._media_tab}[tool]
        if not tab.use_history_entry(entry):
            return False
        self._select_tab(tool)
        return True

    def _open_path(self, path: str) -> None:
        """Open a file or a folder with the program the system has for it."""
        try:
            Gtk.show_uri(self, Gio.File.new_for_path(path).get_uri(), 0)
        except Exception:  # noqa: BLE001 - a path that is gone, or no program for it: say so, do not crash
            self.show_toast("Could not open that")

    # --- The settings of each tool ---

    def _is_ocr_busy(self) -> bool:
        return self._image_tab.is_busy() or self._pdf_tab.is_running()

    def _is_running(self, tool: str) -> bool:
        """Whether a job of this tool is running now (the Articles and Telegram settings are never locked)."""
        return {
            PDF: self._pdf_tab.is_running, IMAGE: self._image_tab.is_busy, MEDIA: self._media_tab.is_running,
        }.get(tool, lambda: False)()

    def _open_settings(self, tool: str) -> None:
        """Open the settings of one tool over the window, unless a job of that tool is running."""
        if self._is_running(tool):
            what = "a transcription" if tool == MEDIA else "an extraction"
            self.show_toast(f"{label(tool)} Settings are locked while {what} is running")
            return
        if tool in TAB_IDS:
            self._web.open_settings(tool)
        elif tool == MEDIA:
            present_speech_settings(self, on_changed=self._media_tab.refresh, history=self._histories[MEDIA])
        else:
            present_ocr_settings(
                self, tool, on_changed=self._on_ocr_settings_changed, history=self._histories[tool],
                languages_locked=self._is_ocr_busy,
            )

    def _update_settings_access(self) -> None:
        """Lock the settings of a tool while one of its jobs is running.

        The menu item, Ctrl+, and the gear of the language row are locked while an extraction is running in that OCR
        tab, and the Audio/Video Settings while a recording is being transcribed. Switching the source of the
        languages, or deleting a model, under a running job could make it fail. The language data is shared by the
        two OCR tools, so its manager stays closed while either of them runs (see ``_open_settings``).
        """
        for tool in (PDF, IMAGE, MEDIA):
            self._settings_actions[tool].set_enabled(not self._is_running(tool))
        self._image_tab.set_settings_enabled(not self._is_running(IMAGE))
        self._pdf_tab.set_settings_enabled(not self._is_running(PDF))

    def _on_ocr_settings_changed(self) -> None:
        """Refresh the language rows of both OCR tabs after the language source or the downloaded languages changed."""
        self._image_tab.refresh_languages()
        self._pdf_tab.refresh_languages()

    def _on_open_welcome(self, *_) -> None:
        """Open the welcome guide over the window; one that is already open stays."""
        if self._welcome_dialog is not None:
            return
        dialog = WelcomeDialog()
        dialog.connect("closed", self._on_welcome_closed)
        self._welcome_dialog = dialog
        dialog.present(self)

    def _on_welcome_closed(self, _dialog) -> None:
        self._welcome_dialog = None

    # --- Quitting ---

    def _on_close_request(self, *_) -> bool:
        """Warn before quitting mid-extraction.

        Closing abruptly would otherwise give no hint that an image result would be lost, or that a book is about
        to stop partway (and why the next launch shows a "resume" banner).
        """
        self.save_window_state()
        running = self._running_job()
        if running is None:
            return False  # Nothing running: let the window close normally.

        heading, body = running
        dialogs.confirm(
            self, heading, body,
            accept_id="quit", accept_label="Quit anyway", on_accept=self._quit,
            cancel_label="Keep working",
        )
        return True  # Block the close until the dialog is answered.

    def _running_jobs(self) -> list[tuple[str, str, str]]:
        """Every job that quitting would interrupt, as (tool, heading, text). The five tools can all be at work."""
        jobs = []
        if self._pdf_tab.is_running():
            jobs.append((PDF, "Extraction still running", _PDF_RUNNING_BODY))
        if self._image_tab.is_busy():
            jobs.append((IMAGE, "Extraction still running", _IMAGE_RUNNING_BODY))
        if self._media_tab.is_running():
            body = _MEDIA_RUNNING_BODY if saved_settings.speech_resume_enabled() else _MEDIA_RUNNING_BODY_NO_RESUME
            jobs.append((MEDIA, "Extraction still running", body))
        jobs += [(tab, "Job still running", body) for tab, body in self._web.running_jobs()]
        return jobs

    def _running_job(self) -> tuple[str, str] | None:
        """Return the heading and the text to tell the user about what quitting would interrupt.

        A single job is described in full. When several tools are at work, the text lists all of them, so that the
        user is not told about one and surprised by the others. None when nothing is running.
        """
        jobs = self._running_jobs()
        if not jobs:
            return None
        if len(jobs) == 1:
            _tool, heading, body = jobs[0]
            return heading, body
        lines = "\n".join(f"\u2022 {_RUNNING_LINES[tool]}" for tool, _heading, _body in jobs)
        return "Jobs still running", f"Quitting now stops all of these partway:\n\n{lines}"

    def _quit(self) -> None:
        self._web.cancel()
        app = self.get_application()
        if app is not None:
            app.quit()
        else:
            self.destroy()
