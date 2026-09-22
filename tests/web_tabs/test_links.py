# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Turning typed or pasted text into the links of articles."""

import pytest

from web.core.links import normalize_url, parse_links


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("example.com/post", "https://example.com/post"),
        ("  http://example.com/a  ", "http://example.com/a"),
        ("https://example.com", "https://example.com"),
        ("", None),
        ("not a url", None),
        ("ftp://example.com/file", None),
        ("http://", None),
        ("hello", None),
        ("localhost:8000/post", "https://localhost:8000/post"),
        ("http://127.0.0.1:8765/2026/post/", "http://127.0.0.1:8765/2026/post/"),
        ("http://[::1]:8000/a", "http://[::1]:8000/a"),
    ],
)
def test_normalize_url(typed, expected):
    assert normalize_url(typed) == expected


def test_one_link_is_one_link():
    assert parse_links("example.com/a") == (["https://example.com/a"], [])


def test_links_separated_by_spaces_or_line_breaks_are_all_found_in_order():
    pasted = "https://a.com/1\nexample.org/2   \r\n\thttp://c.net/3\n"
    assert parse_links(pasted) == (["https://a.com/1", "https://example.org/2", "http://c.net/3"], [])


def test_a_link_pasted_twice_is_kept_once():
    assert parse_links("a.com/1 b.com/2 https://a.com/1") == (["https://a.com/1", "https://b.com/2"], [])


def test_the_pieces_that_are_not_links_are_given_back():
    links, rejected = parse_links("a.com/1 ftp://x.com/y hello")
    assert links == ["https://a.com/1"] and rejected == ["ftp://x.com/y", "hello"]


def test_nothing_at_all_gives_nothing():
    assert parse_links("") == ([], []) and parse_links(" \n ") == ([], [])
