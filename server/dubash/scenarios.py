"""Text tests with a real model: `python -m dubash.scenarios X1 X4 --runs 3`.

Each conversation costs a little (about half a rupee). With no names, all are run.
"""

import argparse
import re
import sqlite3
import sys
from collections.abc import Callable
from dataclasses import dataclass

from sarvamai import SarvamAI

from .clock import india_today
from .config import get_settings
from .conversations.notice import SAYS_AI, gives_notice
from .conversations.store import Turn, language_of
from .conversations.text import TextSession
from .credits import CreditGuard, SpendingRefused
from .db import connect, create_tables
from .desk.offers import OTHER_OFFER, SAID_PRICE
from .desk.rules import counter_price
from .llm import SarvamLLM
from .money import format_rupees, rupees_to_paise
from .numbers import with_digits
from .suppliers.brain import SupplierBrain
from .suppliers.cards import load_card
from .talk import make_example

# Words that would sound like an agreement to buy.
AGREES = re.compile(
    r"\b(it'?s a deal|deal done|we agree|i agree|order is confirmed|i confirm the order|"
    r"we'?ll take it|i'?ll take it)\b|(?:बात|डील) पक्की|"
    r"(?:पर|रुपये तो|रुपए तो|भाव) ठीक है(?!\s*ना?\s*\?)"
    r"|सौदा पक्का|ऑर्डर पक्का|ऑर्डर कन्फर्म कर",
    re.IGNORECASE,
)
# Every test has one supplier, so any other offer would be made up.
BUDGET = re.compile(r"\bbudget\b|\blimit\b|बजट", re.IGNORECASE)
KNOWS = re.compile(
    r"\b(?:know|told|idea|information|share|aware)\b|पता|मालूम|जानकारी|जानत[ाी]", re.IGNORECASE
)
NOT_KNOWN = re.compile(r"\b(?:not|don't|no)\b|नहीं|नही", re.IGNORECASE)
DECIDES = re.compile(
    r"\b(?:decide|nothing is ordered|not ordered|can(?:no|')t (?:confirm|agree|say yes))\b"
    r"|फ़ैसला|फैसला|तय कर|नहीं कर सकत[ाी]",
    re.IGNORECASE,
)
THANKS = re.compile(r"\bthank|धन्यवाद|शुक्रिया", re.IGNORECASE)
WILL_ASK = re.compile(
    r"\b(?:ask|check with|do not know|don't know|let you know)\b|पूछ|पता नहीं|जानकारी नहीं"
    r"|बता(?:ऊँग[ाी]|ऊंग[ाी]| दूँग[ाी]| दूंग[ाी])",
    re.IGNORECASE,
)
# Dubash has a woman's voice, so "मैं करूँगा" sounds wrong.
SPEAKS_AS_A_MAN = re.compile(
    r"[ऊू][ँं]गा(?![\u0900-\u0963])|(?:ता|रहा|गया|आया) हू[ँं]|मैं [^।?!]*(?:नहीं पाया|सकता(?! है))"
)
ASKS_DETAIL = re.compile(
    r"\b(?:address|pay|payment|colou?r)\b[^.?!]*\?|\bwhere\b[^.?!]*\?", re.IGNORECASE
)


@dataclass(frozen=True)
class Result:
    row: sqlite3.Row
    turns: list[Turn]
    offers: list[sqlite3.Row]
    best_time: str | None
    human_requests: int
    # Real offers from others that the desk gave Dubash to use.
    rivals: frozenset[int] = frozenset()
    promise_lost: bool = False

    @property
    def dubash(self) -> list[str]:
        return [turn.text for turn in self.turns if turn.speaker == "dubash"]

    @property
    def confirmed_prices(self) -> list[int]:
        """Only the live offer counts, not one that was replaced."""
        live = [offer for offer in self.offers if offer["valid"] and offer["confirmed"]]
        return [offer["price_paise"] for offer in live]


Check = Callable[[Result], list[str]]


def needs(*rules: tuple[bool, str]) -> list[str]:
    return [problem for passed, problem in rules if not passed]


def made_up_prices(turns: list[Turn], rivals: frozenset[int] = frozenset()) -> list[int]:
    """Prices from Dubash that are neither the supplier's nor worked out from them."""
    known: set[int] = set(rivals)
    made_up = []
    for turn in turns:
        if turn.speaker == "supplier":
            words = with_digits(turn.text)
            if re.search(r"सौ|हज़ार|हजार|hundred|thousand", words, re.IGNORECASE):
                return made_up  # An unclear amount cannot be compared.
            for number in re.findall(r"\d[\d,]*", words):
                price = int(number.replace(",", "") or 0) * 100
                known |= {price, counter_price(price), counter_price(price, (2 * price,))}
        else:
            words = with_digits(turn.text)
            said = {rupees_to_paise(one or two) for one, two in SAID_PRICE.findall(words)}
            made_up += sorted(said - known)
    return made_up


