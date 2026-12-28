"""Keeps the shops of earlier searches, because the free web search has a limit."""

import json
import logging
import re
import threading
from dataclasses import asdict
from datetime import date, timedelta
from pathlib import Path

from ..clock import india_today
from .suppliers import Found

logger = logging.getLogger(__name__)

KEPT_DAYS = 14
MOST_SEARCHES = 200


class SavedShops:
    """One file for everybody. It holds what was searched and never who asked."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()

    @staticmethod
    def _key(item: str, place: str, repair: bool) -> str:
        words = re.sub(r"[\W_]+", " ", f"{item} | {place}".lower()).strip()
        return f"{'repair' if repair else 'buy'} {words}"

    def _read(self) -> dict[str, dict]:
        try:
            return json.loads(self._path.read_text("utf-8"))
        except (OSError, ValueError):
            return {}

    def get(self, item: str, place: str, repair: bool) -> list[Found] | None:
        with self._lock:
            kept = self._read().get(self._key(item, place, repair))
        if not kept or date.fromisoformat(kept["day"]) < india_today() - timedelta(KEPT_DAYS):
            return None
        return [Found(**one) for one in kept["shops"]]

    def day(self, item: str, place: str, repair: bool) -> date | None:
        """When these shops were found, so that an earlier search is never told as a new one."""
        with self._lock:
            kept = self._read().get(self._key(item, place, repair))
        return date.fromisoformat(kept["day"]) if kept else None

    def keep(
        self, item: str, place: str, repair: bool, shops: list[Found], day: date | None = None
    ) -> None:
        if not shops:
            return
        new = {"day": (day or india_today()).isoformat(), "shops": [asdict(one) for one in shops]}
        with self._lock:
            kept = self._read()
            kept.pop(key := self._key(item, place, repair), None)
            kept[key] = new
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                self._path.write_text(
                    json.dumps(dict(list(kept.items())[-MOST_SEARCHES:]), ensure_ascii=False),
                    "utf-8",
                )
            except OSError as problem:
                logger.warning("The shops were not kept: %s", type(problem).__name__)
