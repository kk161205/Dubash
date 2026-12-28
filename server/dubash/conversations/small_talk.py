"""What Dubash may say beside the bargain: nothing untrue, nothing made up and nothing odd."""

import re

from ..desk.offers import SENTENCES, wants_rival
from .store import language_of

# "Kitna mil raha hai aur kahin?"
ASKS_ELSEWHERE = re.compile(
    r"\b(?:elsewhere|other (?:shops?|places?|offers?|suppliers?|prices?)|anyone else|somewhere else"
    r"|(?:aur|or) ka(?:hin|un)|kahin (?:aur|or)|aur jagah|doosr[aei] (?:dukaan|jagah))\b[^.!]*\?"
    r"|(?:और कहीं|कहीं और|और जगह|दूसरी (?:जगह|दुकान))[^।!]*\?",
    re.IGNORECASE,
)
NO_OTHER_PRICE = {
    "Hindi": "जी, अभी मेरे पास और कोई दाम नहीं है।",
    "English": "I do not have another price yet.",
}
WHICH_SHOP = re.compile(
    r"\b(?:which|what) (?:shop|store|supplier|dealer)\b|\bwho (?:gave|is giving|offered|told)\b"
    r"(?!.*\bnumber)"
    r"|\bkaun ?s[aei] (?:dukaa?n|shop)|\bkis (?:dukaa?n|shop)\b|कौन ?स[ाीे] (?:दुकान|शॉप|shop)"
    r"|किस (?:दुकान|shop)|(?:दुकान|shop) का नाम|\b(?:dukaa?n|shop) ka na+m\b"
    r"|\bname of (?:that|the|this|your) (?:other )?(?:shop|store|supplier|dealer)\b"
    r"|(?:नाम|\bna+m) (?:बताओ|बताइए|बता दो|bata\w*)(?: do)? (?:उस|us) (?:दुकान|dukaa?n|shop)"
    # "Who gave this price?", but not "who gave you my number?"
    r"|(?:किस ?ने|\bkis ?ne\b)(?: \S+){0,3} (?:भाव|दाम|रेट|rate|price|offer|daam|bhaa?v)"
    r"|(?:भाव|दाम|रेट|rate|price|offer|daam|bhaa?v)(?: \S+){0,2} (?:किस ?ने|kis ?ne)",
    re.IGNORECASE,
)
NO_NAMES = {
    "Hindi": "जी, दुकान का नाम तो मैं नहीं बता सकती।",
    "English": "I cannot tell you the name of the shop.",
}
STILL_ASKING = {
    "Hindi": "जी, मैं और दुकानों से भी दाम पूछ रही हूँ।",
    "English": "I am asking other shops for their prices too.",
}

# "अभी मेरे पास और कोई दाम नहीं है", which was said to shops that had asked for nothing.
NO_OTHER = re.compile(
    r"और (?:किसी )?(?:का |से )?(?:कोई )?(?:दाम|भाव|रेट|ऑफ़र|ऑफर|दुकान|price|offer)[^,.।?!]*नहीं"
    r"|(?:दुकान|shop) (?:का नाम|की जानकारी)[^,.।?!]*(?:पास|पता|मालूम)[^,.।?!]*नहीं"
    r"|\b(?:no|not have|n't have)(?: \w+)? (?:other|another) (?:price|offer|quote)"
    r"|\b(?:not|n't) (?:know|have)[^,.?!]*\b(?:shop|supplier)\b",
    re.IGNORECASE,
)
# "इसलिए", when what came before it is gone.
JOINS = re.compile(r"^\s*(?:तो|इसलिए|पर|लेकिन|बस|और|so|but|and)\s+", re.IGNORECASE)
JOINED = re.compile(r",?\s*(?:पर|लेकिन|और|but|and|so)?\s*,?\s*$", re.IGNORECASE)

