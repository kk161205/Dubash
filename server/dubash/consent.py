"""Reads a yes or a no to an offer, in 11 languages.

A yes orders something, so it counts only if nothing else is said. "Ok, that is too expensive"
has a yes word in it and is not a yes. Any word that is not known here makes the answer unclear,
and then Dubash asks again.
"""

import re
import unicodedata

from .desk.offers import SAID_NO

NO = re.compile(
    # Only a first "ना" is a no. "कर दो ना" is a friendly yes.
    r"\bcancel\b|\bstop\b|\bdon.?t\b|\bnever\b|रुको|मत |रद्द|रहने द"
    r"|^\W*(?:जी\W+|ji\W+)?(?:ना|na|naa)(?![\w\u0900-\u0963])"
    r"|নয়|(?<!\S)না(?![^\s.,!?।])|નહીં|(?<!\S)ના(?![^\s.,!?।])"
    r"|ಇಲ್ಲ|ಬೇಡ|ഇല്ല|വേണ്ട|नको|नाही|ନାହିଁ|(?<!\S)ନା(?![^\s.,!?।])|ਨਹੀਂ|(?<!\S)ਨਾ(?![^\s.,!?।])"
    r"|இல்லை|வேண்டாம்|లేదు|వద్దు",
    re.IGNORECASE,
)

# Each of these is a yes to "Shall I go ahead?".
YES = """
yes|yeah|yep|yup|ok|okay|sure|go ahead|go for it|do it|book it|order it|confirm it|please do
sounds good|that works|i agree|i accept|approved|take it|i'll take it|i will take it|buy it|get it
let's do it|go with it|place the order|proceed|deal|done deal
haan|han|theek hai|thik hai|kar do|kardo|kar dijiye|bilkul|pakka|aage badho|le lo|order kar do
order karo|book kar do|book karo|book kar dijiye|final karo|final kar do|pakka karo|pakka kar do
हाँ|हां|ठीक है|ठीक|कर दो|कर दीजिए|कर दीजिये|कर दें|करो|कीजिए|आगे बढ़ो|आगे बढ़िए|आगे बढ़ें|बढ़ो|बढ़िए
मंज़ूर|मंजूर|मंज़ूर है|बिल्कुल|बिलकुल|पक्का|पक्का करो|पक्का कर दो|बुक कर दो
बुक करो|बुक कर दीजिए|ऑर्डर करो|ऑर्डर कर दो|ऑर्डर कर दीजिए|फ़ाइनल करो|फाइनल करो|फ़ाइनल कर दो|फाइनल कर दो
ले लो|ले लीजिए
হ্যাঁ|হ্যা|ঠিক আছে|করুন|করো|করে দিন|করে দাও|এগিয়ে যান
હા|બરાબર|બરાબર છે|ઠીક છે|કરો|કરી દો|આગળ વધો
ಹೌದು|ಸರಿ|ಮಾಡಿ|ಮುಂದುವರಿಸಿ|ಮುಂದುವರಿಯಿರಿ
അതെ|ശരി|ചെയ്യൂ|ചെയ്തോളൂ|മുന്നോട്ട് പോകൂ
हो|होय|चालेल|ठीक आहे|करा|करून टाका|पुढे जा
ହଁ|ଠିକ୍ ଅଛି|ଠିକ ଅଛି|ଠିକ୍|କରନ୍ତୁ|ଆଗକୁ ବଢ଼ନ୍ତୁ
ਹਾਂ|ਠੀਕ ਹੈ|ਠੀਕ|ਕਰੋ|ਕਰ ਦਿਓ|ਅੱਗੇ ਵਧੋ
ஆம்|ஆமா|ஆமாம்|சரி|செய்யுங்கள்|செய்யுங்க|பண்ணுங்க
అవును|సరే|చేయండి|చెయ్యండి|కానివ్వండి|ముందుకు వెళ్ళండి
"""
# These also just mean "I heard you", so with a thank-you they may end the talk.
ONLY_HEARD = "ok|okay|sure|theek hai|thik hai|ठीक है|ठीक"
THANKS = "thanks|thank you|धन्यवाद|शुक्रिया|dhanyavaad|shukriya"
# Polite words that change nothing about a yes. On their own they are no answer.
FILLERS = """
please|thanks|thank you|dubash|then|now|and|it|that|this|with it|with that|with this|for it|for me
all right|just|of course
fine|great|good|perfect|that's fine|that is fine|it's fine|it is fine|that's good|that is good
the offer|this offer|that offer|the deal|this deal|that deal|the order
ji|acha|achha|accha|chalo|na|to
जी|अच्छा|चलो|चलिए|ना|तो|प्लीज़|प्लीज|धन्यवाद|शुक्रिया|दुभाष|इसे|इसको|यह|ये|अभी|बहुत अच्छा|सही है
জি|ধন্যবাদ|જી|આભાર|અવશ્ય|ધન્યવાદ|ಧನ್ಯವಾದ|ದಯವಿಟ್ಟು|നന്ദി|ദയവായി|धन्यवाद|कृपया|ଧନ୍ୟବାଦ|ଆଜ୍ଞା
ਜੀ|ਧੰਨਵਾਦ|நன்றி|தயவுசெய்து|ధన్యవాదాలు|దయచేసి|అండి
"""


def _plain(text: str) -> str:
    """Small letters and single spaces, without marks such as commas."""
    # NFKD would split letters, and NFC writes "ढ़" in one way only.
    text = unicodedata.normalize("NFC", text).lower().replace("’", "'")
    return " ".join(re.sub(r"[^\w\s'\u0900-\u0963\u0970-\u0d7f\u200c\u200d]", " ", text).split())


def _phrases(text: str) -> list[str]:
    return sorted(
        (_plain(one) for line in text.split("\n") for one in line.split("|") if one), key=len
    )[::-1]


_YES, _FILLERS = _phrases(YES), _phrases(FILLERS)
_ONLY_HEARD, _THANKS = _phrases(ONLY_HEARD), _phrases(THANKS)


def _without(words: str, phrases: list[str]) -> str:
    """The words that are left. "|" marks where something was, so that no new phrase appears."""
    words = f" {words} "
    for phrase in phrases:
        while f" {phrase} " in words:
            words = words.replace(f" {phrase} ", " | ")
    return words.strip()


def says_yes(words: str) -> bool | None:
    """True or False for a clear answer, and None for anything else."""
    if NO.search(words) or SAID_NO.search(words):
        return False
    if "?" in words:
        return None
    said = _plain(words)
    left = _without(said, _YES)
    if left == said or not said:
        return None
    if _without(said, _THANKS) != said and _without(_without(said, _ONLY_HEARD), _YES) == _without(
        said, _ONLY_HEARD
    ):
        return None  # "Ok, thanks" may be a goodbye.
    return True if not _without(left, _FILLERS).replace("|", "").strip() else None
