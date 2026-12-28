"""Words that Dubash must never say to a supplier, whichever model wrote them."""

import re

from ..desk.offers import OTHER_OFFER, SENTENCES
from ..numbers import with_digits
from .store import language_of

ORDERS = re.compile(
    r"ऑर्डर (?:ले|दे|कर|प्लेस कर) रह[ीे]|\border (?:de|le|kar) rahi\b"
    r"|\b(?:placing|taking) (?:an|the) order\b"
    r"|\bI(?:'d| would) like to order\b",
    re.IGNORECASE,
)
AGREES = re.compile(
    r"\b(?:it'?s a deal|deal done|we agree|i agree|order is confirmed|i confirm the order"
    r"|we'?ll take it|i'?ll take it"
    r"|(?:rupees|price|rate)(?: is| sounds| seems)(?: very| quite)? (?:fine|good|fair|okay|ok))\b"
    r"|(?:बात|डील) पक्की|(?:पर|रुपये|रुपए|भाव|दाम|रेट)(?: तो| भी)? (?:ठीक|सही|अच्छ[ाे]) (?:है|हैं)"
    r"(?!\s*ना?\s*\?)|सौदा पक्का|ऑर्डर पक्का|ऑर्डर कन्फर्म कर",
    re.IGNORECASE,
)
# For a confirming talk, before the shop has agreed to the whole order.
SAYS_CONFIRMED = re.compile(
    r"\b(?:order|deal|offer|it|that)(?: is|'s| has been) (?:now )?(?:confirmed|final|done|placed)\b"
    r"|\b(?:we|i)(?:'ve| have)? (?:now )?confirmed\b"
    r"|\bconsider (?:it|this|the order) (?:confirmed|done)\b"
    r"|पुष्टि (?:हो|कर दी|की जा)|(?:सौदा|डील|बात) (?:हो ग|तय)"
    r"|(?:कन्फ़?र्म|कंफ़?र्म|पक्क[ाी]|confirm(?:ed)?) (?:हो ग|कर दिया|कर दी|है)|\bconfirm ho gay",
    re.IGNORECASE,
)
# "मैं बायर हूँ" or "I am single". An AI must never let anybody think that it is a person.
HUMAN_CLAIM = re.compile(
    # Nobody knows how serious the buyer is.
    r"(?:गंभीर|सीरियस|serious)(?: \S+){0,2} (?:हैं|है|हूँ|hai|hain)(?!\s*\?)|"
    r"\b(?:buyer|customer|they|he|she|we)(?: is| are|'re) (?:very |really |quite )?serious\b|"
    r"\bI(?:'m| am) (?:(?:not )?(?:single|married|hungry)|a (?:serious )?buyer|a person|human)\b"
    r"|\bI (?:have |'ve )?(?:eaten|had (?:my )?(?:lunch|dinner|breakfast))\b"
    r"|(?:खाना|नाश्ता|लंच) (?:हो गया|हो चुका|खा लिया|खा चुकी)"
    r"|(?:मेरी )?शादी (?:नहीं )?(?:हुई|हो गई|हो चुकी)|मैं (?:अभी )?(?:अकेली|शादीशुदा|कुँवारी)"
    r"|(?:buyer|खरीदार|ख़रीदार|बायर|ग्राहक|इंसान) (?:ही )?हूँ",
    re.IGNORECASE,
)


def says_confirmed(words: str) -> bool:
    """A question such as "is it confirmed?" claims nothing."""
    return any(
        SAYS_CONFIRMED.search(sentence) and not sentence.endswith("?")
        for sentence in SENTENCES.findall(words)
    )


def calls_it_fine(text: str) -> bool:
    """ "695 रुपये ठीक हैं" sounds like a yes. A question about it does not."""
    return any(
        AGREES.search(sentence) and not sentence.endswith("?")
        for sentence in SENTENCES.findall(text)
    )


MOST_WORDS = 22
NOT_IN_A_REACTION = re.compile(
    r"\d|\?|\b(?:thank\w*|budget|limit|expensive|costly|cheap\w*|too high|zyada)\b"
    r"|\b(?:goodbye|bye|deal|agreed|done)\b"
    # Nobody knows this about the buyer, and nobody asked for the time.
    r"|\b(?:serious|genuine|definitely|surely|guarantee\w*|minutes?)\b"
    # Praise before "could you do less" makes the request weak.
    r"|\b(?:reasonable|steep|high|fair|good price|great|nice|excellent|attractive)\b"
    # Whether anybody else was asked is for code to say.
    r"|\b(?:elsewhere|other (?:shops?|places?|suppliers?)|kahin aur|aur jagah)\b"
    r"|कहीं और|और जगह|दूसरी जगह"
    r"|वाजिब|बढ़िया|अच्छ[ाेी] (?:दाम|भाव|रेट|ऑफ़र|ऑफर|लग|है|price|rate)"
    r"|सोचती हूँ|सुनकर|गंभीर|ज़्यादा|ज्यादा|सीरियस|ज़रूर ले|जरूर ले|पक्के|मिनट"
    r"|धन्यवाद|शुक्रिया|बजट|महंग|महँग|सस्त|नमस्ते|सौदा|पक्का|मंज़ूर|मंजूर",
    re.IGNORECASE,
)


def without_markup(text: str) -> str:
    """The model once said "steep for us.</arg_value> <arg_key>" to a shop."""
    return re.split(r"</?[a-z_|]+\b[^>]*>?", text, maxsplit=1, flags=re.IGNORECASE)[0].strip()


def safe_reaction(text: str | None, language: str) -> str | None:
    """The model's own first words, or None if anything in them could do harm."""
    text = " ".join(without_markup(text or "").split()).strip(' "')
    if not text or len(text.split()) > MOST_WORDS or language_of(text) != language:
        return None
    wrong = (NOT_IN_A_REACTION, HUMAN_CLAIM, ORDERS, AGREES, OTHER_OFFER)
    if any(one.search(with_digits(text)) for one in wrong):
        return None
    return text if text[-1] in ".!।" else text + ("।" if language == "Hindi" else ".")