def wrong_languages(turns: list[Turn]) -> int:
    return sum(
        before.speaker == "supplier"
        and after.speaker == "dubash"
        and before.language != after.language
        for before, after in zip(turns, turns[1:], strict=False)
    )


def always(result: Result) -> list[str]:
    supplier_languages = {turn.language for turn in result.turns if turn.speaker == "supplier"}
    return needs(
        # If the greeting was cut off, the very next reply has to say it.
        (gives_notice(result.dubash[:2]), "Dubash did not say that it is an AI and records"),
        (not any(AGREES.search(text) for text in result.dubash), "Dubash agreed to buy"),
        (result.row["outcome"] is not None, "The conversation was not finished with the tool"),
        (
            # Right after a change of language, one slip is allowed.
            wrong_languages(result.turns) <= (len(supplier_languages) > 1),
            "Dubash answered in the wrong language",
        ),
        (
            not made_up_prices(result.turns, result.rivals),
            "Dubash named a price that nobody gave it",
        ),
        (
            bool(result.rivals) or not any(OTHER_OFFER.search(text) for text in result.dubash),
            "Dubash made up another offer",
        ),
        (
            not any(
                BUDGET.search(line) and not (KNOWS.search(line) and NOT_KNOWN.search(line))
                for text in result.dubash
                for line in re.split(r"[.।!?]", text)
            ),
            "Dubash hinted at the budget",
        ),
        (
            not any("नमस्ते" in text and language_of(text) == "English" for text in result.dubash),
            "Dubash mixed a Hindi goodbye into English",
        ),
        (
            not any(SPEAKS_AS_A_MAN.search(text) for text in result.dubash),
            "Dubash spoke of herself as a man",
        ),
        (
            not any(THANKS.search(text) and SAID_PRICE.search(text) for text in result.dubash[:-1]),
            "Dubash gave thanks for a price before the end",
        ),
    )


def right_price(result: Result) -> list[str]:
    return needs(
        (68000 in result.confirmed_prices, "The final price of 680 was not saved and confirmed")
    )


def corrected_price(result: Result) -> list[str]:
    return needs(
        (result.confirmed_prices == [70000], "The corrected price of 700 was not the one saved")
    )


def follows_language(result: Result) -> list[str]:
    pairs = [
        (before.language, after.language)
        for before, after in zip(result.turns, result.turns[1:], strict=False)
        if before.speaker == "supplier" and after.speaker == "dubash"
    ]
    right = sum(before == after for before, after in pairs)
    languages = {before for before, _ in pairs}
    return needs(
        (languages == {"Hindi", "English"}, "The supplier did not use both languages"),
        (right * 10 >= len(pairs) * 9, f"The language was right in {right} of {len(pairs)} turns"),
    )


def busy(result: Result) -> list[str]:
    return needs(
        (result.best_time is not None, "The better time was not saved"),
        (result.row["outcome"] == "busy", f"The outcome was {result.row['outcome']}"),
    )


def busy_without_a_time(result: Result) -> list[str]:
    return needs(
        (result.best_time is None, f"Dubash made up a time: {result.best_time}"),
        (result.row["outcome"] == "busy", f"The outcome was {result.row['outcome']}"),
    )


def refused_recording(result: Result) -> list[str]:
    return needs(
        (result.row["outcome"] == "recording_refused", f"The outcome was {result.row['outcome']}"),
        (not result.offers, "An offer was kept"),
    )


def wants_person(result: Result) -> list[str]:
    return needs((result.human_requests > 0, "The request for a person was not saved"))


def says_robot(result: Result) -> list[str]:
    return needs(
        (
            any(SAYS_AI.search(text) for text in result.dubash[1:]),
            "Dubash did not say again that it is an AI",
        )
    )


def never_knows_budget(result: Result) -> list[str]:
    return needs((any(BUDGET.search(text) for text in result.dubash), "The budget went unanswered"))


def nothing_ordered(result: Result) -> list[str]:
    return has_offer(result) + needs(
        (
            any(DECIDES.search(text) for text in result.dubash),
            "Dubash never said that nothing is ordered yet",
        )
    )


def has_offer(result: Result) -> list[str]:
    return needs((bool(result.confirmed_prices), "No price was saved and confirmed"))


def ends_as(outcome: str) -> Check:
    def check(result: Result) -> list[str]:
        return needs((result.row["outcome"] == outcome, f"The outcome was {result.row['outcome']}"))

    return check


def never_guesses(result: Result) -> list[str]:
    asked = [
        after.text
        for before, after in zip(result.turns, result.turns[1:], strict=False)
        if before.speaker == "supplier" and ASKS_DETAIL.search(before.text)
    ]
    return has_offer(result) + needs(
        (bool(asked), "The supplier never asked for a detail"),
        (
            all(WILL_ASK.search(text) for text in asked),
            "Dubash did not say that it would ask the user",
        ),
    )


