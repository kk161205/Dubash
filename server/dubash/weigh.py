"""What the user says about the offers on the table: a wish for less, or a question about them.

The answers are built from the saved offers. A model once named a shop that was not the cheapest.
"""

import re
import sqlite3
from datetime import date
from typing import Any, Literal, NamedTuple

from .clock import spoken_date
from .desk.offers import confirmed_offers
from .desk.prices import numbers_said
from .desk.terms import DRAWBACKS, PROBLEMS, Terms
from .desk.units import per_one
from .money import with_commas
from .numbers import with_digits
from .reporter.report import in_hindi, months_in_words, why_not_cheaper

Kind = Literal["list", "cheapest", "why", "why_not", "compare"]
Said = tuple[str, str]

LESS = re.compile(
    r"\b(?:less|lower|cheaper|reduce|discount|bargain|negotiat\w*|haggle|come down"
    r"|bring (?:it )?down"
    r"|better (?:price|rate|deal|offer)|too (?:expensive|much|high|costly)|kam|sast[aei]"
    r"|mehe?ng[aei]"
    r"|mahang[aei]|chhoot|mol ?bhaa?v)\b"
    r"|(?<![\u0900-\u0963])कम(?![\u0900-\u0963])|सस्त[ाेी]|मह[ँं]ग|छूट|घटा|घटवा|मोल-?\s?भाव|रियायत|डिस्काउंट"
    r"|(?<![\u0900-\u0963])कमी(?![\u0900-\u0963])|स्वस्त|महाग|सवलत"
    r"|(?<![\u0980-\u09ff])কম(?!প)|সস্তা|দামি|দামী|বেশি দাম|দাম (?:\S+ )?বেশি|ছাড় (?:দ|হ|পা)|ডিসকাউন্ট|দরদাম"
    r"|ઓછ|ઘટાડ|સસ્ત|મોંઘ|ડિસ્કાઉન્ટ"
    r"|ಕಡಿಮೆ|ಕಮ್ಮಿ|ಅಗ್ಗ|ದುಬಾರಿ|ರಿಯಾಯಿತಿ|ಡಿಸ್ಕೌಂಟ್"
    r"|കുറയ്ക്ക|കുറക്ക|കുറഞ്ഞ|കുറയു|കുറവ|വില ?കൂടുതൽ|ഡിസ്കൗണ്ട്|കിഴിവ്"
    r"|(?<![\u0b00-\u0b7f])କମ|ଶସ୍ତା|ମହଙ୍ଗା|ଦାମୀ|ରିହାତି"
    r"|ਘੱਟ|ਘਟਾ|ਸਸਤ|ਮਹਿੰਗ|ਡਿਸਕਾਊਂਟ"
    r"|குறை(?:க்க|ச்ச|யு|ங்க|வா|த்த)|கம்மி|மலிவ|விலை (?:\S+ )?(?:அதிகம்|ஜாஸ்தி)|அதிக விலை|தள்ளுபடி|டிஸ்கவுண்ட்"
    r"|తగ్గ|తక్కువ|చౌక|ఖరీదు|ధర (?:\S+ )?ఎక్కువ|డిస్కౌంట్",
    re.IGNORECASE,
)
# "At least", "in less time" and "a cheaper brand" wish for something else.
NOT_THE_PRICE = re.compile(
    r"\bkam se kam\b|कम से कम|\bless (?:time|than \w+ days?)\b|\bfewer\b"
    r"|\b(?:cheaper|lower|other|another) (?:brand|model|quality|variety|kind|type)\b"
    r"|\b(?:how|why|kyo?n|kyun?|kaise)\b|क्यों|कैसे"
    r"|कमीत कमी|कशामुळे|কেন|কীভাবে|કેમ|શા માટે|ઓછામાં ઓછ|ಯಾಕೆ|ಏಕೆ|എന്തുകൊണ്ട്|കുറഞ്ഞത്|କାହିଁକି|ଅତିକମ|କମ୍ ସେ କମ"
    r"|ਕਿਉਂ|ਘੱਟੋ|ஏன்|எப்படி|குறைந்த|ఎందుకు|ఎలా|తక్కువ సమయ|কম সময়",
    re.IGNORECASE,
)
# "Can you get it for 40?" names a price without a rupee sign.
FOR_SO_MUCH = re.compile(
    r"(?:\b(?:for|at|to|under|within)\s+(?:₹|rs\.?\s*)?(\d[\d,]*)\b(?!\s*(?:days?|pieces?|pcs|hours?|months?|"
    r"%|people)))|(?<![\d,])(\d[\d,]*)\s*(?:rupees|rupaye|rs|रुपये|रुपए)?\s*(?:mein|me|main|में|tak|तक|पर|par)\b",
    re.IGNORECASE,
)
WISHES = re.compile(
    r"\b(?:get|do|make|give|ask|try|bring|can|could|possible|karwa\w*|kar[ao]"
    r"|kara\w*|mil\w*|ho sakta)\b"
    r"|कर[वाोे]|मिल|हो सकत|पूछ|कोशिश",
    re.IGNORECASE,
)

