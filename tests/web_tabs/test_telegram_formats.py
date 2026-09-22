# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The file formats offered to choose from, what typing another one means, and what a selection says."""

import pytest

from web.telegram.formats import (
    ALL_FORMATS,
    GROUPS,
    KNOWN,
    Format,
    TypeSelection,
    join_types,
    read_typed,
    split_types,
)

PDF = next(format_ for format_ in ALL_FORMATS if format_.extensions == ("pdf",))
JPEG = next(format_ for format_ in ALL_FORMATS if "jpeg" in format_.extensions)
EBOOKS = next(format_ for format_ in ALL_FORMATS if "epub" in format_.extensions)


def test_every_format_is_written_the_way_the_archiver_compares_it():
    for _title, formats in GROUPS:
        for format_ in formats:
            for extension in format_.extensions:
                assert extension == extension.lower().strip() and not extension.startswith(".")


def test_no_extension_is_offered_twice_and_no_format_or_group_name_is_repeated():
    extensions = [extension for format_ in ALL_FORMATS for extension in format_.extensions]
    assert len(extensions) == len(set(extensions)) == len(KNOWN)
    labels = [format_.label for format_ in ALL_FORMATS] + [title for title, _formats in GROUPS]
    assert len(labels) == len(set(labels))


def test_the_common_formats_of_telegram_are_in_the_list():
    for needed in ("pdf", "docx", "xlsx", "jpg", "png", "mp4", "mkv", "mp3", "ogg", "zip", "rar", "apk", "epub"):
        assert needed in KNOWN


def test_a_format_says_which_extensions_it_stands_for():
    assert Format("JPEG", ("jpg", "jpeg")).shown == ".jpg  .jpeg"


def test_what_is_typed_is_read_as_formats_in_the_order_typed_without_repeats():
    assert read_typed("epub, .DjVu mobi; epub") == (["epub", "djvu", "mobi"], [])
    assert read_typed("") == ([], []) and read_typed(" , ;; ") == ([], [])
    assert read_typed("pdf\u060c docx\u061b zip") == (["pdf", "docx", "zip"], [])  # the Arabic comma and semicolon


def test_what_cannot_be_the_end_of_a_file_name_is_set_aside_not_accepted():
    accepted, ignored = read_typed("a/b, pdf, x" * 1 + ", " + "y" * 21 + ", c:d")
    assert accepted == ["pdf", "x"] and ignored == ["a/b", "y" * 21, "c:d"]


def test_formats_are_kept_in_the_settings_as_a_sorted_comma_list_and_read_back():
    assert join_types({"mp4", "pdf", "jpg"}) == "jpg,mp4,pdf" and join_types([]) == ""
    assert split_types("jpg,mp4,pdf") == frozenset({"jpg", "mp4", "pdf"})
    assert split_types("") == frozenset() and split_types("pdf,,a/b,MP4") == frozenset({"pdf", "mp4"})


def test_nothing_chosen_means_every_kind_of_file():
    selection = TypeSelection()
    assert selection.selected == frozenset() and selection.summary() == "All types" and selection.extras == ()


def test_ticking_a_format_chooses_all_its_extensions_and_unticking_takes_them_all_away():
    selection = TypeSelection()
    selection.set_checked(JPEG, True)
    assert selection.selected == frozenset({"jpg", "jpeg"}) and selection.is_checked(JPEG)
    selection.set_checked(PDF, True)
    selection.set_checked(JPEG, False)
    assert selection.selected == frozenset({"pdf"}) and not selection.is_checked(JPEG)


def test_a_format_with_only_some_of_its_extensions_chosen_is_partly_ticked():
    selection = TypeSelection({"epub"})
    assert selection.is_partly_checked(EBOOKS) and not selection.is_checked(EBOOKS)
    selection.set_checked(EBOOKS, True)
    assert selection.is_checked(EBOOKS) and not selection.is_partly_checked(EBOOKS)
    assert not selection.is_partly_checked(PDF)


def test_a_format_that_is_not_in_the_list_is_added_chosen_and_offered_from_then_on():
    selection = TypeSelection({"pdf"})
    accepted, ignored = selection.add("djvu, pdf, a/b")
    assert accepted == ["djvu", "pdf"] and ignored == ["a/b"]
    assert selection.selected == frozenset({"pdf", "djvu"}) and selection.extras == ("djvu",)  # pdf was in the list
    selection.set_extra_checked("djvu", False)
    assert selection.selected == frozenset({"pdf"}) and selection.extras == ("djvu",)  # still offered, not chosen


def test_a_chosen_format_unknown_to_the_list_is_offered_even_when_the_settings_forgot_it():
    selection = TypeSelection({"pdf", "djvu"}, extras={"fb3"})
    assert selection.extras == ("djvu", "fb3") and selection.selected == frozenset({"pdf", "djvu"})


def test_forgetting_an_added_format_stops_offering_and_choosing_it():
    selection = TypeSelection({"djvu"}, extras={"fb3"})
    selection.forget("djvu")
    assert selection.extras == ("fb3",) and selection.selected == frozenset()


def test_clearing_chooses_nothing_but_keeps_what_the_user_added():
    selection = TypeSelection({"pdf", "djvu"})
    selection.clear()
    assert selection.selected == frozenset() and selection.extras == ("djvu",)


def test_damaged_values_in_the_settings_are_left_out():
    selection = TypeSelection({"pdf", "a/b", ""}, extras={"x y", "ok"})
    assert selection.selected == frozenset({"pdf"}) and selection.extras == ("ok",)


@pytest.mark.parametrize(
    ("chosen", "text"),
    [
        ({"pdf"}, "pdf"),
        ({"pdf", "mp4", "jpg", "jpeg"}, "pdf, jpg, mp4"),  # a whole format is named once, by its first extension
        ({"pdf", "mp4", "jpg", "mp3"}, "pdf, mp3, jpg +1"),  # whole formats first, then the lone extensions
        ({"pdf", "docx", "doc", "zip", "rar", "djvu"}, "pdf, doc, zip +2"),
    ],
)
def test_the_summary_names_the_first_three_and_counts_the_rest(chosen, text):
    assert TypeSelection(chosen).summary() == text
