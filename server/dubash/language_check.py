"""Tries the user's side with Sarvam in every language. Paid, about ₹0.70 for each language.

`python -m dubash.language_check Tamil Odia` tries two, and no name tries all. Each check:
Bulbul speaks a request, Saaras writes it down, Sarvam 105B plans it, and Sarvam Translate
puts a report into the same language. `--bill FILE` reads a bill with Document AI instead.
"""

import argparse
import sys
from pathlib import Path

from sarvamai import SarvamAI

from .clock import india_today
from .config import get_settings
from .credits import CreditGuard, SpendingRefused
from .db import create_tables
from .documents import SarvamDocuments
from .languages import LANGUAGES
from .llm import SarvamLLM
from .planner.plan import TaskCard, make_plan
from .speech import WAV_HEADER_BYTES, SarvamSpeech
from .translate import SarvamTranslate

# "I need 50 plastic chairs by 5 January. Not more than 700 rupees for one."
REQUESTS = {
    "Hindi": "मुझे 5 जनवरी तक 50 प्लास्टिक की कुर्सियाँ चाहिए। एक के 700 रुपये से ज़्यादा नहीं।",
    "English": "I need 50 plastic chairs by 5 January. Not more than 700 rupees for one.",
    "Bengali": "আমার 5 জানুয়ারির মধ্যে 50টা প্লাস্টিকের চেয়ার দরকার। একটার জন্য 700 টাকার বেশি নয়।",
    "Gujarati": "મારે 5 જાન્યુઆરી સુધીમાં 50 પ્લાસ્ટિકની ખુરશી જોઈએ છે. એકના 700 રૂપિયાથી વધારે નહીં.",
    "Kannada": "ನನಗೆ ಜನವರಿ 5ರ ಒಳಗೆ 50 ಪ್ಲಾಸ್ಟಿಕ್ ಕುರ್ಚಿಗಳು ಬೇಕು. ಒಂದಕ್ಕೆ 700 ರೂಪಾಯಿಗಿಂತ ಹೆಚ್ಚು ಬೇಡ.",
    "Malayalam": "എനിക്ക് ജനുവരി 5നകം 50 പ്ലാസ്റ്റിക് കസേരകൾ വേണം. ഒന്നിന് 700 രൂപയിൽ കൂടരുത്.",
    "Marathi": "मला 5 जानेवारीपर्यंत 50 प्लास्टिकच्या खुर्च्या हव्या आहेत. एकीसाठी 700 रुपयांपेक्षा जास्त नको.",
    "Odia": "ମୋର ଜାନୁଆରୀ 5 ସୁଦ୍ଧା 50ଟି ପ୍ଲାଷ୍ଟିକ ଚେୟାର ଦରକାର। ଗୋଟିଏ ପାଇଁ 700 ଟଙ୍କାରୁ ଅଧିକ ନୁହେଁ।",
    "Punjabi": "ਮੈਨੂੰ 5 ਜਨਵਰੀ ਤੱਕ 50 ਪਲਾਸਟਿਕ ਦੀਆਂ ਕੁਰਸੀਆਂ ਚਾਹੀਦੀਆਂ ਹਨ। ਇੱਕ ਲਈ 700 ਰੁਪਏ ਤੋਂ ਵੱਧ ਨਹੀਂ।",
    "Tamil": "எனக்கு ஜனவரி 5க்குள் 50 பிளாஸ்டிக் நாற்காலிகள் வேண்டும். ஒன்றுக்கு 700 ரூபாய்க்கு மேல் வேண்டாம்.",
    "Telugu": "నాకు జనవరి 5 లోపు 50 ప్లాస్టిక్ కుర్చీలు కావాలి. ఒక్కదానికి 700 రూపాయల కంటే ఎక్కువ వద్దు.",
}
REPORT = (
    "The best offer is from Sharma Store: ₹680 each, ₹34,000 in all, with delivery by 30 December."
    " City Traders was busy. Nothing is agreed yet. Shall I go ahead?"
)
SUPPLIERS = ("Sharma Store", "City Traders")


def wrong_in(card: TaskCard, language: str) -> list[str]:
    """What the plan got wrong. An empty list means that it is right."""
    checks = {
        f"language is {card.user_language}": card.user_language == language,
        f"item is {card.item}": "chair" in (card.item or "").lower(),
        f"quantity is {card.quantity}": card.quantity == 50,
        f"day is {card.needed_by}": card.needed_by is not None
        and (card.needed_by.month, card.needed_by.day) == (1, 5),
        f"limit is {card.max_price_rupees}": card.max_price_rupees == "700",
    }
    return [problem for problem, right in checks.items() if not right]


def check(
    language: str, llm: SarvamLLM, speech: SarvamSpeech, translate: SarvamTranslate
) -> list[str]:
    known = LANGUAGES[language]
    sound = speech.speak(REQUESTS[language], language_code=known.code, speaker=known.voice)
    seconds = min(30.0, (len(sound) - WAV_HEADER_BYTES) / 32000)
    heard = speech.listen(sound, "request.wav", seconds)
    print(f"  heard ({heard.language_code}): {heard.text}")
    wrong = wrong_in(make_plan(llm, heard.text, india_today()), language)
    if language not in ("Hindi", "English"):
        print(f"  report: {translate.from_english(REPORT, language, SUPPLIERS)}")
    return wrong


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("languages", nargs="*", metavar="language")
    parser.add_argument("--bill", type=Path)
    asked = parser.parse_args()
    if unknown := set(asked.languages) - set(LANGUAGES):
        parser.error(f"Unknown: {', '.join(unknown)}. Choose from {', '.join(LANGUAGES)}.")
    # Windows terminals cannot always print Indian letters.
    sys.stdout.reconfigure(encoding="utf-8")
    settings = get_settings()
    if not settings.sarvam_api_key:
        print("Set SARVAM_API_KEY in .env first.")
        return 1
    create_tables(settings.database_path)
    guard = CreditGuard(settings.database_path, settings)
    client = SarvamAI(api_subscription_key=settings.sarvam_api_key.get_secret_value())
    llm = SarvamLLM(client, guard)
    before = guard.spent_today_paise()
    failed = 0
    if asked.bill:
        words = SarvamDocuments(client, guard).read(asked.bill.read_bytes())
        print(words, make_plan(llm, words, india_today(), paper=True), sep="\n\n")
    else:
        for language in asked.languages or LANGUAGES:
            print(language)
            try:
                wrong = check(
                    language, llm, SarvamSpeech(client, guard), SarvamTranslate(client, guard)
                )
            except SpendingRefused as refused:
                print(refused)
                return 1
            except Exception as error:
                wrong = [f"{type(error).__name__}: {error}"]
            failed += bool(wrong)
            print("  passed" if not wrong else f"  FAILED: {'; '.join(wrong)}")
    print(f"Spent about ₹{(guard.spent_today_paise() - before) / 100:.2f}.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
