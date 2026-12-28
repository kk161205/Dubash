"""Finds the prices in a supplier's words. People rarely say "rupees": "chalo 760", "575 le lo".

Every price gets a ₹, so that the other checks can rely on it. A piece count, a date, a size and
the cost of the tempo are not prices.
"""

import re

from ..numbers import small_number, with_digits

RUPEES = (
    r"(?:rupees?|rupaye|rupay|rs|रुपये|रुपए|रुपया|रूपये|रूपए|₹"
    r"|ரூபாய்|ரூபா|రూపాయలు|రూపాయల|రూపాయి|টাকা)"
)
NUMBER = re.compile(r"(?<![\d.,])\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|(?<![\d.])\d+(?:\.\d+)?")
MARKED = re.compile(r"(?:₹|\brs\.?)\s*$", re.IGNORECASE)
AFTER_MARK = re.compile(rf"\s*(?:/-|{RUPEES}(?![a-z]))", re.IGNORECASE)
NOT_A_PRICE = re.compile(
    r"\s*-?\s*(?:%|percent|per cent|प्रतिशत|परसेंट"
    r"|फ़ीसदी|फीसदी|pieces?|pcs?|peace|nos?\b|units?|chairs?"
    r"|kursi\w*|bricks?|eggs?|cups?|pens?|plates?|copies|cards?|tiles?|bottles?|bags?|sets?|dozen|darjan|days?|din|weeks?|hafte|months?|mahin\w*|years?|saal|hours?"
    r"|ghante|minutes?|baje|am\b|pm\b|kg|kilo|quintals?|tonn?e?s?\b|met(?:re|er)s?\b|packets?|box(?:es)?\b|bori|rolls?\b|grams?|gm|ml|lit\w*|inch\w*|feet|ft|cm|mm|kms?\b|kilomet\w*|किमी|किलोमीटर|watt|volt"
    r"|th\b|st\b|nd\b|rd\b|ta+r[ie]+kh|shops?|suppliers?"
    r"|jan\w*|feb\w*|mar(?:ch)?\b|apr\w*|may\b|june?|july?|aug\w*|sep\w*|oct\w*|nov\w*|dec\w*"
    r"|पीस|नग|कुर्सि\S*|कुर्सी|बोतल\S*|बैग\S*|दिन|हफ़्त\S*|हफ्त\S*|महीन\S*|साल|घंट\S*|मिनट|बजे|किलो|क्विंटल|लीटर|मीटर|इंच"
    r"|बोरी|बोरे|पैकेट|डिब्ब\S*|फुट"
    r"|கிலோ|குவிண்டால்|லிட்டர்|மீட்டர்|பீஸ்|நாற்காலி|பாட்டில்|பை\S*|மூட்டை|நாட்கள்|நாள்|வாரம்|மாதம்|மணி"
    r"|కిలో|క్వింటాల్|లీటర్|మీటర్|పీస్|కుర్చీ|బాటిల్|సీసా|సంచి|సంచు|బస్తా|రోజు|వార|నెల|గంట"
    r"|কেজি|কিলো|কুইন্টাল|লিটার|মিটার|পিস|টা(?!কা)|টি|খানা|চেয়ার|বোতল|ব্যাগ|বস্তা|দিন|সপ্তাহ|মাস|ঘণ্টা"
    r"|तारीख|तारीख़|जनवरी|फ़रवरी|फरवरी|मार्च|अप्रैल|मई|जून|जुलाई|अगस्त|सितंबर|अक्टूबर|नवंबर|दिसंबर)",
    re.IGNORECASE,
)
# "Call me on 98765" and "the 2024 model".
CONTACT_AFTER = re.compile(
    r"\s*(?:pe|par|pr|on|पर|पे)\s+(?:call|phone|fone|whatsapp|msg|message|कॉल|फ़ोन|फोन|मैसेज)",
    re.IGNORECASE,
)
NAME_BEFORE = re.compile(
    r"(?:\b(?:model|year|since|number|no\.?|code|pin|mobile|call|phone|size)|मॉडल|नंबर|साल|फ़ोन|फोन)"
    r"\s*(?:no\.?|number)?\s*:?\s*$",
    re.IGNORECASE,
)
# A day such as "4 tak" or "by 29".
DAY_BEFORE = re.compile(
    r"(?:\b(?:by|till|until|before|on|january|december|jan|dec)|जनवरी|दिसंबर)\s*$", re.IGNORECASE
)
DAY_AFTER = re.compile(r"\s*(?:tak|ko|se pehle|तक|को|से पहले)(?![\w\u0900-\u0963])", re.IGNORECASE)
MONTH = (
    r"(?:\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
    r"|जनवरी|फ़रवरी|फरवरी|मार्च|अप्रैल|मई|जून|जुलाई|अगस्त|सितंबर|अक्टूबर|नवंबर|दिसंबर)"
)
DATE_AFTER = re.compile(
    rf"\s*(?:st|nd|rd|th)?\s*(?:of\s+)?(?:{MONTH}|\bta+r[ie]+kh|तारीख)", re.IGNORECASE
)
DATE_BEFORE = re.compile(rf"{MONTH}\s*$", re.IGNORECASE)
# What the shop adds for bringing it is not the price of the thing.
CHARGE = (
    r"(?:tempo|transport\w*|deliver\w*|freight|bhada|bhaada|auto|courier|cartage|loading|unloading|hamali|labou?r|ladder|seedhi|sidhi|visit"
    r"|टेम्पो|टेंपो|ट्रांसपोर्ट|डिलीवर\S*|डिलिवर\S*|भाड़ा|ऑटो|गाड़ी|विज़िट|विजिट"
    r"|लोडिंग|हमाली|लेबर|मज़दूरी|मजदूरी|सीढ़ी|सीढ़ी|लदाई)"
)
# "₹5,000 advance" is a part of the price, and not the price.
IN_ADVANCE = re.compile(
    rf"\s*(?:/-|{RUPEES})?\s*(?:ka |का |as |in )?(?:advance|token|bayana|deposit|एडवांस|टोकन|बयाना)",
    re.IGNORECASE,
)
# "40 की delivery हो जाएगी" brings 40 pieces.
BROUGHT = re.compile(
    r"\s*(?:ho|kar|kr|mil|by|on|is possible"
    r"|ke saa?th|included|shamil|samet|हो|कर|मिल|के साथ|शामिल|समेत)(?![\u0900-\u0963])",
    re.IGNORECASE,
)
# "I can deliver 40 by 2 January" once read as a cost of ₹40.
WILL_BRING = re.compile(r"\bdeliver(?: (?:all|the|these|your))?\s*$", re.IGNORECASE)
CHARGE_AFTER = re.compile(
    rf"\s*(?:/-|{RUPEES})?\s*(?:to |toh |तो )?"
    rf"(?:for |ka |ki |ke |का |की |के |extra |more )?(?:the )?{CHARGE}",
    re.IGNORECASE,
)
ALL_OF_THEM = re.compile(
    r"(?:\b(?:all|sab|sabhi|saare|poore|pure)|सभी|सब|सारे|पूरे)\s*$", re.IGNORECASE
)
CHARGE_BEFORE = re.compile(
    rf"{CHARGE}(?:\s+(?:charges?|cost|ka|ki|ke|is|will be|alag|extra|का|की|के|चार्ज|अलग|से|se))*"
    r"\s*:?\s*(?:₹|\brs\.?)?\s*$",
    re.IGNORECASE,
)
# A number under 100 is a price only if it is used like one.
USED_AS_PRICE = re.compile(
    r"\s*(?:lag\w*|padega|each|per|apiece|for (?:one|each)|ek ka|ka\b|ke\b|wala|le lo|de d\w+"
    r"|mein|me\b|final|last|fix\w*|plus|with|लग\S*|पड़ेगा|का|के|वाला|ले लो|दे द\S*|में"
    r"|फ़ाइनल|फाइनल|आख़िरी|आखिरी|प्लस)",
    re.IGNORECASE,
)
# "Not even one rupee less" names no price.
NOT_ONE_RUPEE = re.compile(
    rf"(?<![\d.,₹])₹?\s*1\s*{RUPEES}?\s*(?:bhi|भी)(?![\w\u0900-\u0963])"
    rf"|\b(?:even|not|single)\s+(?:a |₹)?1\s*{RUPEES}"
    rf"|(?<![\d.,₹])₹?\s*1\s*{RUPEES}(?=\s+(?:(?:kam|less|नीचे|कम)\s+)?(?:nahi\w*|नहीं|नही))",
    re.IGNORECASE,
)
# "40 का order" and "40 ka rate 380" name the number of pieces.
FOR_SO_MANY = re.compile(r"\s*(?:ka|ke|ki|का|के|की)(?![\w\u0900-\u0963])", re.IGNORECASE)
SHORT_ANSWER_WORDS = 3
PLUS_GST = re.compile(
    r"(?:plus|\+|and|aur|प्लस|और)\s*(?:the\s*)?(?:\d+\s*(?:%|percent)\s*)?(?:gst|tax|जीएसटी|टैक्स)"
    r"|(?:gst|tax|जीएसटी|टैक्स)\s*(?:is |will be |bhi |का |ka |तो |to )?(?:extra|alag|separate|upar"
    r"|अलग|ऊपर|एक्स्ट्रा)",
    re.IGNORECASE,
)