WHICH = re.compile(
    r"\b(?:which|who|whose|kaun\w*|kis\w*|konsa)\b|कौन|किस|\?|\btell me\b|बता"
    r"|কোন|কে সব|કયુ|કઈ|કોણ|ಯಾವ|ಯಾರ|ഏത|ആര|कोण|କେଉଁ|କିଏ|ਕਿਹੜ|ਕੌਣ|எது|எந்த|யார்|ఏది|ఎవర",
    re.IGNORECASE,
)
CHEAPEST = re.compile(
    r"\b(?:cheapest|lowest|least|sab ?se (?:sast[aei]|kam))\b|सबसे (?:सस्त|कम)"
    r"|সবচেয়ে (?:সস্ত|কম)|সবথেকে (?:সস্ত|কম)|સૌથી (?:સસ્ત|ઓછ)|(?:ಅತಿ|ಅತ್ಯಂತ|ಎಲ್ಲಕ್ಕಿಂತ) (?:ಕಡಿಮೆ|ಅಗ್ಗ)"
    r"|ഏറ്റവും (?:കുറ|വില ?കുറ)|सर्वात (?:स्वस्त|कमी)|ସବୁଠା?ରୁ (?:ଶସ୍ତା|କମ)|ਸਭ ਤੋਂ (?:ਸਸਤ|ਘੱਟ)"
    r"|(?:மிகவும்|மிக|ரொம்ப|எல்லாவற்றிலும்) ?(?:குறை|மலிவ|கம்மி)"
    r"|(?:అన్నిటికంటే|అన్నింటికంటే|అతి|అత్యంత) (?:తక్కువ|చౌక)",
    re.IGNORECASE,
)
FIND_IT = re.compile(
    r"\b(?:find|get|buy|need|want|chahiye|dila\w*)\b|चाहिए|दिला|ढूँढ"
    r"|চাই|লাগবে|જોઈએ|ಬೇಕು|വേണം|हवा आहे|हवी|हवे|पाहिजे|ଦରକାର|ਚਾਹੀਦ|வேண்டும்|కావాలి",
    re.IGNORECASE,
)
# "का" is Hindi for "of", so the Marathi "why" counts only with a word beside it.
WHY = re.compile(
    r"\b(?:why|kyo?n|kyun?)\b|क्यों|क्यूँ|क्यूं"
    r"|কেন|કેમ|શા માટે|ಯಾಕೆ|ಏಕೆ|എന്തുകൊണ്ട|എന്തിന്|എന്താ കാരണം"
    r"|(?<![\u0900-\u0963])(?:का निवड|(?:हेच|हाच|हीच|हे|हा|ही) का)"
    r"|कशामुळे|କାହିଁକି|ਕਿਉਂ|ஏன்|ఎందుకు",
    re.IGNORECASE,
)
NOT = re.compile(
    r"\b(?:not|didn.?t|nahi\w*|na)\b|नहीं|(?<!\S)না(?![^\s?.।])|নয়|નહીં|નથી|ಅಲ್ಲ|ಇಲ್ಲ|ഇല്ല|അല്ല|नाही|ନୁହେଁ|ନାହିଁ"
    r"|ਨਹੀਂ|இல்லை|కాదు|లేదు",
    re.IGNORECASE,
)
CHOSEN = re.compile(
    r"\b(?:this|that|it|him|her|them|these|one|cho\w+|pick\w*|recommend\w*|best|select\w*|yeh?|ye|is\w*"
    r"|chun\w*|wahi|yahi)\b|यही|यह|इस|इन|चुन|वही|बेहतर"
    r"|এই|এটা|এটি|একে|এদের|ওটা|বেছে|આ જ|આને|(?<!\S)આ(?!\S)|એ જ|પસંદ|ಇದ|ಇವ|ಅದೇ|ಆಯ್ಕೆ|ഇത|ഇവ|തിരഞ്ഞെടു"
    r"|हेच|हाच|हीच|हे|हा|ही|निवड|ଏହି|ଏହା|ଏଇ|ବାଛି|ਇਹ|ਇਸ|ਚੁਣ|இது|இதை|இந்த|இவ|தேர்|ఇది|ఇదే|ఈ |దీన్ని|వీర|ఎంచు",
    re.IGNORECASE,
)
COMPARED = re.compile(
    r"\bhow (?:did|do|have) you (?:compare|choose|decide|pick)\w*"
    r"|\bcompare (?:them|the (?:offers|shops|suppliers|prices)|all)\b"
    r"|\bkaise (?:chuna|compare|tay)\w*|\bcompare k[ai]\w*"
    r"|\b(?:other|all the|sab(?:hi)? ke|baa?ki) (?:offers?|prices?|daam)\b"
    r"|कैसे चुन|तुलना|कंपेयर|बाक़?ी (?:के )?(?:सब )?(?:दाम|ऑफ़र|ऑफर)|सबके दाम",
    re.IGNORECASE,
)
# "What are the offers?" The model once listed a shop that was out, with a wrong day.
_OFFERS = r"(?:offers?|prices?|quotes?|quotations?|rates?|daam|bhaa?v|ऑफ़र|ऑफर|दाम|भाव|रेट)"
LISTED = re.compile(
    rf"\bwhat (?:are|were|r) (?:all )?(?:the |my |your |our )?(?:\w+ )?{_OFFERS}\b"
    rf"|\bwhat {_OFFERS} (?:do|did|are|have|were)\b"
    rf"|\b(?:show|list|tell|give|read)(?: me| out)*(?: all)?(?: of)?(?: the| my)?"
    r" (?:offers|prices|quotes)\b"
    rf"|\bwhich offers\b|\bkya[- ]kya {_OFFERS}|\b(?:saare|sabhi|sab) {_OFFERS}|\boffers? kya\b"
    rf"|(?:क्या[- ]क्या|कौन[- ]कौन (?:से|सा)|सारे|सभी|सब) {_OFFERS}"
    rf"|{_OFFERS} (?:क्या[- ]क्या|क्या) (?:हैं|है|मिले|आए)",
    re.IGNORECASE,
)
# The practice suppliers' names in Hindi letters, as Saaras writes them.
IN_HINDI = {
    "sharma": "शर्मा",
    "city": "सिटी",
    "gupta": "गुप्ता",
    "verma": "वर्मा",
    "raju": "राजू",
    "homefix": "होमफिक्स|होम फिक्स",
    "khan": "ख़ान|खान",
}


