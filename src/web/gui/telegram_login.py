# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The window that signs the user in to Telegram: phone number, then the code, then the password if there is one."""

import threading
from collections.abc import Callable

from gi.repository import Adw, Gtk

from ..telegram.auth import Account, SignIn
from ..telegram.client import new_client
from ..telegram.credentials import Credentials
from ..telegram.problems import describe_error
from ..telegram.runner import AsyncThread
from .dispatch import run_on_main_thread

_PHONE, _CODE, _PASSWORD = "phone", "code", "password"


class TelegramLoginDialog(Adw.Dialog):
    """Walks through the steps of signing in; ``on_signed_in`` is called with the account when it is done.

    ``client_factory`` makes the Telegram client (it is called on the Telegram thread); tests pass a fake one.
    """

    def __init__(
        self,
        credentials: Credentials,
        on_signed_in: Callable[[Account], None],
        client_factory: Callable[[], object] | None = None,
    ):
        super().__init__(title="Sign in to Telegram", content_width=440)
        self._on_signed_in = on_signed_in
        self._client_factory = client_factory or (lambda: new_client(credentials))
        self._runner = AsyncThread()
        self._steps: SignIn | None = None
        self._busy = False
        self._closed = False

        self._stack = Adw.ViewStack()
        self._phone = Adw.EntryRow(title="Phone number")
        self._phone.set_input_purpose(Gtk.InputPurpose.PHONE)
        self._code = Adw.EntryRow(title="Code")
        self._code.set_input_purpose(Gtk.InputPurpose.DIGITS)
        self._password = Adw.PasswordEntryRow(title="Password")
        self._error = Gtk.Label(wrap=True, xalign=0, css_classes=["error"], visible=False)
        self._spinner = Gtk.Spinner(halign=Gtk.Align.CENTER, visible=False)
        self._buttons: list[Gtk.Button] = []

        self._phone.connect("entry-activated", lambda _row: self._send_code())
        self._code.connect("entry-activated", lambda _row: self._enter_code())
        self._password.connect("entry-activated", lambda _row: self._enter_password())
        self._stack.add_named(
            self._page(
                "Enter the phone number of your Telegram account, with the country code (for example +20…). "
                "Telegram sends a code to your Telegram app.",
                self._phone, "Send Code", self._send_code,
            ),
            _PHONE,
        )
        self._stack.add_named(
            self._page(
                "Enter the code Telegram sent to your Telegram app (or by SMS).",
                self._code, "Sign In", self._enter_code,
                secondary=("Use Another Number", lambda: self._show(_PHONE)),
            ),
            _CODE,
        )
        self._stack.add_named(
            self._page(
                "This account has two-step verification. Enter its password.",
                self._password, "Sign In", self._enter_password,
            ),
            _PASSWORD,
        )

        body = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_start=18, margin_end=18, margin_bottom=18,
        )
        body.append(self._stack)
        body.append(self._error)
        body.append(self._spinner)
        toolbar = Adw.ToolbarView(content=body)
        toolbar.add_top_bar(Adw.HeaderBar())
        self.set_child(toolbar)
        self.set_focus(self._phone)
        self.connect("closed", self._on_closed)

    # --- Building ---

    def _page(self, description: str, row: Gtk.Widget, button_label: str, action: Callable[[], None], secondary=None):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.append(Gtk.Label(label=description, wrap=True, xalign=0, css_classes=["dim-label"]))
        group = Adw.PreferencesGroup()
        group.add(row)
        page.append(group)
        button = Gtk.Button(label=button_label, halign=Gtk.Align.CENTER, css_classes=["suggested-action", "pill"])
        button.connect("clicked", lambda _button: action())
        self._buttons.append(button)
        page.append(button)
        if secondary:
            label, callback = secondary
            other = Gtk.Button(label=label, halign=Gtk.Align.CENTER, css_classes=["flat"])
            other.connect("clicked", lambda _button: callback())
            self._buttons.append(other)
            page.append(other)
        return page

    # --- The steps ---

    def _send_code(self) -> None:
        phone = self._phone.get_text().strip()
        if not phone:
            self._show_error("Enter your phone number.")
            return

        async def send() -> None:
            if self._steps is None:  # made here, on the Telegram thread, which uses it from now on
                self._steps = SignIn(self._client_factory())
            await self._steps.send_code(phone)

        self._run(send(), lambda _result: self._show(_CODE))

    def _enter_code(self) -> None:
        code = self._code.get_text().strip()
        if not code:
            self._show_error("Enter the code Telegram sent you.")
            return
        self._run(self._steps.enter_code(code), self._after_code)

    def _after_code(self, signed_in: bool) -> None:
        if signed_in:
            self._finish()
        else:
            self._show(_PASSWORD)

    def _enter_password(self) -> None:
        password = self._password.get_text()
        if not password:
            self._show_error("Enter the password.")
            return
        self._run(self._steps.enter_password(password), lambda _result: self._finish())

    def _finish(self) -> None:
        self._run(self._steps.account(), self._signed_in)

    def _signed_in(self, account: Account) -> None:
        self._on_signed_in(account)
        self.close()

    # --- Running a step without freezing the window ---

    def _run(self, coroutine, on_success: Callable) -> None:
        if self._busy:
            coroutine.close()
            return
        self._set_busy(True)
        self._show_error("")
        self._runner.submit(coroutine).add_done_callback(
            lambda future: run_on_main_thread(self._step_finished, future, on_success)
        )

    def _step_finished(self, future, on_success: Callable) -> None:
        if self._closed:
            return
        self._set_busy(False)
        try:
            result = future.result()
        except BaseException as error:  # noqa: BLE001 - whatever went wrong is told to the user, and they can try again
            self._show_error(describe_error(error))
            return
        on_success(result)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        for button in self._buttons:
            button.set_sensitive(not busy)
        for row in (self._phone, self._code, self._password):
            row.set_sensitive(not busy)
        self._spinner.set_visible(busy)
        if busy:
            self._spinner.start()
        else:
            self._spinner.stop()

    def _show(self, page: str) -> None:
        self._show_error("")
        self._stack.set_visible_child_name(page)
        self.set_focus({_PHONE: self._phone, _CODE: self._code, _PASSWORD: self._password}[page])

    def _show_error(self, text: str) -> None:
        self._error.set_text(text)
        self._error.set_visible(bool(text))

    # --- Closing ---

    def _on_closed(self, _dialog) -> None:
        """Hang up Telegram's connection and stop the thread, without making the window wait for them."""
        self._closed = True
        threading.Thread(target=self._tear_down, name="telegram-login-close", daemon=True).start()

    def _tear_down(self) -> None:
        if self._steps is not None:
            try:
                self._runner.submit(self._steps.close()).result(timeout=5)
            except Exception:  # noqa: BLE001 - closing must never fail loudly
                pass
        self._runner.close()
