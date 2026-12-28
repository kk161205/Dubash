"""Finds suppliers from the command line: `python -m dubash.finder "plastic chairs" Jaipur`.

It costs a few paise for Sarvam 105B. Add `--repair` for a repair or another service.
"""

import argparse
import logging
import sys

from sarvamai import SarvamAI

from ..config import get_settings
from ..credits import CreditGuard, SpendingRefused
from ..db import create_tables
from ..llm import SarvamLLM
from .suppliers import find_suppliers
from .web import SearchFailed, WebSearch


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("what")
    parser.add_argument("place")
    parser.add_argument("--repair", action="store_true")
    asked = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(format="%(message)s")
    logging.getLogger("dubash.finder").setLevel(logging.INFO)
    settings = get_settings()
    if not settings.sarvam_api_key:
        print("Set SARVAM_API_KEY in .env first.")
        return 1
    create_tables(settings.database_path)
    guard = CreditGuard(settings.database_path, settings)
    client = SarvamAI(api_subscription_key=settings.sarvam_api_key.get_secret_value())
    try:
        found = find_suppliers(
            WebSearch(settings.tavily_api_key, exa_key=settings.exa_api_key),
            SarvamLLM(client, guard),
            asked.what,
            asked.place,
            repair=asked.repair,
        )
    except (SearchFailed, SpendingRefused) as problem:
        print(problem)
        return 1
    for one in found:
        print(f"{one.name} | {one.phone} | {one.area or '-'} | {one.known_for or '-'}")
        print(f"  {one.source}")
    print(
        f"{len(found)} suppliers. Estimated spending today: ₹{guard.spent_today_paise() / 100:.2f}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