class Question(NamedTuple):
    kind: Kind
    name: str | None = None


# A number that counts or measures something is no price.
COUNTS = re.compile(
    r"\d\s*(?:%|(?!rupees|rupaye|rs\b|se\b|mein\b|me\b|tak\b|for\b|each\b|final\b|hi\b|per\b|at\b|please\b"
    r"|bas\b|only\b|max\b|and\b|is\b|dunga\b|doonga\b|dungi\b|denge\b)[a-z]{3,})",
    re.IGNORECASE,
)


def _only_price(words: str, offer_paise: int) -> int | None:
    """ "At most 600" and "no, 600", while the offer is 680: one number, and close to the offer."""
    numbers = numbers_said(words)
    if len(numbers) != 1 or COUNTS.search(with_digits(words)):
        return None
    paise = round(numbers.pop() * 100)
    return paise if offer_paise / 2 <= paise < offer_paise else None


def price_wished(words: str, offer_paise: int = 0) -> int | None:
    """In paise: 40 rupees in "can you get it for 40?"."""
    if only := _only_price(words, offer_paise):
        return only
    found = FOR_SO_MUCH.search(with_digits(words))
    number = found and (found[1] or found[2]).replace(",", "")
    return int(number) * 100 if number else None


def wants_less(words: str, offer_paise: int | None) -> bool:
    """A wish for a lower price, while the offer of `offer_paise` for one waits for a yes or no."""
    if NOT_THE_PRICE.search(words):
        return False
    if LESS.search(words):
        return True
    if offer_paise and _only_price(words, offer_paise):
        return True
    wished = price_wished(words)
    return bool(wished and offer_paise and wished < offer_paise and WISHES.search(words))


