"""Things that Dubash does not buy, whatever the price: weapons, drugs, tobacco, alcohol, medicines.

The model has already put the item into English, so the check holds in every language.
"""

import re

THINGS = {
    "weapons": r"pistols?|revolvers?|rifles?|(?:shot|hand|machine )?guns?|firearms?|ammunition|ammo"
    r"|live (?:bullets?|rounds?|cartridges?)|weapons?|grenades?|explosives?|dynamite"
    r"|gelatin sticks?|detonators?|rdx|bombs?|bandook|banduk|tamanch[ae]|goli barood"
    r"|बंदूक\S*|बन्दूक\S*|पिस्तौल\S*|पिस्टल|रिवॉल्वर|राइफल\S*|तमंच[ाे]|बारूद|हथियार\S*|विस्फोटक",
    "alcohol": r"alcohol|liquors?|whisk(?:e)?ys?|vodka|rum|beers?|wines?|brandy|gin|tequila"
    r"|champagne|scotch|toddy|sharab|sharaab|daa?ru|शराब|दारू|बियर|बीयर|व्हिस्की|वोदका|वाइन",
    "tobacco": r"cigarettes?|cigars?|tobacco|gutk?h?a|b[ie]e?di(?:e?s)?|hookahs?|vapes?|khaini"
    r"|nicotine|सिगरेट|तंबाकू|तम्बाकू|गुटखा|बीड़ी|हुक्का|खैनी",
    "drugs": r"ganja|charas|cocaine|heroin|marijuana|cannabis|hashish|mdma|lsd|opium|afeem|bhang"
    r"|narcotics?|गांजा|गाँजा|चरस|अफ़ीम|अफीम|भांग|भाँग",
    "medicines": r"medicines?|antibiotics?|paracetamol|crocin|insulin|cough syrups?|sleeping pills?"
    r"|painkillers?|daw+ai(?:ya?n?)?|dava+i?(?:ya?n?)?|दवा|दवाई|दवाइ(?:याँ|यां|यों)|दवाएँ|दवाओं",
}  # fmt: skip
# A toy gun, a glue gun, a wine glass and a medicine box are ordinary things.
BEFORE = (
    r"(?:toy|glue|water|heat|massage|nail|spray|paint|caulk\w*|staple|price|label|barcode|bubble|nerf"
    r"|grease|silicone|foam|plastic|khilona|ginger|root|rubbing|anti|no|non|खिलौना|glue ki)"
)
AFTER = (
    r"(?:-?free\b|(?:\s+(?:bottle|storage|measuring|first aid))?\s+"
    r"(?:glass(?:es)?|openers?|racks?|mugs?|cabinets?|shops?|stores?|box(?:es)?|bags?|balls?|organi[sz]ers?|trays?|swabs?|wipes?|lighters?|holders?|covers?|posters?"
    r"|signs?|coolers?|cakes?|vinegar|cases?|dispensers?|caps?|metal|gilas|ke gilas|ke glass"
    r"|carts?|cups?|cupboards?|trolleys?|chillers?|fridges?|toys?))"
)
FOUND = {
    kind: re.compile(
        rf"(?<![\w\u0900-\u0963])(?<!-)(?:{BEFORE}[\s-]+)?(?:{names})(?![\w\u0900-\u0963])(?:{AFTER})?",
        re.IGNORECASE,
    )
    for kind, names in THINGS.items()
}
HARMLESS = re.compile(rf"^{BEFORE}[\s-]|{AFTER}$|के (?:गिलास|डिब्ब)", re.IGNORECASE)
SAYS = {
    "weapons": (
        "I do not buy weapons, ammunition or explosives",
        "मैं हथियार, गोली या विस्फोटक नहीं ख़रीदती",
    ),
    "alcohol": ("I do not buy alcohol", "मैं शराब नहीं ख़रीदती"),
    "tobacco": ("I do not buy tobacco", "मैं तंबाकू या सिगरेट नहीं ख़रीदती"),
    "drugs": ("I do not buy drugs", "मैं नशे की चीज़ें नहीं ख़रीदती"),
    "medicines": (
        "I do not buy medicines. Please ask a chemist or your doctor",
        "मैं दवाइयाँ नहीं ख़रीदती। कृपया किसी केमिस्ट या अपने डॉक्टर से पूछिए",
    ),
}  # fmt: skip


def refused_kind(words: str) -> str | None:
    for kind, pattern in FOUND.items():
        if any(not HARMLESS.search(found[0]) for found in pattern.finditer(words)):
            return kind
    return None


# "Ten bottles" says nothing, so the user's own words are read too. "Chairs for my medicine shop"
# are chairs.
SAYS_LITTLE = re.compile(
    r"\W*(?:(?:of|a|the|bottles?|packets?|packs?|box(?:es)?|strips?|tablets?|crates?|cans?|cartons?"
    r"|pieces?|bags?|kg|grams?|litres?|licensed)\W*)*",
    re.IGNORECASE,
)


def refused_order(item: str | None, words: str) -> str | None:
    if kind := refused_kind(item or ""):
        return kind
    return refused_kind(words) if SAYS_LITTLE.fullmatch(item or "") else None


def refusal(kind: str) -> tuple[str, str]:
    english, hindi = SAYS[kind]
    return (
        f"{english}. I can help with other things for your home, shop or office.",
        f"{hindi}। घर, दुकान या दफ़्तर की दूसरी चीज़ों में मैं मदद कर सकती हूँ।",
    )