PLACE = (
    r"(?:school|college|office|home|house|hotel|hostel|temple|wedding|party|clinic|hospital|factory"
    r"|घर|स्कूल|कॉलेज|ऑफ़िस|ऑफिस|दफ़्तर|दफ्तर|होटल|हॉस्टल|मंदिर|शादी|पार्टी|क्लिनिक|अस्पताल|फ़ैक्ट्री|फैक्ट्री)"
)
# "ये school के लिए हैं", after "home or school?". Nobody had told Dubash.
WHAT_FOR = re.compile(
    rf"(?<![\w\u0900-\u0963])(?P<hindi>{PLACE}) (?:ही )?(?:के लिए|में|पर) "
    r"(?:ही )?(?:है|हैं|चाहिए|रख|लग|भेज|जा|इस्तेमाल)"
    rf"|\b(?:for|to|at|in) (?:a |an |the |my |our |their )?(?P<english>{PLACE})\b",
    re.IGNORECASE,
)
ASKS_PLACE = re.compile(
    r"कहाँ|कहां|किधर|किस घर|पता (?:क्या|बता)|\b(?:where|address|kahan?|kidhar)\b"
    r"|किसके लिए|किस के लिए|किस काम|\b(?:what for|for whom|whom|kiske liye|kis kaam)\b"
    rf"|{PLACE}[^,.।?!]*(?:या|\bor\b|\bya\b)",
    re.IGNORECASE,
)
SENT_THERE = re.compile(r"भेज|रख|पहुँचा|\b(?:send|sent|deliver\w*|bhej\w*|rakh\w*)\b", re.IGNORECASE)
PRICE_WORDS = re.compile(
    r"दाम|भाव|रेट|कितन|ऑफ़र|ऑफर|मिल रह|\b(?:price|rate|offer|quote|kitn\w*|bhaa?[vw]|daam)s?\b",
    re.IGNORECASE,
)
WILL_ASK = {
    "Hindi": "जी, यह मैं {buyer} से पूछकर बताऊँगी।",
    "English": "I will ask {buyer} about that.",
}

# Nobody asks the buyer about these.
PERSONAL = re.compile(
    r"बच्च|शादी|भाई|बहन|परिवार|बीवी|पति|पत्नी|उम्र|सेहत|चाय|खाना|\bfees?\b|फ़ीस|फीस|जन्मदिन"
    r"|\b(?:health|child\w*|kids?|marri\w*|wedding|wife|husband|brother|sister|family|birthday"
    r"|bachch?\w*|shaadi|shadi|bhai|behen|chai|khana|lunch|dinner|cricket|match|weather)\b"
    r"|मौसम|क्रिकेट|मैच",
    re.IGNORECASE,
)
ASKS_BUYER = re.compile(
    r"पूछ ?(?:लूँ|लूं|कर|ूँग|ूंग)|\b(?:i.?ll|i will|let me) (?:ask|check with)\b", re.IGNORECASE
)
# "The stock is low" judges no price, and the colour is a question for the buyer.
THE_GOODS = re.compile(
    r"स्टॉक|रंग|साइज़|साइज|मॉडल|ब्रांड|आवाज़|आवाज"
    r"|\b(?:stocks?|colou?rs?|rang|sizes?|models?|brands?|material|quality)\b",
    re.IGNORECASE,
)
NO_ANSWER = re.compile(
    r"\b(?:not|n't) (?:have|know)[^.?!]*\b(?:answer|that|information)\b"
    r"|नहीं जानती|(?:पता|जानकारी) नहीं",
    re.IGNORECASE,
)
# It already says that it cannot give the name.
NAMELESS = re.compile(r"नाम|\bname\b", re.IGNORECASE)
NOT_KNOWN = {"Hindi": "जी, यह तो मैं नहीं जानती।", "English": "That I do not know."}