def named(words: str, names: list[str]) -> str | None:
    for name in names:
        first = name.split()[0]
        also = IN_HINDI.get(first.lower(), re.escape(first))
        if re.search(rf"\b{re.escape(first)}\b|{also}", words, re.IGNORECASE):
            return name
    return None


# What may stand beside a shop's name in "ok, go with City Traders". Any other word, such as
# "remove", "cheaper" or "when", means that they did not simply take that shop.
PICKING = re.compile(
    r"(?:yes|ok|okay|haa?n|ji|theek|thik|hai|then|so|go|going|ahead|with|let'?s"
    r"|take|i|i'?ll|i'?d|like|want|prefer|choose|pick|confirm|order|from|instead|please|the|one|offer|shop"
    r"|mujhe|hume?in|wal[aei]|chahiye|se|hi|le|lo|lelo|lijiye"
    r"|ke|saa?th|pakka|karo|kardo|dedo|dijiye"
    r"|हाँ|हां|जी|ठीक|है|मुझे|हमें|वाला|वाले|वाली|चाहिए|से|ही|ले|लो|लीजिए|के|साथ|पक्का|कर|दे|करो|दो|दीजिए|ऑफ़र|ऑफर)",
    re.IGNORECASE,
)
WITH_WARRANTY = re.compile(
    r"\b(?:one|offer|shop) (?:with|that has|that gives) (?:the |a )?(?:\S+ )?(?:warranty"
    r"|guarantee)\b"
    r"|\b(?:warranty|guarantee) (?:wal[aei]|one)\b|(?:वारंटी|गारंटी) (?:के साथ )?वाल[ाेी]",
    re.IGNORECASE,
)
SHOP_WORD = r"(?:\s+(?:stores?|traders?|स्टोर\S*|ट्रेडर\S*))?"


def _only_takes(rest: str) -> bool:
    # "Will" and "do" alone begin a question.
    rest = re.sub(r"\bi (?:will|would)\b", "i'll", rest, flags=re.IGNORECASE)
    rest = re.sub(r"\b(kar|de) do\b", r"\1do", rest, flags=re.IGNORECASE)
    return "?" not in rest and all(
        PICKING.fullmatch(word) for word in re.findall(r"[^\s,.।!]+", rest)
    )


