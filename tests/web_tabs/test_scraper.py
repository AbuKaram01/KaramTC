# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

from pathlib import Path

import pytest

from web.core.config import ScraperConfig
from web.core.extractor import ArticleExtractor
from web.core.models import ScrapeStatus
from web.core.scraper import Scraper
from web.core.storage import ArticleStore

from pages import FakeFetcher, article_page

SAVED, SKIPPED, FAILED = ScrapeStatus.SAVED, ScrapeStatus.SKIPPED, ScrapeStatus.FAILED
JS_SHELL = "<html><body><div id='app'></div></body></html>"


def make_scraper(tmp_path, *fetchers, **config_overrides) -> Scraper:
    config = ScraperConfig(**config_overrides)
    extractor = ArticleExtractor(config.min_text_length)
    return Scraper(list(fetchers), extractor, ArticleStore(tmp_path), config)


def statuses(scraper: Scraper, *urls: str) -> list[ScrapeStatus]:
    return [event.status for event in scraper.scrape(urls)]


def test_single_article_is_saved(tmp_path):
    url = "https://site.com/2026/post/"
    scraper = make_scraper(tmp_path, FakeFetcher({url: article_page()}))
    events = list(scraper.scrape([url]))
    assert [event.status for event in events] == [SAVED]
    assert events[0].url == url and Path(events[0].detail).exists()


def test_every_link_is_one_article_saved_in_the_order_given(tmp_path):
    urls = [f"https://site.com/{name}/" for name in "cab"]
    scraper = make_scraper(tmp_path, FakeFetcher({url: article_page(url) for url in urls}))
    events = list(scraper.scrape(urls))
    assert [event.url for event in events] == urls and {event.status for event in events} == {SAVED}


def test_a_page_full_of_links_is_saved_as_the_one_page_it_is_and_nothing_is_followed(tmp_path):
    """A category page given as a link is just a page: no article is searched for in it."""
    listing = "https://site.com/category/news/"
    fetcher = FakeFetcher({listing: article_page("a long page")})
    scraper = make_scraper(tmp_path, fetcher)
    assert statuses(scraper, listing) == [SAVED]
    assert fetcher.requested == [listing]


def test_a_link_that_cannot_be_read_is_reported_and_the_next_link_goes_on(tmp_path):
    good, missing = "https://site.com/good/", "https://site.com/missing/"
    scraper = make_scraper(tmp_path, FakeFetcher({good: article_page()}))
    events = list(scraper.scrape([missing, good]))
    assert [event.status for event in events] == [FAILED, SAVED]
    assert events[0].url == missing


def test_a_link_given_twice_is_saved_once(tmp_path):
    url = "https://site.com/2026/post/"
    scraper = make_scraper(tmp_path, FakeFetcher({url: article_page()}))
    assert statuses(scraper, url, url) == [SAVED]


def test_a_single_string_is_refused_instead_of_being_read_letter_by_letter(tmp_path):
    scraper = make_scraper(tmp_path, FakeFetcher({}))
    with pytest.raises(TypeError, match="as a list"):
        scraper.scrape("https://site.com/2026/post/")


def test_nothing_to_save_is_nothing_happening(tmp_path):
    assert statuses(make_scraper(tmp_path, FakeFetcher({}))) == []


def test_already_saved_article_is_skipped_on_the_next_run(tmp_path):
    url = "https://site.com/2026/post/"
    scraper = make_scraper(tmp_path, FakeFetcher({url: article_page()}))
    assert statuses(scraper, url) == [SAVED]
    assert statuses(scraper, url) == [SKIPPED]


def test_browser_is_used_only_when_the_plain_page_has_no_article(tmp_path):
    url = "https://site.com/2026/post/"
    http, browser = FakeFetcher({url: JS_SHELL}), FakeFetcher({url: article_page()})
    scraper = make_scraper(tmp_path, http, browser)
    assert statuses(scraper, url) == [SAVED]
    assert browser.requested == [url]


def test_a_page_that_is_not_found_does_not_wake_the_browser(tmp_path):
    url = "https://site.com/gone/"
    http, browser = FakeFetcher({}), FakeFetcher({url: article_page()})
    scraper = make_scraper(tmp_path, http, browser)
    [event] = scraper.scrape([url])
    assert event.status is FAILED and browser.requested == []


def test_unreadable_page_is_reported_not_raised(tmp_path):
    url = "https://site.com/2026/post/"
    scraper = make_scraper(tmp_path, FakeFetcher({url: JS_SHELL}))
    [event] = scraper.scrape([url])
    assert event.status is FAILED and "No readable content" in event.detail


def test_leaving_the_context_closes_every_fetcher(tmp_path):
    fetchers = [FakeFetcher({}), FakeFetcher({})]
    with make_scraper(tmp_path, *fetchers):
        pass
    assert all(fetcher.closed for fetcher in fetchers)
