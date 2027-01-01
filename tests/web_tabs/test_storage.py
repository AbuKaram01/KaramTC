# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

from web.core.models import Article
from web.core.storage import ArticleStore


def make_article(url="https://site.com/a", title="Title", text="Body text"):
    return Article(url=url, title=title, text=text)


def test_arabic_titles_keep_their_letters_in_the_filename(tmp_path):
    path = ArticleStore(tmp_path).save(make_article(title="مراجعة هاتف: جديد!"))
    assert path.name.startswith("مراجعة-هاتف-جديد-")


def test_same_title_on_different_urls_does_not_overwrite(tmp_path):
    store = ArticleStore(tmp_path)
    first = store.save(make_article(url="https://site.com/1"))
    second = store.save(make_article(url="https://site.com/2"))
    assert first != second and first.exists() and second.exists()


def test_contains_recognises_only_saved_urls(tmp_path):
    store = ArticleStore(tmp_path)
    store.save(make_article(url="https://site.com/1"))
    assert store.contains("https://site.com/1")
    assert not store.contains("https://site.com/2")


def test_file_holds_title_source_and_text(tmp_path):
    path = ArticleStore(tmp_path).save(make_article(title="Hello", text="The body"))
    content = path.read_text(encoding="utf-8")
    assert content.startswith("# Hello")
    assert "- Source: https://site.com/a" in content
    assert "The body" in content


def test_title_without_usable_characters_falls_back_to_a_default_name(tmp_path):
    path = ArticleStore(tmp_path).save(make_article(title="!!!"))
    assert path.name.startswith("article-")


def test_an_article_that_could_not_be_written_is_not_counted_as_saved_and_leaves_no_half_file(tmp_path, monkeypatch):
    import pytest

    import web.core.storage as storage

    store = ArticleStore(tmp_path)

    def fails(path, content, encoding="utf-8"):
        raise OSError("disk full")

    monkeypatch.setattr(storage, "write_atomically", fails)
    with pytest.raises(OSError):
        store.save(make_article(url="https://site.com/1"))
    assert not store.contains("https://site.com/1")
    assert [entry for entry in tmp_path.rglob("*") if entry.is_file()] == []


def test_saving_an_article_again_replaces_it_whole_and_clears_what_a_power_cut_left(tmp_path):
    store = ArticleStore(tmp_path)
    path = store.save(make_article(text="first version"))
    leftover = path.with_name(path.name + ".123.456.tmp")
    leftover.write_text("half of an art", encoding="utf-8")        # what a cut in the middle of a write leaves
    again = store.save(make_article(text="second version"))
    assert again == path and "second version" in path.read_text(encoding="utf-8")
    assert sorted(entry.name for entry in path.parent.iterdir()) == [path.name]


def test_a_half_written_temporary_file_never_counts_as_a_saved_article(tmp_path):
    store = ArticleStore(tmp_path)
    path = store.save(make_article(url="https://site.com/1"))
    path.unlink()
    path.with_name(path.name + ".1.2.tmp").write_text("half", encoding="utf-8")
    assert not store.contains("https://site.com/1")
