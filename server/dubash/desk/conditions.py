"""What a shop asks for in return for its price: money in advance, payment today, a larger order.

"440 only with 50% advance today, else 500" is not a price of 440. Dubash reads the condition back
and the user sees it before a yes.
"""

import re
from typing import Any

from ..dozens import BY_THE_DOZEN, pieces_in_dozens
from ..money import format_rupees
from ..numbers import with_digits

ADVANCE = r"(?:advance|adwance|token|bayana|deposit|एडवांस|अडवांस|एडवान्स|टोकन|बयाना|पेशगी)"
PERCENT = r"(?:%|percent|per cent|परसेंट|प्रतिशत|टका)"
NOT_NEEDED = re.compile(
    rf"\b(?:no|without|bina|zero)\s+{ADVANCE}|{ADVANCE}\s+(?:\S+\s+){{0,2}}(?:nahi\w*|not|नहीं|मत)"
    rf"|(?:बिना|बगैर)\s+{ADVANCE}|\bnot? need(?:ed)?\b[^.]*{ADVANCE}"
    rf"|don.?t (?:want|need|take)[^.]*{ADVANCE}",
    re.IGNORECASE,
)
SHARE = re.compile(
    rf"(\d{{1,3}})\s*{PERCENT}\s*(?:\S+\s+){{0,2}}?{ADVANCE}"
    rf"|{ADVANCE}\s*(?:\S+\s+){{0,2}}?(\d{{1,3}})\s*{PERCENT}",
    re.IGNORECASE,
)
OTHER_COST = re.compile(
    r"deliver|\b(?:gst|tax|transport|freight)\b|डिल[ीि]वरी|जीएसटी|टैक्स|भाड़ा", re.IGNORECASE
)
HALF = re.compile(
    rf"(?:\bhalf|\baadh[ae]|आधा|आधे)\s+(?:\S+\s+){{0,2}}?{ADVANCE}"
    rf"|{ADVANCE}\s+(?:\S+\s+)?(?:half|aadh[ae]|आधा|आधे)",
    re.IGNORECASE,
)
ALL_OF_IT = re.compile(
    rf"(?:\bfull|\bpo+ra|पूरा|पूरे)\s+(?:\S+\s+){{0,2}}?{ADVANCE}"
    # "Payment पहले आना चाहिए, वरना deal cancel." "Who paid first?" asks for nothing.
    r"|(?:\b(?:payment|paisa|paise)|पेमेंट|पैसा|पैसे|भुगतान) (?:pehle|first|पहले)"
    r"(?=\s*(?:$|[,.।!]|(?:then|only|aana|chahiye|den[ae]|de do|do\b|karna|hoga|lagega)"
    r"|आन[ाे]|चाहिए|देन[ाे]|दे दो|दो\b|करना|होगा|लगेगा))"
    r"|\b(?:full|po+ra) payment (?:first|before|pehle)|(?:पूरा|पूरी) (?:पैसा|पेमेंट) पहले",
    re.IGNORECASE,
)
AMOUNT = re.compile(
    r"(?:₹|\brs\.?)?\s*(\d[\d,]{2,})\s*(?:rupees?|rupay[ae]|रुपये|रुपए)?"
    rf"\s*(?:ka |का |as |in )?{ADVANCE}"
    rf"|{ADVANCE}\s*(?:\S+\s+)?(?:₹|\brs\.?)?\s*(\d[\d,]{{2,}})",
    re.IGNORECASE,
)
# "50% advance dena hoga" asks for it. The word alone, as in "advance booking", does not.
ASKS = re.compile(
    rf"{ADVANCE}\s*(?:\S+\s+){{0,2}}?(?:de\b|den[ae]|do\b|doge|lag\w*|chahi\w*|hoga|bhej\w*|mil\w*|par|pe\b"
    r"|only|required|needed|first|payment|paid|given|must"
    r"|देना|देने|दो|दोगे|लगेगा|चाहिए|होगा|भेज\S*|मिल\S*|पर|पे|पेमेंट)"
    rf"|\b(?:with|need|want|give|pay|send|take|if|agar)\s+(?:\S+\s+){{0,3}}?{ADVANCE}"
    rf"|अगर\s+(?:\S+\s+){{0,3}}?{ADVANCE}|(?<!\bin ){ADVANCE}\s*$",
    re.IGNORECASE,
)
TODAY = r"(?:today|now|right away|immediately|aaj|abhi|turant|आज|अभी|तुरंत)"
PAY = (
    r"(?:pay\w*|payment|paisa|paise|cash|upi|g ?pay|google ?pay|phone ?pe|paytm|online|transfer"
    r"|यूपीआई|जीपे|गूगल पे|फ़ोनपे|फोनपे|ऑनलाइन|ट्रांसफर|पेमेंट|पैसा|पैसे|भुगतान|कैश|नकद)"
)
PAY_TODAY = re.compile(
    rf"\bif\s+(?:you\s+|they\s+|he\s+|she\s+)?pay\w*\s+(?:\S+\s+){{0,2}}?{TODAY}"
    rf"|(?:only|sirf|सिर्फ़|सिर्फ|तभी|agar|अगर)\s+(?:\S+\s+){{0,3}}?(?:{TODAY}\s+(?:\S+\s+)?{PAY}|{PAY}\s+(?:\S+\s+)?{TODAY})"
    rf"|(?:only|sirf|सिर्फ़|सिर्फ|तभी|agar|अगर)\s+(?:\S+\s+){{0,2}}?{PAY}\s+"
    rf"(?:se |से |पर |par |pe )?{TODAY}"
    rf"|{PAY}\s+(?:se |से |पर |par |pe |कर |kar )?{TODAY}(?:\s+(?:hi|ही))?"
    r"(?:\s+(?:kar\w*|do\b|doge|de\b|dena|कर\S*|दो|दोगे|दे)"
    r"|\s*,?\s*(?:warna|varna|nahi to|otherwise|else|वरना|नहीं तो))"
    rf"|{TODAY}\s+(?:hi |ही )?{PAY}\s+(?:\S+\s+){{0,2}}?"
    r"(?:to|tab|tabhi|toh|तो|तब|तभी|hoga|karo|kar|de\w*|होगा|करो|कर|दे\S*)",
    re.IGNORECASE,
)
SAYS_TODAY = re.compile(rf"(?<![\w\u0900-\u0963]){TODAY}(?![\w\u0900-\u0963])", re.IGNORECASE)
CASH = re.compile(
    r"\bcash (?:doge|dene|do) (?:to|toh|pe|par|tab)\b"
    r"|\b(?:only |sirf )cash\b|\bcash (?:only|mein|me|payment)\b|\b(?:if|in|for|with) cash\b"
    r"|\bpay(?:ing)? (?:in )?cash\b|(?:कैश|cash) (?:में|पर|पेमेंट)|नकद|सिर्फ़ कैश|सिर्फ कैश",
    re.IGNORECASE,
)
PIECES = r"(?:pieces?|pcs?|peace|nag|units?|chairs?|kursi\w*|पीस|नग|कुर्सि\S*|इकाई)"
LEAST = re.compile(
    r"\b(?:minimum|min|at ?least|kam se kam|moq)\b[^\d.!?]{0,25}?(?<![₹\d])(\d+)"
    rf"|(?:कम से कम|न्यूनतम|मिनिमम)[^\d.!?।]{{0,25}}?(?<![₹\d])(\d+)"
    rf"|(\d+)\s*(?:{PIECES}\s*)?(?:minimum|min\b|se kam\b|se neeche|से कम|से नीचे|मिनिमम)"
    rf"|\b(?:less|fewer|below|under)\s+(?:than\s+)?(\d+)"
    rf"|(?<![₹\d])(\d+)\s*(?:{PIECES}\s*)?(?:to |तो )?(?:len[ae] (?:pad|hog|hon)|लेन[ाे] (?:पड़|हो))"
    r"|\b(?:must|have to|need to) (?:take|buy|order) (\d+)",
    re.IGNORECASE,
)
SELLS = re.compile(
    rf"(?<![\w\u0900-\u0963]){PIECES}(?![\w\u0900-\u0963])|\b(?:order|orders|sell|take|buy|supply|quantity|len[ae]"
    r"|loge|bech\w*|moq)\b|ऑर्डर|लेना|लेने|लोगे|बेच|माल",
    re.IGNORECASE,
)
SELLS_PIECES = re.compile(
    rf"(?<![\w\u0900-\u0963]){PIECES}(?![\w\u0900-\u0963])|\b(?:sell|supply|bech\w*)\b|बेच",
    re.IGNORECASE,
)
REFUSES_LESS = re.compile(
    r"\b(?:nahi\w*|not|no|can.?t|don.?t|won.?t|never)\b|नहीं|n't\b", re.IGNORECASE
)
ABOUT_LESS = re.compile(r"kam\b|neeche|less|fewer|below|under|कम(?! से)|नीचे", re.IGNORECASE)
# "Delivery is free above 40 pieces" is no free delivery for an order of 20.
FREE = r"(?:free|muft|फ्री|फ़्री|मुफ़्त|मुफ्त)"
# A day, a distance and an amount of money are no number of pieces.
NO_PIECES = (
    r"(?![\d,]*\d|[\d,]*\s*(?:₹|rs\b|rup|रुप|km\b|kilom|कि|st\b|nd\b|rd\b|th\b|din\b|day|दिन|baje|बजे|%"
    r"|o.?clock|ta+ri+kh|tareekh|तारीख|jan|feb|mar(?:ch)?\b|apr|may\b|june?\b|july?\b|aug|sep|oct|nov|dec"
    r"|जन|फ़र|फर|मार्च|अप्रै|मई|जून|जुला|अग|सित|अक्|नव|दिस))"
)
FREE_FROM = re.compile(
    rf"\b(?:above|over|from|for|on|beyond|more than|at least)\s+(\d+){NO_PIECES}"
    rf"|(?<![₹\d])(\d+){NO_PIECES}\s*(?:{PIECES}\s+)?(?:se\s+|ke\s+|से\s+|के\s+)?"
    r"(?:zy?ada|jyada|upar|oopar|pe|par|or more|and above|ज़्यादा|ज्यादा|ऊपर|पर|पे)"
    r"(?![\w\u0900-\u0963])",
    re.IGNORECASE,
)
# "5000 se upar delivery free" is more likely about rupees.
MONEY_FROM = 500
# "Kam se kam 460 ek chair ka lagega" is a price.
PRICE_OF_ONE = re.compile(
    r"\b(?:ek|one) (?:\w+ )?k[aie]\b|\b(?:each|apiece|for one|per \w+|ek ka)\b"
    r"|एक (?:\S+ )?(?:का|की|के)(?![\w\u0900-\u0963])|का एक",
    re.IGNORECASE,
)
CLAUSES = re.compile(r"(?:[^,.!?।]|(?<=\d)[,.](?=\d))+[,.!?।]?")


