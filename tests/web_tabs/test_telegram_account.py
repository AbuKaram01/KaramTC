# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Signing in to Telegram, the credentials and the session on disk, and the thread the Telegram library runs on."""

import asyncio
import stat
import sys
import time
from types import SimpleNamespace

import pytest
from telethon import errors

from web.telegram import client as session
from web.telegram.auth import Account, SignIn, clean_phone, current_account, describe_account, sign_out
from web.telegram.credentials import (
    Credentials,
    clear_credentials,
    credentials_file,
    load_credentials,
    save_credentials,
)
from web.telegram.runner import AsyncThread

HASH = "0123456789abcdef0123456789ABCDEF"
POSIX_ONLY = pytest.mark.skipif(sys.platform == "win32", reason="Windows has no Unix permission bits")


def mode_of(path):
    return stat.S_IMODE(path.stat().st_mode)


# --- credentials ---

def test_the_credentials_typed_by_the_user_are_checked():
    assert Credentials.parse(" 1234567 ", f" {HASH} ") == Credentials(1234567, HASH.lower())
    for api_id, api_hash, expected in (
        ("", HASH, "API ID is a number"),
        ("abc", HASH, "API ID is a number"),
        ("0", HASH, "API ID is a number"),
        ("-5", HASH, "API ID is a number"),
        ("123", "", "API hash is 32"),
        ("123", HASH[:-1], "API hash is 32"),
        ("123", "g" * 32, "API hash is 32"),
    ):
        with pytest.raises(ValueError, match=expected):
            Credentials.parse(api_id, api_hash)


def test_credentials_are_saved_loaded_and_cleared():
    assert load_credentials() is None
    save_credentials(Credentials(42, HASH.lower()))
    assert load_credentials() == Credentials(42, HASH.lower())
    clear_credentials()
    assert load_credentials() is None and not credentials_file().exists()
    clear_credentials()  # nothing to clear is not an error


def test_a_damaged_credentials_file_counts_as_no_credentials():
    credentials_file().parent.mkdir(parents=True)
    for content in ("{not json", '{"api_id": "x", "api_hash": "y"}', '{"api_id": 1}', "[]"):
        credentials_file().write_text(content, encoding="utf-8")
        assert load_credentials() is None


@POSIX_ONLY
def test_the_credentials_file_can_only_be_read_by_the_user_even_when_it_existed_with_open_permissions():
    credentials_file().parent.mkdir(parents=True)
    credentials_file().write_text("{}", encoding="utf-8")
    credentials_file().chmod(0o644)
    save_credentials(Credentials(42, HASH.lower()))
    assert mode_of(credentials_file()) == 0o600


# --- the session ---

def test_the_session_lives_in_the_programs_data_folder_and_is_removed_on_sign_out():
    assert not session.has_session()
    main = session.session_files()[0]
    main.parent.mkdir(parents=True, exist_ok=True)
    for path in session.session_files():
        path.write_bytes(b"x")
    assert session.has_session()
    session.delete_session()
    assert not session.has_session() and not any(path.exists() for path in session.session_files())
    session.delete_session()  # twice is fine


@POSIX_ONLY
def test_the_session_files_are_made_private():
    main = session.session_files()[0]
    main.parent.mkdir(parents=True, exist_ok=True)
    main.write_bytes(b"x")
    main.chmod(0o644)
    session.secure_session()
    assert mode_of(main) == 0o600


# --- signing in ---

class FakeAuthClient:
    """Answers the sign-in calls the way Telegram does, and remembers what it was asked."""

    def __init__(self, *, password_needed=False, code="12345", authorized=False):
        self.password_needed, self.code, self.authorized = password_needed, code, authorized
        self.calls = []
        self.user = SimpleNamespace(first_name="Ali", last_name="Karam", username="ali", phone="201001234567")

    async def connect(self):
        self.calls.append("connect")

    async def disconnect(self):
        self.calls.append("disconnect")

    async def send_code_request(self, phone):
        self.calls.append(("send_code", phone))
        return SimpleNamespace(phone_code_hash="hash-1")

    async def sign_in(self, phone=None, code=None, *, phone_code_hash=None, password=None):
        if password is not None:
            if password != "secret":
                raise errors.PasswordHashInvalidError(request=None)
            self.calls.append(("password", password))
            return self.user
        self.calls.append(("code", phone, code, phone_code_hash))
        if code != self.code:
            raise errors.PhoneCodeInvalidError(request=None)
        if self.password_needed:
            raise errors.SessionPasswordNeededError(request=None)
        return self.user

    async def get_me(self):
        return self.user

    async def is_user_authorized(self):
        return self.authorized

    async def log_out(self):
        self.calls.append("log_out")