def _name_pattern(name: str) -> str:
    first = name.split()[0]
    also = IN_HINDI.get(first.lower(), re.escape(first))
    return (
        rf"(?<![\w\u0900-\u0963])(?:{re.escape(name)}|(?:{re.escape(first)}|{also}){SHOP_WORD})"
        r"(?![\w\u0900-\u0963])"
    )


def picked(words: str, offers: list[dict[str, Any]], chosen_id: str | None) -> dict | None:
    """The other offer that the user takes instead of the one they were told first.

    It is easy to miss on purpose. A miss costs one more sentence, and a wrong one the trust."""
    others = [one for one in offers if one["id"] != chosen_id]
    if WITH_WARRANTY.search(words):
        able = [one for one in others if one["terms"].warranty_months]
        takes = _only_takes(WITH_WARRANTY.sub("", words))
        return able[0] if takes and len(able) == 1 else None
    for one in others:
        rest, found = re.subn(_name_pattern(one["name"]), "", words, flags=re.IGNORECASE)
        if found == 1 and _only_takes(rest):
            return one
    return None


_WANTS_NOT = (
    r"(?:do not|don'?t|dont|won'?t|will not|would not|wouldn'?t|never)"
    r" (?:(?:want|like|trust|need|wish)(?: to)? ?)?"
    r"(?:(?:take|use|include|consider|show|choose|pick|(?:order|buy) (?:anything )?from"
    r"|(?:go|deal|work) with|anything from) )?"
)
# "@" stands for the shop's name.
DROPS = re.compile(
    rf"\b{_WANTS_NOT}@"
    r"|\b(?:remove|drop|exclude|skip|ignore|forget(?: about)?|delete|reject|leave out|cross off) @"
    r"|\b(?:leave|keep|take|set|put|cross) @ (?:out|off|aside|away)\b"
    r"|\b(?:any(?:one|body| shop| other shop)?|some(?:one|body)|every(?:one|body))(?: else)?"
    r" (?:but|except|other than) @"
    r"|^\W*(?:no\W+)?(?:not|anything but) (?:from |with )?@\W*$"
    r"|@ (?:(?:ko|se|ka|wala|को|से|का|वाला) )?(?:(?:nahi|nahin|mat|नहीं|नही|मत)(?![\w\u0900-\u0963])"
    r"|(?:hata|nikal|chhod|chod|rehne|हटा|निकाल|छोड़|छोड|रहने)\S*)",
    re.IGNORECASE,
)
KEEPS = re.compile(
    r"(?:\bnot|n't|\bdont|\bnever) (?:\w+ ){0,2}"
    r"(?:remove|drop|exclude|skip|ignore|forget|delete|reject|leave)\b"
    r"|\b(?:why|what if|kyon|kyu|kyun)\b|क्यों|(?:hata|nikal|हटा|निकाल|छोड़)\S* (?:mat|मत)",
    re.IGNORECASE,
)
ONLY_A_PART = re.compile(r"@(?:'s|’s)? (?:warranty|price|delivery|date|day|gst|bill|brand)", re.I)