def conditions_said(words: str, quantity: int) -> dict[str, Any]:
    """The new values of the conditions in Terms. Nothing that was not said is in it."""
    text = with_digits(words.replace("’", "'"))
    told: dict[str, Any] = {}
    parts = [one for one in CLAUSES.findall(text) if not one.rstrip().endswith("?")]
    said = " ".join(parts)
    sentences = [""]
    for part in parts:
        sentences[-1] += part
        if part.rstrip()[-1:] in ("।", ".", "!"):
            sentences.append("")
    if NOT_NEEDED.search(said):
        told |= {"advance": False, "advance_percent": 0, "advance_paise": 0}
    elif re.search(ADVANCE, said, re.IGNORECASE) or ALL_OF_IT.search(said):
        share = next(filter(None, map(_share, sentences)), None)
        amount = next(filter(None, map(AMOUNT.search, sentences)), None)
        percent = 100 if ALL_OF_IT.search(said) else 50 if HALF.search(said) else None
        if share:
            percent = int(share[1] or share[2])
        if percent and 0 < percent <= 100:
            told |= {"advance": True, "advance_percent": percent, "advance_paise": 0}
        elif amount:
            paise = int((amount[1] or amount[2]).replace(",", "")) * 100
            told |= {"advance": True, "advance_percent": 0, "advance_paise": paise}
        elif ASKS.search(said):
            told["advance"] = True
    if PAY_TODAY.search(said) or (
        told.get("advance")
        and any(SAYS_TODAY.search(one) and re.search(ADVANCE, one, re.IGNORECASE) for one in parts)
    ):
        told["pay_today"] = True
    if CASH.search(said):
        told["cash"] = True
    if least := _least(parts, quantity):
        told["least"] = least
    for part in parts:
        if re.search(FREE, part, re.IGNORECASE) and re.search(
            r"deliver|डिलीवरी|डिलिवरी", part, re.IGNORECASE
        ):
            start = FREE_FROM.search(part)
            many = int(start[1] or start[2]) if start else 0
            if many > quantity and (many < MONEY_FROM or re.search(PIECES, part, re.IGNORECASE)):
                told["delivery"] = "extra"
    return told


