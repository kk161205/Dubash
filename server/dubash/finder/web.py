"""The only place that searches the web. It uses Tavily, which is free without an account."""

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
    ) -> None:
        # The shops of earlier searches, for everybody who shares this search.
        self.saved = saved
        # What the search last refused with, such as 429, for whoever looks after the website.
        self.refused: int | None = None
        self._key = key
        self._ask = ask

    def pages(self, words: str) -> list[Page]:
        """The best pages in India for these words, with their text."""
        body = {
            "query": words,
            "max_results": MOST_PAGES,
            "include_raw_content": "text",
            "country": "india",
            "exclude_domains": NOT_FROM,
        }
        try:
            found = self._ask(body, self._key)["results"]
            self.refused = None
            return [
                Page(
                    page["url"],
                    page.get("title") or "",
                    f"{page.get('content') or ''}\n{page.get('raw_content') or ''}",
                )
                for page in found
                if str(page["url"]).startswith(("https://", "http://"))
            ]
        except urllib.error.HTTPError as error:
            logger.warning("The web search answered %s", error.code)
            self.refused = error.code
            if error.code in (429, 432, 433):
                raise SearchFailed(
                    "The free web search has reached its limit. Try again later, or add"
                    " suppliers yourself."
                ) from None
        except Exception as error:
            logger.warning("The web search failed: %s", type(error).__name__)
        raise SearchFailed("The web search did not work. Try again, or add suppliers yourself.")

    def read(self, addresses: list[str]) -> list[Page]:
        """The text of these pages. It only adds to a search, so a failure is no problem."""
        if not addresses:
            return []
        body = {"urls": addresses, "extract_depth": "basic", "format": "text"}
        try:
            return [
                Page(page["url"], "", page.get("raw_content") or "")
                for page in self._ask(body, self._key, READER)["results"]
            ]
        except Exception as error:
            logger.warning("The pages could not be read: %s", type(error).__name__)
            return []