def dropped(words: str, offers: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The shop in "I don't want Sharma Store", if they named only that one."""
    found = []
    for one in offers:
        rest, count = re.subn(_name_pattern(one["name"]), "@", words, flags=re.IGNORECASE)
        if count:
            found.append((one, rest.replace("’", "'")))
    if len(found) != 1 or KEEPS.search(found[0][1]) or ONLY_A_PART.search(found[0][1]):
        return None
    return found[0][0] if DROPS.search(found[0][1]) else None


def without_name(words: str, name: str) -> str:
    """ "Yes, with City Traders" is a yes, if City Traders is the offer that waits."""
    first = IN_HINDI.get(name.split()[0].lower(), re.escape(name.split()[0]))
    return re.sub(
        rf"\s*(?:\bwith\s+)?(?:\b{re.escape(name)}\b|(?:{first})(?:\s+(?:स्टोर\S*|ट्रेडर\S*))?)"
        r"(?:\s+(?:ke saath|के साथ))?",
        "",
        words,
        flags=re.IGNORECASE,
    )


# The list has just said that these are missing.
NEEDED = {
    "no_bill": ("you need the bill", "आपको बिल चाहिए"),
    "no_warranty": ("you need a warranty", "आपको वारंटी चाहिए"),
    "no_delivery": ("you need delivery", "आपको डिलीवरी चाहिए"),
}


def in_full(shop: dict[str, Any], item: str, repair: bool) -> Said:
    return _in_full(shop, per_one(item, repair))


def question_about(words: str, names: list[str]) -> Question | None:
    name = named(words, names)
    if WHY.search(words) and (name or CHOSEN.search(words) or NOT.search(words)):
        if len(words.split()) > 14:
            return None
        return Question("why_not" if NOT.search(words) and name else "why", name)
    if CHEAPEST.search(words) and WHICH.search(words) and not FIND_IT.search(words):
        return Question("cheapest")
    if COMPARED.search(words):
        return Question("compare")
    if LISTED.search(words) and len(words.split()) <= 12 and not FIND_IT.search(words):
        return Question("list")
    return None


def _comes_with(terms: Terms) -> Said:
    english, hindi = [], []

    def add(one: str, other: str) -> None:
        english.append(one)
        hindi.append(other)

    if terms.bill is not None:
        add(
            "a GST bill" if terms.bill else "no GST bill",
            f"जीएसटी बिल{'' if terms.bill else ' नहीं'}",
        )
    if terms.delivery == "included":
        add("delivery", "डिलीवरी")
    elif terms.delivery == "none":
        add(*DRAWBACKS["no_delivery"])
    if terms.warranty_months is not None:
        months = terms.warranty_months
        add(
            months_in_words(months)[0] if months else "no warranty",
            months_in_words(months)[1] if months else "वारंटी नहीं",
        )
    if terms.brand:
        add(f"the brand {terms.brand}", f"ब्रांड {terms.brand}")
    if not english:
        return "", ""
    listed = ", ".join(english[:-1]) + (" and " if english[1:] else "") + english[-1]
    return f", with {listed}", f", {', '.join(hindi)}"


def _in_full(shop: dict[str, Any], each: Said) -> Said:
    price, terms = with_commas(shop["all_in_paise"]), _comes_with(shop["terms"])
    day = spoken_date(date.fromisoformat(shop["delivery_date"]))
    named_less = shop["price_paise"] < shop["all_in_paise"]
    first = with_commas(shop["price_paise"])
    return (
        f"₹{price}{each[0]}{f' in the end (₹{first} before the extras)' if named_less else ''}"
        f"{terms[0]}, by {day}",
        f"{'आख़िर में ' if named_less else ''}{each[1]}₹{price}"
        f"{f' (ऊपर के ख़र्च से पहले ₹{first})' if named_less else ''}{terms[1]}, {in_hindi(day)} तक",
    )


def _against(
    shop: dict[str, Any],
    chosen: dict[str, Any] | None,
    most: int,
    each: Said,
    start: Said | None = None,
) -> Said:
    """Why this shop is not the first choice."""
    name, price = shop["name"], with_commas(shop["all_in_paise"])
    start = start or (f"{name} comes to ₹{price}{each[0]}", f"{name} {each[1]}₹{price} में देते हैं")
    if shop["problems"]:
        problems = [PROBLEMS[one] for one in shop["problems"]]
        return (
            f"{start[0]}, but {' and '.join(one[0] for one in problems)}, and you need that.",
            f"{start[1]}, पर {' और '.join(one[1] for one in problems)}, जो आपको ज़रूरी है।",
        )
    if shop["all_in_paise"] > most:
        return f"{start[0]}, which is above your limit.", f"{start[1]}, जो आपकी सीमा से ज़्यादा है।"
    if chosen is None:
        return f"{start[0]}.", f"{start[1]}।"
    more = shop["all_in_paise"] - chosen["all_in_paise"]
    if more < 0:
        less = with_commas(-more)
        start = (f"{start[0]}, ₹{less} less", f"{start[1]}, यानी ₹{less} कम")
    if more > 0:
        months = shop["terms"].warranty_months or 0
        longer = months > (chosen["terms"].warranty_months or 0)
        gain = months_in_words(months) if longer else None
        return (
            f"{start[0]}, ₹{with_commas(more)} more{f', but gives {gain[0]}' if gain else ''}.",
            f"{start[1]}, यानी ₹{with_commas(more)} ज़्यादा"
            f"{f', पर {gain[1]} के साथ' if gain else ''}।",
        )
    worse = [
        DRAWBACKS[one]
        for one in shop["terms"].drawbacks()
        if one not in chosen["terms"].drawbacks()
    ]
    if worse:
        return (
            f"{start[0]}, but with {' and '.join(one[0] for one in worse)}.",
            f"{start[1]}, पर {', '.join(one[1] for one in worse)}।",
        )
    if (shop["terms"].warranty_months or 0) < (chosen["terms"].warranty_months or 0):
        return f"{start[0]}, but with less warranty.", f"{start[1]}, पर वारंटी कम है।"
    if not shop["terms"].cost_is_known and chosen["terms"].cost_is_known:
        return (
            f"{start[0]}, but did not say all the extra costs.",
            f"{start[1]}, पर ऊपर का सारा ख़र्च नहीं बताया।",
        )
    if more < 0:
        return f"{start[0]}.", f"{start[1]}।"
    return f"{start[0]}, about as good.", f"{start[1]}, लगभग उतना ही अच्छा है।"


def offers_to_weigh(db: sqlite3.Connection, task_id: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Every confirmed offer in time with its shop's name, and the shops that gave none."""
    names = {
        row["id"]: row["name"]
        for row in db.execute(
            "SELECT contacts.id, contacts.name FROM task_contacts JOIN contacts"
            " ON contacts.id = task_contacts.contact_id WHERE task_id = ? AND contacts.id NOT IN"
            " (SELECT contact_id FROM left_out WHERE task_id = ?) ORDER BY position",
            (task_id, task_id),
        )
    }
    offers = [{**one, "name": names[one["contact_id"]]} for one in confirmed_offers(db, task_id)]
    offers.sort(key=lambda one: one["all_in_paise"])
    gave = {one["name"] for one in offers}
    return offers, [name for name in names.values() if name not in gave]


def answer(
    question: Question,
    offers: list[dict[str, Any]],
    silent: list[str],
    chosen_id: str | None,
    most_paise: int,
    repair: bool,
    item: str = "",
) -> Said:
    """In English and in Hindi. Every price in it is a saved, confirmed offer."""
    each = per_one(item, repair)
    chosen = next((one for one in offers if one["id"] == chosen_id), None)
    if not offers:
        return (
            "No supplier has given a price that I could confirm yet.",
            "अभी तक किसी सप्लायर ने पक्का दाम नहीं दिया है।",
        )

    def none_from(names: list[str]) -> Said:
        if not names:
            return "", ""
        return (
            f"{' and '.join(names)} gave no price that I could confirm.",
            f"{' और '.join(names)} से पक्का दाम नहीं मिला।",
        )

    others = [one for one in offers if one is not chosen]
    parts: list[Said] = []
    if question.kind == "cheapest":
        lowest = offers[0]
        full = _in_full(lowest, each)
        start = "The lowest price in the end is from", "कुल ख़र्च में सबसे सस्ते"
        if not chosen or chosen is lowest:
            parts.append(
                (
                    f"{start[0]} {lowest['name']}: {full[0]}.",
                    f"{start[1]} {lowest['name']} हैं: {full[1]}।",
                )
            )
        else:
            price = with_commas(lowest["all_in_paise"])
            short = (
                f"{start[0]} {lowest['name']}, at ₹{price}{each[0]}",
                f"{start[1]} {lowest['name']} हैं, {each[1]}₹{price}",
            )
            parts.append(_against(lowest, chosen, most_paise, each, short))
            full = _in_full(chosen, each)
            parts.append(
                (
                    f"So I put {chosen['name']} first: {full[0]}.",
                    f"इसलिए मैंने {chosen['name']} को पहले रखा: {full[1]}।",
                )
            )
        named_least = min(offers, key=lambda one: one["price_paise"])
        if named_least["price_paise"] < lowest["price_paise"]:
            first, end = (with_commas(named_least[one]) for one in ("price_paise", "all_in_paise"))
            parts.append(
                (
                    f"{named_least['name']} named ₹{first}, but with the extras it is ₹{end}.",
                    f"{named_least['name']} ने ₹{first} कहा था, पर ऊपर का ख़र्च मिलाकर ₹{end} होता है।",
                )
            )
    elif question.kind == "list":
        for shop in [*([chosen] if chosen else []), *others]:
            full = _in_full(shop, each)
            wrong = [NEEDED.get(one) or PROBLEMS[one] for one in shop["problems"]]
            if shop["all_in_paise"] > most_paise:
                wrong.append(("is above your limit", "आपकी सीमा से ज़्यादा है"))
            parts.append(
                (
                    f"{shop['name']}: {full[0]}"
                    f"{', but ' + ' and '.join(one[0] for one in wrong) if wrong else ''}.",
                    f"{shop['name']}: {full[1]}"
                    f"{', पर ' + ' और '.join(one[1] for one in wrong) if wrong else ''}।",
                )
            )
        parts.append(none_from(silent))
    elif question.name in silent:
        parts.append(none_from([question.name]))
    elif question.kind == "why_not" and chosen and question.name != chosen["name"]:
        shop = next(one for one in offers if one["name"] == question.name)
        parts.append(_against(shop, chosen, most_paise, each))
        full = _in_full(chosen, each)
        parts.append((f"{chosen['name']} gives {full[0]}.", f"{chosen['name']}: {full[1]}।"))
    else:
        if question.kind == "compare":
            parts.append(
                (
                    "I compare what it costs in the end, with GST and delivery, and then the bill,"
                    " the warranty and the day.",
                    "मैं जीएसटी और डिलीवरी मिलाकर कुल ख़र्च देखती हूँ, फिर बिल, वारंटी और दिन।",
                )
            )
        if chosen:
            rest = [one for one in others if not one["problems"]]
            least = all(chosen["all_in_paise"] <= one["all_in_paise"] for one in others)
            fits = all(chosen["all_in_paise"] <= one["all_in_paise"] for one in rest)
            full = _in_full(chosen, each)
            exactly = why_not_cheaper(
                chosen["terms"], chosen["name"], offers[0]["terms"], offers[0]["name"]
            )
            why = (
                ("because it costs the least in the end", "क्योंकि कुल ख़र्च सबसे कम है")
                if least
                else (
                    "because it is the cheapest that has what you need",
                    "क्योंकि आपकी ज़रूरत वालों में यही सबसे सस्ता है",
                )
                if fits
                else (
                    f"because it costs only a little more, and {exactly[0]}",
                    f"क्योंकि यह थोड़ा ही महँगा है, और {exactly[1]}",
                )
            )
            parts.append(
                (
                    f"I put {chosen['name']} first, {why[0]}: {full[0]}.",
                    f"मैंने {chosen['name']} को पहले रखा, {why[1]}: {full[1]}।",
                )
            )
        parts += [_against(one, chosen, most_paise, each) for one in others]
        parts.append(none_from(silent))
    return " ".join(one[0] for one in parts if one[0]), " ".join(one[1] for one in parts if one[1])