def charges(text: str) -> list[float]:
    """What they add for transport, in rupees. `text` has its numbers in digits."""
    return [
        float(found[0].replace(",", ""))
        for found in NUMBER.finditer(text)
        if _is_charge(text, found)
    ]


def advances(words: str) -> list[float]:
    """What they want in advance, in rupees."""
    text = with_digits(words)
    return [
        float(found[0].replace(",", ""))
        for found in NUMBER.finditer(text)
        if IN_ADVANCE.match(text, found.end())
    ]


def _is_charge(text: str, found: re.Match[str]) -> bool:
    marked = MARKED.search(text[: found.start()]) or AFTER_MARK.match(text, found.end())
    if not marked and ALL_OF_THEM.search(text[: found.start()]):
        return False  # "Sab 20 deliver kar dunga" is about 20 pieces.
    if not marked and WILL_BRING.search(text[: found.start()]):
        return False
    if NOT_A_PRICE.match(text, found.end()):
        return False  # "Delivery of 20 bags" and "delivery 2 January" add no cost.
    after = CHARGE_AFTER.match(text, found.end())
    if after and not marked and BROUGHT.match(text, after.end()):
        return False
    # "It is 760 with delivery" has the word later, and that price is a price.
    return bool(after or CHARGE_BEFORE.search(text[: found.start()]))