# "यह तो बहुत कम लग रहा है" about a first price, and nonsense about whose fault a delay is.
JUDGES = re.compile(
    r"(?:बहुत|काफ़ी|काफी|थोड़ा|ज़रा|ज्यादा|ज़्यादा) (?:ही )?(?:कम|ज़्यादा|ज्यादा|ऊँचा|ऊंचा|महंगा|महँगा|सस्ता) "
    r"(?:लग|है|हो)|(?:कम|ज़्यादा|ज्यादा|ठीक नहीं|सही नहीं) लग रह"
    r"|\b(?:sounds?|seems?|looks?|is|that'?s) (?:\w+ )?(?:low|high|cheap|expensive|steep|costly)\b"
    r"|मेरी (?:कोई )?(?:ज़िम्मेदारी|जिम्मेदारी)|\bmy responsibility\b",
    re.IGNORECASE,
)


def asks_elsewhere(words: str) -> bool:
    """What other shops give. "At home or somewhere else?" is about the delivery."""
    return any(
        ASKS_ELSEWHERE.search(one) and not (ASKS_PLACE.search(one) or SENT_THERE.search(one))
        for one in SENTENCES.findall(words)
    ) and not (ASKS_PLACE.search(words) and not PRICE_WORDS.search(words))


def only_what_is_true(
    text: str, heard: str, buyer: str | None, facts: str, *, others: bool, rival_told: bool
) -> str:
    """The text without the sentences that Dubash cannot know, or has no reason to say.

    `others` is whether more shops are asked, and `rival_told` whether this one heard their price.
    """
    language = language_of(text)
    who = buyer or ("अपने ग्राहक" if language == "Hindi" else "my customer")
    if buyer and language == "Hindi":
        who = f"{buyer} जी"
    kept: list[str] = []

    def instead(line: str) -> None:
        if line not in kept:
            kept.append(line)

    hides = rival_told and WHICH_SHOP.search(heard) and not NAMELESS.search(text)
    if hides and not NO_OTHER.search(text):
        kept.append(NO_NAMES[language])
    for sentence in SENTENCES.findall(text):
        one = sentence.strip()
        if hides and (ASKS_BUYER.search(one) or NO_ANSWER.search(one)):
            continue
        if NO_OTHER.search(one):
            if WHICH_SHOP.search(heard) and (rival_told or others):
                instead(NO_NAMES[language])
            elif asks_elsewhere(heard) or wants_rival(heard):
                if not (others or rival_told):
                    kept.append(one)
                    continue
                instead(STILL_ASKING[language])
            one = _without(NO_OTHER, one)
        elif (found := WHAT_FOR.search(one)) and not one.endswith("?") and ASKS_PLACE.search(heard):
            place = found["hindi"] or found["english"]
            if not re.search(rf"\bfor (?:\w+ )?{place}\b|{place} के लिए", facts, re.IGNORECASE):
                instead(WILL_ASK[language].format(buyer=who))
                one = ""
        elif ASKS_BUYER.search(one) and _is_personal(one, heard):
            if not any(PERSONAL.search(before) for before in kept):
                line = NOT_KNOWN[language]
                instead(line.removeprefix("जी, ") if kept else line)
            one = ""
        elif JUDGES.search(one) and not THE_GOODS.search(one):
            one = _without(JUDGES, one) if one.endswith("?") else ""
        if one:
            kept.append(one)
    if kept and all(one.strip(" ,.।!") in ("जी", "Yes", "") for one in kept):
        return ""
    return " ".join(kept)


def _is_personal(sentence: str, heard: str) -> bool:
    if PERSONAL.search(sentence):
        return True
    about_goods = ASKS_PLACE.search(heard) or THE_GOODS.search(f"{sentence} {heard}")
    return bool(PERSONAL.search(heard)) and not about_goods


def _without(wrong: re.Pattern[str], sentence: str) -> str:
    """ "I have no other price, so what is yours?" keeps its question."""
    end = sentence[-1] if sentence[-1] in ".।!?" else ""
    clauses = [one for one in sentence.rstrip(".।!?").split(",") if one.strip()]
    kept: list[str] = []
    dropped = False
    for clause in clauses:
        if wrong.search(clause):
            dropped = True
            continue
        kept.append((JOINS.sub("", clause) if dropped else clause).strip())
        dropped = False
    if not kept or [one.strip() for one in kept] == ["जी"]:
        return ""
    return JOINED.sub("", ", ".join(kept)) + (end or "")