def test_the_phone_number_is_cleaned_the_way_telegram_wants_it():
    assert clean_phone(" +20 (100) 123-4567 ") == "+201001234567"


def test_signing_in_with_a_code_only():
    client = FakeAuthClient()

    async def go():
        steps = SignIn(client)
        await steps.send_code("+20 100 123 4567")
        assert await steps.enter_code(" 123 45 ") is True
        return await steps.account()

    assert asyncio.run(go()) == Account("Ali Karam", "@ali")
    assert ("send_code", "+201001234567") in client.calls
    assert ("code", "+201001234567", "12345", "hash-1") in client.calls  # the code's spaces are dropped


def test_an_account_with_two_step_verification_is_asked_for_its_password_next():
    client = FakeAuthClient(password_needed=True)

    async def go():
        steps = SignIn(client)
        await steps.send_code("+201001234567")
        assert await steps.enter_code("12345") is False
        with pytest.raises(errors.PasswordHashInvalidError):
            await steps.enter_password("wrong")
        await steps.enter_password("secret")  # a wrong password can be tried again
        await steps.close()

    asyncio.run(go())
    assert ("password", "secret") in client.calls and client.calls[-1] == "disconnect"


def test_a_wrong_code_can_be_corrected_without_starting_over():
    client = FakeAuthClient()

    async def go():
        steps = SignIn(client)
        await steps.send_code("+201001234567")
        with pytest.raises(errors.PhoneCodeInvalidError):
            await steps.enter_code("00000")
        return await steps.enter_code("12345")

    assert asyncio.run(go()) is True
    assert [call for call in client.calls if call[0] == "send_code"] == [("send_code", "+201001234567")]  # asked once


@pytest.mark.parametrize(
    ("user", "expected"),
    [
        (SimpleNamespace(first_name="Ali", last_name=None, username=None, phone="2010"), Account("Ali", "+2010")),
        (SimpleNamespace(first_name=None, last_name=None, username="ali_k", phone=None), Account("ali_k", "@ali_k")),
        (SimpleNamespace(first_name="", last_name="", username=None, phone="2010"), Account("+2010", "+2010")),
        (SimpleNamespace(first_name=None, last_name=None, username=None, phone=None), Account("Telegram user", "")),
    ],
)
def test_the_account_is_described_by_the_best_name_there_is(user, expected):
    assert describe_account(user) == expected


def test_who_is_signed_in_is_asked_without_leaving_the_connection_open():
    for authorized, expected in ((True, Account("Ali Karam", "@ali")), (False, None)):
        client = FakeAuthClient(authorized=authorized)
        assert asyncio.run(current_account(client)) == expected
        assert client.calls == ["connect", "disconnect"]


def test_signing_out_ends_the_session_and_removes_it_from_the_computer():
    main = session.session_files()[0]
    main.parent.mkdir(parents=True, exist_ok=True)
    main.write_bytes(b"x")
    client = FakeAuthClient()
    asyncio.run(sign_out(client))
    assert "log_out" in client.calls and not session.has_session()


def test_signing_out_while_offline_still_removes_the_session_from_the_computer():
    main = session.session_files()[0]
    main.parent.mkdir(parents=True, exist_ok=True)
    main.write_bytes(b"x")
    client = FakeAuthClient()

    async def offline():
        raise ConnectionError("no network")

    client.connect = offline
    asyncio.run(sign_out(client))
    assert not session.has_session()


# --- the thread the library runs on ---

def test_coroutines_run_on_their_own_thread_and_give_their_results_back():
    import threading

    runner = AsyncThread()
    try:
        async def where():
            return threading.current_thread().name

        assert runner.submit(where()).result(timeout=5) == "telegram"

        async def fail():
            raise ValueError("boom")

        with pytest.raises(ValueError, match="boom"):
            runner.submit(fail()).result(timeout=5)
    finally:
        runner.close()


def test_closing_cancels_what_still_runs_after_it_has_cleaned_up():
    runner = AsyncThread()
    cleaned = []

    async def long_job():
        try:
            await asyncio.sleep(60)
        finally:
            cleaned.append(True)

    future = runner.submit(long_job())
    time.sleep(0.1)
    started = time.monotonic()
    runner.close()
    assert cleaned == [True] and future.cancelled() and time.monotonic() - started < 5
    runner.close()  # closing twice is fine


def test_the_loop_can_be_told_something_from_another_thread():
    runner = AsyncThread()
    try:
        event_set = []

        async def waiter(event):
            await event.wait()
            event_set.append(True)

        event = asyncio.Event()
        future = runner.submit(waiter(event))
        runner.call_soon(event.set)
        future.result(timeout=5)
        assert event_set == [True]
    finally:
        runner.close()