# "6 rupees 50 paise" is 6.50.
AND_PAISE = re.compile(
    r"(?<![\d.,])(\d+)\s*(rupees?|rupay[ae]|रुपये|रुपए)\s*(?:and |aur |और )?(\d{1,2})"
    r"\s*(?:pais[ae]|पैसे|पैसा)",
    re.IGNORECASE,
)


def with_rupees(words: str, quantity: int = 1) -> str:
    """The words with every price as "₹760", and every other amount without a sign."""
    text = NOT_ONE_RUPEE.sub(" कुछ भी", with_digits(words.replace("’", "'")))
    text = AND_PAISE.sub(lambda found: f"{found[1]}.{int(found[3]):02d} {found[2]}", text)
    numbers = list(NUMBER.finditer(text))
    marked = {
        found.start()
        for found in numbers
        if (MARKED.search(text[: found.start()]) or AFTER_MARK.match(text, found.end()))
        and not IN_ADVANCE.match(text, found.end())
    }
    charged = {found.start() for found in numbers if _is_charge(text, found)}
    # If one price has its sign, a bare number beside it is something else.
    prices = marked - charged or {
        found.start()
        for found in numbers
        if found.start() not in charged and _looks_like_price(text, found, quantity)
    }
    out, done = [], 0
    for found in numbers:
        before = text[done : found.start()]
        end = found.end()
        if found.start() in charged | prices:
            before = MARKED.sub("", before)
            if mark := AFTER_MARK.match(text, end):
                end = mark.end()
        out.append(before + ("₹" if found.start() in prices else "") + found[0])
        done = end
    return "".join(out) + text[done:]


