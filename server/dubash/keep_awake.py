"""The free host stops a website after 15 quiet minutes, so the website visits itself."""

import logging
import threading
import urllib.request
from collections.abc import Callable

EVERY_SECONDS = 10 * 60

logger = logging.getLogger(__name__)


def visit(address: str) -> None:
    with urllib.request.urlopen(f"{address}/api/health", timeout=30) as reply:  # noqa: S310
        reply.read()


class KeepAwake:
    def __init__(
        self,
        address: str | None,
        every: float = EVERY_SECONDS,
        visit: Callable[[str], None] = visit,
    ) -> None:
        self._stop = threading.Event()
        self._every = every
        self._visit = visit
        if address and address.startswith("https://"):
            threading.Thread(target=self._run, args=(address,), daemon=True).start()

    def _run(self, address: str) -> None:
        while not self._stop.wait(self._every):
            try:
                self._visit(address)
            except Exception as problem:
                logger.warning("The website could not visit itself: %s", type(problem).__name__)

    def close(self) -> None:
        self._stop.set()
