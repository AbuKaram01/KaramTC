# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The product name and the tagline.

Both are defined once, in src/config.py. The files below cannot import it, so they repeat the tagline as text; this
test fails until they all say what config.TAGLINE says. To change the tagline, edit config.TAGLINE, then the places
this test names.
"""

from pathlib import Path

import config

ROOT = Path(__file__).resolve().parent.parent

# Files that repeat the tagline word for word.
TAGLINE_FILES = (
    "README.md",
    f"data/{config.APP_ID}.desktop",
    "packaging/build.sh",
    "scripts/install-windows.ps1",
)


def read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def test_the_application_id_and_the_website_end_with_the_product_name():
    assert config.APP_ID.endswith(f".{config.APP_NAME}")
    assert config.WEBSITE.endswith(f"/{config.APP_NAME}")


def test_the_readme_opens_with_the_product_name_and_the_tagline():
    lines = read("README.md").splitlines()
    assert lines[0] == f"# {config.APP_NAME}"
    assert lines[2] == f"*{config.TAGLINE}*"


def test_every_file_that_repeats_the_tagline_says_the_same_thing():
    for relative in TAGLINE_FILES:
        assert config.TAGLINE in read(relative), f"{relative} does not contain the tagline from config.py"


def test_the_desktop_entry_is_named_after_the_product():
    entry = read(f"data/{config.APP_ID}.desktop")
    assert f"Name={config.APP_NAME}\n" in entry
    assert f"Icon={config.APP_ID}\n" in entry