NUMBER_OR_WORDS = re.compile(
    rf"{NUMBER.pattern}|[A-Za-z]+[ -][A-Za-z]+|[A-Za-z]+|[\u0900-\u0963]+", re.IGNORECASE
)
PEOPLE_AFTER = re.compile(
    r"\s*(?:log\b|people|customers?|orders?\b|लोग|ग्राहक|कस्टमर|ऑर्डर)", re.IGNORECASE
)
OF_THE_TAX = re.compile(r"(?:\b(?:gst|tax|warranty)|जीएसटी|टैक्स|वारंटी)\W*$", re.IGNORECASE)


def mark_small_prices(words: str, near: float | None, quantity: int = 1) -> str:
    """ "मेरा आखिरी भाव 89 ही है" and "बानवे लगेगा", after a price of 105, name a new one.

    `near` is about what one costs, in rupees. Dearer goods have no price below 100.
    """
    if not near or not 20 <= near < 200:
        return words
    out, at = "", 0
    while found := NUMBER_OR_WORDS.search(words, at):
        value, end = _small(found[0]), found.end()
        if value is None and re.search(r"[A-Za-z][ -]", found[0]):
            end = found.start() + re.match(r"[A-Za-z]+", found[0]).end()  # type: ignore[union-attr]
            value = _small(words[found.start() : end])
        fits = value is not None and near * 0.5 <= value <= near * 1.3 and value < 100
        if fits and not _is_something_else(words, found.start(), end, value, quantity):
            out += words[at : found.start()] + f"₹{value:g}"
        else:
            out += words[at:end]
        at = end
    return out + words[at:]


def _small(word: str) -> float | None:
    return (
        float(word.replace(",", ""))
        if word[0].isdigit()
        else small_number(*re.split(r"[ -]", word))
    )


def _is_something_else(text: str, start: int, end: int, value: float, quantity: int) -> bool:
    before = text[:start]
    return bool(
        value == quantity
        or PEOPLE_AFTER.match(text, end)
        or NOT_A_PRICE.match(text, end)
        or DATE_AFTER.match(text, end)
        or DATE_BEFORE.search(before)
        or IN_ADVANCE.match(text, end)
        or CONTACT_AFTER.match(text, end)
        or NAME_BEFORE.search(before)
        or OF_THE_TAX.search(before)
        or CHARGE_BEFORE.search(before)
        or CHARGE_AFTER.match(text, end)
        or (value <= 31 and (DAY_BEFORE.search(before) or DAY_AFTER.match(text, end)))
    )


def _looks_like_price(text: str, found: re.Match[str], quantity: int) -> bool:
    value = float(found[0].replace(",", ""))
    if value > 10_000_000 or not value or NOT_A_PRICE.match(text, found.end()):
        return False
    if IN_ADVANCE.match(text, found.end()):
        return False
    if CONTACT_AFTER.match(text, found.end()) or NAME_BEFORE.search(text[: found.start()]):
        return False
    if value <= 31 and (
        DAY_BEFORE.search(text[: found.start()]) or DAY_AFTER.match(text, found.end())
    ):
        return False
    if value == quantity > 1 and FOR_SO_MANY.match(text, found.end()):
        return False
    used = USED_AS_PRICE.match(text, found.end())
    if value < 100 or value == quantity:
        return bool(used) or (value != quantity and len(text.split()) <= SHORT_ANSWER_WORDS)
    return True


def numbers_said(words: str) -> set[float]:
    return {float(found[0].replace(",", "")) for found in NUMBER.finditer(with_digits(words))}


def _is_date(text: str, found: re.Match[str]) -> bool:
    return bool(DATE_AFTER.match(text, found.end()) or DATE_BEFORE.search(text[: found.start()]))


def how_many(words: str, read: int) -> int | None:
    """The model took the 5 of "20 bottles by 5 January" for the number of bottles."""
    text = with_rupees(words)
    found = [one for one in NUMBER.finditer(text) if not text[: one.start()].endswith("₹")]
    if not any(one[0] == str(read) and _is_date(text, one) for one in found):
        return read
    others = {one[0] for one in found if not _is_date(text, one)}
    if str(read) in others:
        return read
    whole = [int(number) for number in others if number.isdigit() and int(number)]
    return whole[0] if len(whole) == 1 else None
