"""How a thing is sold: by the kilo, the metre or the bag, and not only by the piece.

The unit stands at the start of the item, such as "kg of basmati rice" or "bags of 50 kg cement".
So it reaches the shop, the read-back, the report and the order with the item itself.
"""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Unit:
    one: str
    many: str
    hindi: str
    # Every way to say it, as a regular expression.
    said: str
    # A weight or a length can also be the size of one thing. A bag cannot.
    measure: str = ""
    size: float = 1


UNITS = (
    Unit(
        "square foot", "square feet", "वर्ग फुट",
        r"(?:sq\.?|square)\s*-?\s*(?:feet|foot|fe?e?t\.?|fit)|sqft|वर्ग\s*(?:फुट|फ़ुट|फीट|फ़ीट)"
        r"|(?:स्क्वायर|स्क्वेयर)\s*(?:फुट|फ़ुट|फीट|फ़ीट)",
        "area",
    ),
    Unit(
        "kg", "kg", "किलो",
        r"kgs?|kilos?|kilograms?|किलोग्राम|किलो|কেজি|কিলো|કિલો|ಕೆಜಿ|ಕಿಲೋ|കിലോ|കിലൊ|କିଲୋ|ਕਿਲੋ|கிலோ|కిలో\w*|కేజీ",
        "weight",
    ),
    Unit("gram", "grams", "ग्राम", r"grams?|gms?|ग्राम|গ্রাম|ગ્રામ|கிராம்|గ్రాము\w*", "weight", 0.001),
    Unit("quintal", "quintals", "क्विंटल", r"quintals?|kwintal|क्विंटल|कुंतल", "weight", 100),
    Unit("ton", "tons", "टन", r"tonnes?|tons?|टन", "weight", 1000),
    Unit(
        "litre", "litres", "लीटर",
        r"lit(?:re|er)s?|ltrs?|लीटर|लिटर|লিটার|લિટર|લીટર|ಲೀಟರ್|ലിറ്റർ|ଲିଟର|ਲੀਟਰ|ਲਿਟਰ|லிட்டர்|లీటర్\w*",
        "volume",
    ),
    Unit(
        "metre", "metres", "मीटर",
        r"met(?:re|er)s?|mtrs?|मीटर|মিটার|મીટર|ಮೀಟರ್|മീറ്റർ|ମିଟର|ਮੀਟਰ|மீட்டர்|మీటర్\w*",
        "length",
    ),
    Unit("foot", "feet", "फुट", r"feet|foot|ft|फुट|फ़ुट|फीट|फ़ीट", "length", 0.3048),
    Unit("bag", "bags", "बोरी", r"bags?|bor[iy]\w*|katt[ae]|बोर(?:ी|ियाँ|ियां|े|ा)|कट्टे|कट्टा"),
    Unit("box", "boxes", "डिब्बे", r"box(?:es)?|dabb[ae]|peti\w*|डिब्ब[ेा]|पेटी|बॉक्स"),
    Unit("carton", "cartons", "कार्टन", r"cartons?|कार्टन"),
    Unit("packet", "packets", "पैकेट", r"packets?|pkts?|packs?|पैकेट|पैक"),
    Unit("set", "sets", "सेट", r"sets?|सेट"),
    Unit("pair", "pairs", "जोड़ी", r"pairs?|jod[ie]|जोड़ी|जोड़े"),
    Unit("bundle", "bundles", "बंडल", r"bundles?|बंडल"),
    Unit("roll", "rolls", "रोल", r"rolls?|रोल"),
    Unit("ream", "reams", "रीम", r"reams?|रीम"),
    Unit("tray", "trays", "ट्रे", r"trays?|ट्रे"),
    # "Can you" and "tin", which is also three, need an "of".
    Unit("can", "cans", "कैन", r"cans(?!\w)|can(?=\s+(?:of|ke|ka)\b)|कैन"),
    Unit("tin", "tins", "टिन", r"tins(?!\w)|tin(?=\s+of\b)|टिन"),
)  # fmt: skip
ANY = {name: unit for unit in UNITS for name in (unit.one, unit.many)}
AT_START = re.compile(rf"({'|'.join(sorted(ANY, key=len, reverse=True))}) of (?=\S)", re.IGNORECASE)


def unit_of(item: str) -> Unit | None:
    found = AT_START.match(item)
    return ANY[found[1].lower()] if found else None


def thing_of(item: str) -> str:
    """ "basmati rice" for "kg of basmati rice"."""
    return AT_START.sub("", item, count=1)


def per_one(item: str, repair: bool = False) -> tuple[str, str]:
    """After a price in English, and before it in Hindi."""
    if repair:
        return "", "पूरे काम के "
    unit = unit_of(item)
    return (f" for each {unit.one}", f"एक {unit.hindi} के ") if unit else (" each", "एक के ")


def all_of(count: int | str, item: str) -> tuple[str, str]:
    """ "10 kg" or only "10", for a sentence that does not name the thing."""
    unit = unit_of(item)
    if not unit:
        return str(count), str(count)
    return f"{count} {unit.one if str(count) == '1' else unit.many}", f"{count} {unit.hindi}"
