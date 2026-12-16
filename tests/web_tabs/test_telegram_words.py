# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Words and phrases to look for: how they are typed and how a text is compared with them."""

import pytest

from web.telegram.words import fold, folded, matches, read_words


def test_words_are_split_at_commas_semicolons_and_new_lines():
    typed = "sale, discount;free shipping\nnew arrivals"
    assert read_words(typed) == ("sale", "discount", "free shipping", "new arrivals")


def test_the_arabic_comma_and_semicolon_split_too():
    assert read_words("\u062e\u0635\u0645\u060c \u0639\u0631\u0636\u061b \u0645\u062c\u0627\u0646\u0627") == (
        "\u062e\u0635\u0645", "\u0639\u0631\u0636", "\u0645\u062c\u0627\u0646\u0627",
    )


def test_a_phrase_keeps_its_spaces_but_not_the_extra_ones():
    assert read_words("  free   shipping ,\tbig   sale  ") == ("free shipping", "big sale")
    assert read_words("big\nsale") == ("big", "sale")  # a new line separates, it does not join


def test_nothing_typed_gives_no_words_and_empty_pieces_are_dropped():
    assert read_words("") == () and read_words(" , ;;\n ,") == ()


def test_a_word_typed_twice_counts_once_even_when_spelled_differently_and_the_first_spelling_stays():
    typed = "Sale, sale, SALE, \u0623\u062d\u0645\u062f, \u0627\u062d\u0645\u062f"
    assert read_words(typed) == ("Sale", "\u0623\u062d\u0645\u062f")


def test_the_case_of_letters_does_not_matter():
    assert fold("Hello WORLD") == fold("hello world") == "hello world"
    assert fold("STRASSE") == fold("stra\u00dfe")


def test_the_marks_over_arabic_letters_do_not_matter():
    assert fold("\u0645\u064f\u062d\u064e\u0645\u0651\u064e\u062f") == fold("\u0645\u062d\u0645\u062f")
    assert fold("\u0623\u0647\u0644\u0627\u064b") == fold("\u0627\u0647\u0644\u0627")  # a tanween


def test_the_stretching_of_a_word_does_not_matter():
    assert fold("\u0645\u0640\u0640\u0640\u062d\u0645\u062f") == fold("\u0645\u062d\u0645\u062f")


def test_every_shape_of_the_alef_is_the_same_letter():
    plain = fold("\u0627\u062d\u0645\u062f")
    for shape in ("\u0623", "\u0625", "\u0622", "\u0671"):
        assert fold(shape + "\u062d\u0645\u062f") == plain


def test_the_dotless_ya_and_the_persian_letters_are_the_arabic_ones():
    assert fold("\u0639\u0644\u0649") == fold("\u0639\u0644\u064a")
    assert fold("\u06a9\u062a\u0627\u0628") == fold("\u0643\u062a\u0627\u0628")  # the Persian kaf
    assert fold("\u0645\u0635\u0631\u06cc") == fold("\u0645\u0635\u0631\u064a")  # the Persian ya


def test_the_ta_marbuta_and_the_ha_stay_different_letters():
    assert fold("\u0645\u062f\u0631\u0633\u0629") != fold("\u0645\u062f\u0631\u0633\u0647")


def test_the_digits_of_every_script_are_the_same():
    assert fold("\u0661\u0662\u0663") == fold("\u06f1\u06f2\u06f3") == fold("123") == "123"


def test_a_ligature_is_the_letters_it_stands_for():
    assert fold("\ufefb") == fold("\u0644\u0627")  # the lam-alef of a font's presentation forms


def test_spaces_and_new_lines_count_as_one_space():
    assert fold("free \n\n  shipping\tnow") == "free shipping now"


def test_a_text_matches_when_it_has_any_of_the_words():
    words = folded(["sale", "free shipping"])
    assert matches(words, "Big SALE today") and matches(words, "get Free\nShipping now")
    assert not matches(words, "nothing here") and not matches(words, "free and shipping apart")


def test_a_word_is_found_inside_a_longer_one_like_in_a_search():
    assert matches(folded(["port"]), "The report is ready")


def test_arabic_is_found_whatever_the_marks_and_the_shape_of_the_alef():
    welcome = "\u0623\u064e\u0647\u0652\u0644\u064b\u0627 \u0628\u0643\u0645"
    assert matches(folded(["\u0627\u0647\u0644\u0627"]), welcome)


def test_without_words_nothing_matches_and_a_word_of_only_marks_is_no_word():
    assert not matches((), "any text") and folded(["\u0640\u0640", "", "ok"]) == ("ok",)


@pytest.mark.parametrize("text", ["", "   ", "\n"])
def test_an_empty_text_matches_nothing(text):
    assert not matches(folded(["sale"]), text)
