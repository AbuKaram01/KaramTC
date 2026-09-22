# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Turning what people type or paste into the links of articles."""

from urllib.parse import urlsplit


def normalize_url(text: str) -> str | None:
    """Accept what people actually type: 'example.com/post' becomes 'https://example.com/post'.

    Returns None when ``text`` cannot be a web link: it is empty, has a space, is not http or https, or its address
    is a bare word like "hello" (a real address has a dot, or is localhost, or is an IPv6 number).
    """
    text = text.strip()
    if not text or " " in text:
        return None
    if "://" not in text:
        text = f"https://{text}"
    parts = urlsplit(text)
    if parts.scheme not in ("http", "https"):
        return None
    host = parts.hostname or ""
    return text if "." in host or ":" in host or host == "localhost" else None


def parse_links(text: str) -> tuple[list[str], list[str]]:
    """Split pasted text into links: ``(the links, in order and without repeats, the pieces that are not links)``.

    Links may be separated by spaces or line breaks, so a whole list can be pasted at once.
    """
    links: list[str] = []
    rejected: list[str] = []
    for piece in text.split():
        link = normalize_url(piece)
        if link is None:
            rejected.append(piece)
        elif link not in links:
            links.append(link)
    return links, rejected
