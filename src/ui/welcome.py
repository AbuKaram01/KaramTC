# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The welcome guide: what Textrium does, what to set up first and where to find the guide again.

The guide has three pages, walked through with Back and Next::

    1. Welcome    what the program does, one line for each of its five tabs
    2. Get ready  the OCR languages, the speech model, the browser for web pages and the Telegram account, and where
                  their settings are
    3. Finish     how to start, and how to open the guide again

It opens from the main menu ("Welcome Guide") whenever the user wants it.
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gtk

from config import APP_ID, APP_NAME, TAGLINE
from ui.widgets import dim_label, make_icon_prefix, scrolled_clamp, status_page

# Positions of the pages in the carousel.
_PAGE_WELCOME, _PAGE_SETUP, _PAGE_FINISH = 0, 1, 2
# Shown instead of the application icon when the icon theme does not provide it.
_FALLBACK_ICON = "x-office-document-symbolic"

# The rows of the Welcome page and of the Get ready page: icon name, title and description.
_FEATURES = [
    ("x-office-document-symbolic", "Images and PDFs",
     "Tesseract reads the text of an image or a scanned PDF. PDF pages that already hold text are copied directly. "
     "Save the result as a text file or a searchable PDF."),
    ("audio-x-generic-symbolic", "Audio and video",
     "Turn a recording into a text file or into subtitles (SRT or WebVTT), with a speech model that runs on your "
     "computer."),
    ("web-browser-symbolic", "Web articles",
     "Paste the link of an article and press Add, then Start. Textrium saves each article as a Markdown file."),
    ("mail-send-symbolic", "Telegram channels",
     "Sign in once, add your channels, and save their messages and files on your computer."),
    ("security-high-symbolic", "Private",
     "Everything runs on your computer. The internet is only used for the articles and channels you name, and to "
     "download OCR languages, the speech model and the browser."),
]
_SETUP_STEPS = [
    ("preferences-system-symbolic", "OCR languages",
     "Open PDF Settings or Image Settings (Ctrl+, opens those of the tab you are on) to download Tesseract language "
     "data inside the app, in fast, standard or best quality. No sudo needed. Each of the two keeps its own choices."),
    ("audio-x-generic-symbolic", "Speech model",
     "Open Audio/Video Settings to download a speech model, or to use a faster-whisper model folder you already have."),
    ("web-browser-symbolic", "Browser for web pages",
     "Some pages only show their text after JavaScript runs. Open Articles Settings to download Chromium "
     "once, so Textrium can read them. Skip it if you only read simple pages."),
    ("mail-send-symbolic", "Telegram account",
     "Telegram gives every user an API ID and hash for free, at my.telegram.org. Type them in Telegram "
     "Settings, then press Sign In in the Telegram tab."),
    ("view-list-symbolic", "Pick a tab",
     "PDF, Image, Audio/Video, Articles and Telegram sit at the top of the window. Textrium opens on the tab you "
     "used last."),
]


def _rows(rows) -> Adw.PreferencesGroup:
    """Build a group of read-only rows from (icon name, title, description) triples."""
    group = Adw.PreferencesGroup()
    group.set_margin_top(6)
    group.set_margin_bottom(12)
    for icon_name, title, subtitle in rows:
        row = Adw.ActionRow()
        row.set_title(title)
        row.set_subtitle(subtitle)
        row.set_title_lines(0)
        row.set_subtitle_lines(0)
        row.set_activatable(False)
        row.add_prefix(make_icon_prefix(icon_name))
        group.add(row)
    return group


def _page(content: Gtk.Widget) -> Gtk.ScrolledWindow:
    """Wrap *content* as a page body: centred in a comfortable column, scrolling when the dialog is short."""
    scroll, clamp = scrolled_clamp(maximum_size=460, tightening_threshold=340, margin_top=0, margin_bottom=0)
    # hexpand is needed because a carousel gives a page only its natural width unless the page asks for all of it.
    scroll.set_hexpand(True)
    clamp.set_child(content)
    return scroll


class WelcomeDialog(Adw.Dialog):
    """The welcome guide dialog."""

    def __init__(self):
        super().__init__(title="Welcome", content_width=520, content_height=680)
        self._index = _PAGE_WELCOME

        self._carousel = Adw.Carousel(
            interactive=False, allow_scroll_wheel=False, allow_mouse_drag=False, allow_long_swipes=False,
            vexpand=True,
        )
        self._pages = [self._welcome_page(), self._setup_page(), self._finish_page()]
        for page in self._pages:
            self._carousel.append(page)

        toolbar = Adw.ToolbarView(content=self._build_body())
        toolbar.add_top_bar(Adw.HeaderBar(show_title=False))
        toolbar.set_top_bar_style(Adw.ToolbarStyle.FLAT)
        self.set_child(toolbar)
        self.set_default_widget(self._next)
        self._sync_buttons()

    # --- Building ---

    def _build_body(self) -> Gtk.Box:
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        body.append(self._carousel)
        body.append(Adw.CarouselIndicatorDots(carousel=self._carousel, margin_top=6, margin_bottom=6))
        body.append(self._build_buttons())
        return body

    def _build_buttons(self) -> Gtk.Box:
        self._back = Gtk.Button(label="Back", css_classes=["flat", "pill"])
        self._back.connect("clicked", lambda _button: self._go(self._index - 1))
        self._next = Gtk.Button(label="Next", css_classes=["suggested-action", "pill"], width_request=180)
        self._next.connect("clicked", self._on_next)
        buttons = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER, margin_top=6, margin_bottom=24)
        buttons.append(self._back)
        buttons.append(self._next)
        return buttons

    # --- Pages ---

    def _welcome_page(self) -> Gtk.Widget:
        theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        icon = APP_ID if theme.has_icon(APP_ID) else _FALLBACK_ICON
        page = status_page(
            icon, f"Welcome to {APP_NAME}",
            f"{TAGLINE}\nCopy the text out of images, PDFs and recordings, and save web articles and Telegram "
            "channels. Each tab is a tool of its own.",
        )
        page.set_child(_rows(_FEATURES))
        page.add_css_class("compact")  # a smaller icon, so that as many of the five rows as possible fit
        return _page(page)

    def _setup_page(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, margin_top=12, margin_bottom=12)
        heading = Gtk.Label(label="Get ready", wrap=True, justify=Gtk.Justification.CENTER)
        heading.add_css_class("title-1")
        box.append(heading)
        intro = dim_label("A few settings are worth a look first. They are all in the main menu.")
        intro.set_wrap(True)
        intro.set_justify(Gtk.Justification.CENTER)
        box.append(intro)
        box.append(_rows(_SETUP_STEPS))
        return _page(box)

    def _finish_page(self) -> Gtk.Widget:
        return _page(status_page(
            "object-select-symbolic", "You're all set",
            "Choose a tab, then open a file or add a link to start. You can open this guide again from the main menu: "
            "Welcome Guide.",
        ))

    # --- Moving between the pages ---

    def _go(self, index: int) -> None:
        self._index = min(max(index, _PAGE_WELCOME), _PAGE_FINISH)
        self._carousel.scroll_to(self._pages[self._index], True)
        self._sync_buttons()

    def _on_next(self, _button: Gtk.Button) -> None:
        if self._index == _PAGE_FINISH:
            self.close()
        else:
            self._go(self._index + 1)

    def _sync_buttons(self) -> None:
        self._back.set_visible(self._index != _PAGE_WELCOME)
        self._next.set_label("Get Started" if self._index == _PAGE_FINISH else "Next")