def _share(sentence: str) -> re.Match[str] | None:
    """The part paid in advance. "Delivery 9% extra, send an advance" has none."""
    left = []
    for clause in re.split(r",|\b(?:and|aur)\b|और", sentence):
        other = re.search(PERCENT, clause, re.IGNORECASE) and OTHER_COST.search(clause)
        if not other or re.search(ADVANCE, clause, re.IGNORECASE):
            left.append(clause)
    return next(filter(None, map(SHARE.search, left)), None) or SHARE.search(", ".join(left))


def _least(parts: list[str], quantity: int) -> int | None:
    """The smallest order that they take, if the user's order is smaller."""
    found = []
    for part in parts:
        if BY_THE_DOZEN.search(part) and quantity % 12:
            found.append(-(-quantity // 12) * 12)
        clause = pieces_in_dozens(part)
        for one in LEAST.finditer(clause):
            number = int(next(filter(None, one.groups())))
            less = ABOUT_LESS.search(re.sub(r"kam se kam|कम से कम", "", one[0], flags=re.I))
            if less and not (REFUSES_LESS.search(clause) and SELLS_PIECES.search(clause)):
                continue
            if PRICE_OF_ONE.search(clause):
                continue
            # "430 se kam nahi hoga" is about the price.
            if SELLS.search(clause) and not re.match(r"\s*(?:₹|rs|rup|रुप)", clause[one.end() :]):
                found.append(number)
    found = [one for one in found if quantity < one <= quantity * 50]
    return max(found, default=None)


def in_english(terms: Any) -> str:
    """For after "with": "with 50% paid in advance, today"."""
    parts = []
    if terms.advance:
        how = (
            "the full amount"
            if terms.advance_percent == 100
            else f"{terms.advance_percent:g}%"
            if terms.advance_percent
            else f"{format_rupees(terms.advance_paise)} rupees"
            if terms.advance_paise
            else "part of the money"
        )
        parts.append(f"{how} paid in advance{' today' if terms.pay_today else ''}")
    elif terms.pay_today:
        parts.append("the payment made today")
    if terms.cash:
        parts.append("payment in cash")
    if terms.least:
        parts.append(f"a minimum order of {terms.least}")
    return " and ".join(parts)


def in_hindi(terms: Any) -> str:
    parts = []
    today = "आज ही " if terms.pay_today else ""
    if terms.advance:
        how = (
            "पूरा"
            if terms.advance_percent == 100
            else f"{terms.advance_percent:g}%"
            if terms.advance_percent
            else f"{format_rupees(terms.advance_paise)} रुपये"
            if terms.advance_paise
            else "कुछ"
        )
        parts.append(f"{today}{how} एडवांस देने पर")
    elif terms.pay_today:
        parts.append("आज ही पेमेंट करने पर")
    if terms.cash:
        parts.append("कैश में पेमेंट पर")
    if terms.least:
        parts.append(f"कम से कम {terms.least} के ऑर्डर पर")
    return " और ".join(parts)
