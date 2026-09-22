# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Ties fetching, extraction and storage together: it saves the articles whose links it is given.

Nothing here prints or reads input: scrape() yields ScrapeEvent objects, so a
window or a test can drive it the same way.
"""

from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path

from .config import CRAWLER_NAME, ScraperConfig
from .extractor import ArticleExtractor
from .fetching import (
    BrowserFetcher,
    Fetcher,
    FetchError,
    HttpFetcher,
    PoliteFetcher,
    RobotsChecker,
)
from .models import Article, ScrapeEvent, ScrapeStatus
from .storage import ArticleStore


class Scraper:
    def __init__(
        self,
        fetchers: Sequence[Fetcher],
        extractor: ArticleExtractor,
        store: ArticleStore,
        config: ScraperConfig,
    ):
        """`fetchers` are tried in order: the cheap one first, the browser last."""
        self._fetchers = fetchers
        self._extractor = extractor
        self._store = store
        self._config = config

    def __enter__(self) -> "Scraper":
        return self

    def __exit__(self, *exc_info) -> None:
        for fetcher in self._fetchers:
            fetcher.close()

    def scrape(self, urls: Iterable[str]) -> Iterator[ScrapeEvent]:
        """Yield one event per link, in the order given; a link given twice is saved once.

        Every link is the link of one article: nothing is searched for. A link that cannot be
        read is reported and the next one goes on. Stop iterating to cancel.
        """
        if isinstance(urls, str):  # checked now, not when the first event is asked for
            raise TypeError("scrape() takes the links as a list, not as one string")
        return self._scrape_each(dict.fromkeys(urls))

    def _scrape_each(self, urls: Iterable[str]) -> Iterator[ScrapeEvent]:
        for url in urls:
            yield self._scrape_article(url)

    def _scrape_article(self, url: str) -> ScrapeEvent:
        if self._store.contains(url):
            return ScrapeEvent(ScrapeStatus.SKIPPED, url, "already saved")
        try:
            article = self._fetch_article(url)
        except FetchError as error:
            return ScrapeEvent(ScrapeStatus.FAILED, url, str(error))
        return ScrapeEvent(ScrapeStatus.SAVED, url, str(self._store.save(article)))

    def _fetch_article(self, url: str) -> Article:
        """Fetch with each fetcher in turn until the page holds an article."""
        last_error = FetchError(f"No readable content at {url}")
        for fetcher in self._fetchers:
            try:
                article = self._extractor.extract(fetcher.fetch(url), url=url)
            except FetchError as error:
                if error.is_not_found:
                    raise
                last_error = error
                continue
            if article:
                return article
        raise last_error


def build_scraper(output_dir: Path, config: ScraperConfig = ScraperConfig()) -> Scraper:
    """Wire up the default components. Use as `with build_scraper(...) as scraper:`."""
    http = HttpFetcher(config)
    robots = RobotsChecker(http, CRAWLER_NAME) if config.respect_robots else None
    fetchers: list[Fetcher] = [PoliteFetcher(http, config.request_delay_seconds, robots)]
    if config.use_browser_fallback:
        fetchers.append(BrowserFetcher(config))
    return Scraper(
        fetchers, ArticleExtractor(config.min_text_length), ArticleStore(output_dir), config
    )
