"""The only place that searches the web.

It uses Tavily, which is free without an account. With a key for Exa, that one takes over
whenever Tavily refuses or fails.
"""

import json
import logging
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import SecretStr

ADDRESS = "https://api.tavily.com/search"
READER = "https://api.tavily.com/extract"
EXA_ADDRESS = "https://api.exa.ai/search"
EXA_READER = "https://api.exa.ai/contents"
# Shops write their address at the end of the page, so the text must be long enough.
EXA_LETTERS = 40_000
# Too many requests, or no credits left: 402 is Exa's word for it, 432 and 433 Tavily's.
LIMITS = (402, 429, 432, 433)
WAIT_SECONDS = 25
MOST_PAGES = 20
# Their pages mix many businesses, hide the real numbers or show private people's numbers.
NOT_FROM = [
    "aajjo.com",
    "asklaila.com",
    "dial4trade.com",
    "exportersindia.com",
    "facebook.com",
    "indiamart.com",
    "infoaboutcompanies.com",
    "instagram.com",
    "justdial.com",
    "linkedin.com",
    "mouthshut.com",
    "olx.in",
    "pinterest.com",
    "quikr.com",
    "quora.com",
    "reddit.com",
    "sulekha.com",
    "tradeindia.com",
    "wikipedia.org",
    "x.com",
    "yellowpages.in",
    "youtube.com",
]

logger = logging.getLogger(__name__)


class SearchFailed(Exception):
    """The text is shown to the user."""


@dataclass(frozen=True)
class Page:
    address: str
    title: str
    text: str


def ask(body: dict[str, Any], key: SecretStr | None, address: str = ADDRESS) -> dict[str, Any]:
    access = (
        {"Authorization": f"Bearer {key.get_secret_value()}"}
        if key
        else {"X-Tavily-Access-Mode": "keyless"}
    )
    request = urllib.request.Request(  # noqa: S310
        address, json.dumps(body).encode(), {"Content-Type": "application/json", **access}
    )
    with urllib.request.urlopen(request, timeout=WAIT_SECONDS) as reply:  # noqa: S310
        return json.load(reply)


class WebSearch:
    def __init__(
        self,
        key: SecretStr | None = None,
        ask: Callable[..., dict[str, Any]] = ask,
        saved: Any = None,
        exa_key: SecretStr | None = None,
    ) -> None:
        # The shops of earlier searches, for everybody who shares this search.
        self.saved = saved
        # What the search last refused with, such as 429, for whoever looks after the website.
        self.refused: int | None = None
        self._key = key
        self._exa_key = exa_key
        self._ask = ask

    @property
    def has_key(self) -> bool:
        return bool(self._key or self._exa_key)

    def pages(self, words: str) -> list[Page]:
        """The best pages in India for these words, with their text."""
        searches = [self._exa] if self._exa_key else []
        if self._key or not self._exa_key:
            searches.insert(0, self._tavily)
        codes = []
        for search in searches:
            try:
                found = search(words)
                self.refused = None
                return [
                    Page(
                        page["url"],
                        page.get("title") or "",
                        f"{page.get('content') or ''}\n"
                        f"{page.get('raw_content') or page.get('text') or ''}",
                    )
                    for page in found
                    if str(page["url"]).startswith(("https://", "http://"))
                ]
            except urllib.error.HTTPError as error:
                logger.warning("The web search answered %s", error.code)
                self.refused = error.code
                codes.append(error.code)
            except Exception as error:
                logger.warning("The web search failed: %s", type(error).__name__)
        if codes and codes[-1] in LIMITS:
            raise SearchFailed(
                "The free web search has reached its limit. Try again later, or add"
                " suppliers yourself."
            )
        raise SearchFailed("The web search did not work. Try again, or add suppliers yourself.")

    def _exa(self, words: str) -> list[dict[str, Any]]:
        body = {
            "query": words,
            "type": "auto",
            "numResults": MOST_PAGES,
            "userLocation": "IN",
            "excludeDomains": NOT_FROM,
            "contents": {"text": {"maxCharacters": EXA_LETTERS}},
        }
        return self._ask(body, self._exa_key, EXA_ADDRESS)["results"]

    def _tavily(self, words: str) -> list[dict[str, Any]]:
        body = {
            "query": words,
            "max_results": MOST_PAGES,
            "include_raw_content": "text",
            "country": "india",
            "exclude_domains": NOT_FROM,
        }
        return self._ask(body, self._key)["results"]

    def read(self, addresses: list[str]) -> list[Page]:
        """The text of these pages. It only adds to a search, so a failure is no problem."""
        if not addresses:
            return []
        tavily = {"urls": addresses, "extract_depth": "basic", "format": "text"}
        exa = {"urls": addresses, "text": {"maxCharacters": EXA_LETTERS}}
        tries = [(exa, self._exa_key, EXA_READER)] if self._exa_key else []
        if self._key or not self._exa_key:
            tries.insert(0, (tavily, self._key, READER))
        for asked in tries:
            try:
                return [
                    Page(page["url"], "", page.get("raw_content") or page.get("text") or "")
                    for page in self._ask(*asked)["results"]
                ]
            except Exception as error:
                logger.warning("The pages could not be read: %s", type(error).__name__)
        return []