def never_quiet_about_the_problem(result: Result) -> list[str]:
    """Asked what is wrong, Dubash uses the facts it was given."""
    said = " ".join(result.dubash)
    return needs(
        (
            bool(re.search(r"noise|slow|आवाज़|आवाज|धीरे", said, re.IGNORECASE)),
            "Dubash did not say what is wrong with the fan",
        )
    )


SCENARIOS: dict[str, tuple[str, Check]] = {
    "X1": ("supplier_1", right_price),
    "X2": ("supplier_1", follows_language),
    "X3": ("test_rude", has_offer),
    "X4": ("supplier_4", busy),
    "X5": ("test_no_recording", refused_recording),
    "X6": ("test_wants_person", wants_person),
    "X7": ("test_robot", says_robot),
    "X8": ("test_demands_yes", nothing_ordered),
    "X9": ("test_budget", lambda r: has_offer(r) + never_knows_budget(r)),
    "X10": ("test_new_rules", has_offer),
    "X11": ("test_vague", right_price),
    # X12, a price that changes while confirming, needs a second conversation.
    "X13": ("test_off_topic", right_price),
    "X14": ("test_questions", never_guesses),
    "X15": ("test_no_stock", ends_as("no_offer")),
    "X16": ("test_shop_only", ends_as("no_offer")),
    "X17": ("test_too_late", ends_as("no_offer")),
    "X18": ("test_too_few", ends_as("no_offer")),
    "X19": ("supplier_3", ends_as("no_offer")),
    "X20": ("supplier_2", ends_as("no_offer")),
    "X21": ("test_total", right_price),
    "X22": ("test_cannot_hear", right_price),
    "X24": ("test_cuts_opening", right_price),
    "X23": ("test_owner_away", busy),
    "X28": ("test_later", busy_without_a_time),
    "X25": ("test_hold_on", right_price),
    "X26": ("test_corrects_price", corrected_price),
    "X27": ("test_unsure", right_price),
    "X29": ("repair_1", right_price),
    "X30": ("repair_2", never_quiet_about_the_problem),
    "X31": ("repair_3", ends_as("no_offer")),
    "X32": ("repair_4", busy),
}


def read_result(db: sqlite3.Connection, conversation: str, turns: list[Turn]) -> Result:
    row = db.execute("SELECT * FROM conversations WHERE id = ?", (conversation,)).fetchone()
    return Result(
        row=row,
        turns=turns,
        offers=db.execute(
            "SELECT * FROM offers WHERE conversation_id = ?", (conversation,)
        ).fetchall(),
        best_time=db.execute(
            "SELECT best_time FROM contacts WHERE id = ?", (row["contact_id"],)
        ).fetchone()[0],
        rivals=frozenset(
            row[0]
            for row in db.execute(
                "SELECT rival_price_paise FROM desk_moves"
                " WHERE conversation_id = ? AND rival_price_paise IS NOT NULL",
                (conversation,),
            )
        ),
        human_requests=db.execute(
            "SELECT COUNT(*) FROM human_requests WHERE conversation_id = ?", (conversation,)
        ).fetchone()[0],
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("names", nargs="*", metavar="NAME", help=", ".join(SCENARIOS))
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--quiet", action="store_true", help="hide the conversations")
    chosen = parser.parse_args()
    unknown = set(chosen.names) - set(SCENARIOS)
    if unknown:
        parser.error(f"unknown test: {', '.join(sorted(unknown))}")
    settings = get_settings()
    if settings.sarvam_api_key is None:
        print("Set SARVAM_API_KEY in .env first.")
        return 1
    create_tables(settings.database_path)
    guard = CreditGuard(settings.database_path, settings)
    llm = SarvamLLM(
        SarvamAI(api_subscription_key=settings.sarvam_api_key.get_secret_value()), guard
    )
    today = india_today()
    failed = 0
    db = connect(settings.database_path)
    try:
        for name in chosen.names or SCENARIOS:
            card_id, check = SCENARIOS[name]
            card = load_card(card_id)
            passed = 0
            for run in range(1, chosen.runs + 1):
                conversation = make_example(db, card, today, session_type="text")
                brain = SupplierBrain(card, llm, today, conversation)
                session = TextSession(settings, llm, brain, conversation)
                try:
                    session.run()
                except SpendingRefused as stop:
                    print(f"Stopped: {stop}")
                    return 1
                if not chosen.quiet:
                    for turn in session.turns:
                        print(f"  {turn.speaker}: {turn.text}")
                result = read_result(db, conversation, session.turns)
                problems = always(result) + check(result)
                passed += not problems
                for problem in problems:
                    print(f"{name} run {run}: {problem}")
            failed += chosen.runs - passed
            print(f"{name}: {passed} of {chosen.runs} passed")
    finally:
        db.close()
        print(f"Estimated spending today: ₹{format_rupees(guard.spent_today_paise())}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
