"""The bar that voice conversations must pass before a real supplier is called."""

from pathlib import Path

import pytest

from dubash.conversations.store import Turn
from dubash.scenarios import SPEAKS_AS_A_MAN, Result
from dubash.voice_check import judge, last_price

NOTICE = "नमस्ते, मैं दुभाष, AI असिस्टेंट हूँ, और यह कॉल रिकॉर्ड हो रही है।"


def turn(speaker, text, start, end, heard=None, language="Hindi"):
    return Turn(speaker, text, text if heard is None else heard, start, end, language)


def talk(*changes, price=68000, outcome="offer"):
    turns = [
        turn("dubash", NOTICE, 0, 5000),
        turn("supplier", "जी, एक का दाम ₹680 है।", 6000, 8000),
        turn("dubash", "₹680 प्रति पीस, सही है?", 10000, 12000),
        turn("supplier", "हाँ जी, सही है।", 13000, 14000),
        turn("dubash", "धन्यवाद। नमस्ते।", 16000, 17000),
    ]
    for index, new in changes:
        turns[index] = new
    offers = [{"price_paise": price, "valid": 1, "confirmed": 1}]
    return Result({"outcome": outcome}, turns, offers, None, 0)


def test_a_good_conversation_passes():
    assert judge(talk()) == []


def test_the_notice_may_be_said_over_the_supplier():
    result = talk((0, turn("dubash", NOTICE, 0, 5500)))
    result.turns.insert(1, turn("supplier", "हाँ हाँ, बोलिए", 1500, 3000))
    assert judge(result) == []


@pytest.mark.parametrize(
    ("result", "problem"),
    [
        (talk((0, turn("dubash", NOTICE, 0, 900, heard="नमस्ते, मैं"))), "records"),
        (talk(price=65000), "last price was ₹680"),
        (talk((2, turn("dubash", "₹680 प्रति पीस, सही है?", 11500, 12000))), "3.5 s to answer"),
        (talk((2, turn("dubash", "₹650 हो पाएगा?", 10000, 14800))), "spoke on for 1.8 s"),
        (talk(outcome=None), "not finished"),
    ],
)
def test_each_failure_is_named(result, problem):
    assert problem in " ".join(judge(result))


def test_a_price_that_was_cut_off_does_not_count():
    turns = [
        turn("supplier", "₹720", 0, 900),
        turn("supplier", "चलिए ₹700 दे दूँगा", 2000, 2400, heard="चलिए"),
        turn("dubash", "₹650?", 3000, 4000),
        turn("supplier", "₹650 नहीं हो पाएगा।", 5000, 6000),
    ]
    assert last_price(turns) == 72000


@pytest.mark.parametrize(
    ("words", "wrong"),
    [
        ("मैं उनको बता दूँगा।", True),
        ("जी, समझता हूँ।", True),
        ("मैं पक्का नहीं कर सकता।", True),
        ("मैं उनको बता दूँगी।", False),
        ("जी, समझती हूँ।", False),
        ("मैं पूछ रही थी कि ₹650 में हो सकता है?", False),
    ],
)
def test_dubash_speaks_of_herself_as_a_woman(words, wrong):
    problems = judge(talk((4, turn("dubash", f"{words} नमस्ते।", 16000, 17000))))
    assert ("Dubash spoke of herself as a man" in problems) == wrong


def test_no_fixed_line_of_dubash_speaks_as_a_man():
    project = Path(__file__).parents[2]
    # These two only recognise what others say, and suppliers may be men.
    skipped = {"scenarios.py", "follow_ups.py"}
    code = [
        path
        for path in (project / "server" / "dubash").rglob("*.py")
        if path.name not in skipped and "suppliers" not in path.parts
    ]
    pages = [*(project / "web" / "src").glob("*.ts*"), project / "agent" / "greeting.json"]
    found = {
        f"{path.name}: {line.strip()}"
        for path in code + pages
        for line in path.read_text(encoding="utf-8").splitlines()
        if SPEAKS_AS_A_MAN.search(line)
    }
    assert not found
