# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Words and phrases to look for in the text of messages and in file names: how they are typed, and how a text is
compared with them.

The comparison ignores what a reader ignores: the case of letters, the marks over Arabic letters, the stretching
(tatweel) of a word, the different shapes of the alef, and the digits of the different scripts.
"""

import re
import unicodedata
from collections.abc import Sequence

_SEPARATORS = re.compile(r"[,;\n\u060c\u061b]+")  # a comma, a semicolon, a new line, and the Arabic comma and semicolon

# Small marks over and under Arabic letters, and the tatweel that stretches a word: left out.
_LEFT_OUT = {code: None for code in (*range(0x064B, 0x0660), 0x0670, 0x0640)}
# What is the same to a reader is made the same: every alef is a plain alef, the dotless ya is a ya, the Persian
# kaf and ya are the Arabic ones, and the digits of the Arabic and Persian scripts are 0 to 9.
_SAME = {
    **{ord(letter): "\u0627" for letter in "\u0623\u0625\u0622\u0671"},
    ord("\u0649"): "\u064a",
    ord("\u06cc"): "\u064a",
    ord("\u06a9"): "\u0643",
    **{0x0660 + digit: str(digit) for digit in range(10)},
    **{0x06F0 + digit: str(digit) for digit in range(10)},
}
_TABLE = {**_LEFT_OUT, **_SAME}


def read_words(text: str) -> tuple[str, ...]:
    """The words and phrases typed in ``text``, split at commas, semicolons and new lines (the Arabic ones too), as
    they were typed, without the empty ones and without repeats (two spellings that compare the same count once)."""
    words: list[str] = []
    seen: set[str] = set()
    for piece in _SEPARATORS.split(text):
        word = " ".join(piece.split())
        key = fold(word)
        if key and key not in seen:
            seen.add(key)
            words.append(word)
    return tuple(words)


def fold(text: str) -> str:
    """``text`` as it is compared: see the module's description. Spaces and new lines count as one space."""
    return " ".join(unicodedata.normalize("NFKC", text).casefold().translate(_TABLE).split())


def folded(words: Sequence[str]) -> tuple[str, ...]:
    """The words as they are compared, without the ones that are nothing once folded."""
    return tuple(key for key in (fold(word) for word in words) if key)


def matches(words: Sequence[str], text: str) -> bool:
    """Whether ``text`` has at least one of ``words`` (already folded, see ``folded``) in it."""
    haystack = fold(text)
    return any(word in haystack for word in words)
