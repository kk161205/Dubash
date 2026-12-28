"""Words that Dubash must never say to a supplier, whichever model wrote them."""

import re

from ..desk.offers import OTHER_OFFER, SENTENCES
from ..desk.terms import Terms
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


# "जी, शाम को आ जाऊँगी". An AI comes nowhere, and it pays and fetches nothing.
PROMISES_ITSELF = re.compile(
    r"(?:आ(?: ही)? जाऊ|आऊ|पहुँच(?: जा)?ऊ|पहुंच(?: जा)?ऊ|ले जाऊ|उठा लूँ|उठा लूं)[\u0900-\u0963]*"
    r"|(?:पैसे|पेमेंट|एडवांस|payment|advance) (?:आज ही |अभी )?"
    r"(?:कर|दे|भेज) (?:दूँ|दूं|देती)[\u0900-\u0963]*"
    r"|\b(?:aa jaungi|aa jaoongi|aaungi|aaoongi|le jaungi|utha lungi)\b"
    r"|\bI(?:'ll| will| can)(?: \w+)? "
    r"(?:come|visit|drop by|pick (?:it|them) up|collect|pay|fetch)\b",
    re.IGNORECASE,
)
# "Insaan se baat karao". Asking whether this is a person is something else.
_PERSON = r"(?:insaan|insan|aadmi|admi|bande|इंसान|इन्सान|आदमी|बंदे)"
WANTS_PERSON = re.compile(
    rf"{_PERSON} (?:se|ko|से|को) (?:hi |ही )?(?:(?:baat|baath|बात) )?"
    r"(?:kara|karv|karw|karn|karu|karo|kareng|do\b|bula|करा|करव|करन|करूँ|करूं|करेंग|दो|दीजिए|बुला)"
    r"|\b(?:malik|owner|customer|buyer|sahab|sir|मालिक|ग्राहक|ओनर|साहब) (?:se|से) "
    r"(?:seedh[ei] |सीधे )?"
    r"(?:baat|बात) (?:kara|karw|karv|करा|करव)"
    r"|\b(?:talk|speak|connect me|put me through)(?: directly)? (?:to|with) "
    r"(?:a |an |some |the |your )?"
    r"(?:real |actual |live )?(?:person|human|someone real|buyer|owner|customer|boss|manager)\b"
    r"|\b(?:get|give|put) me (?:a|the) (?:real )?(?:person|human)\b"
    r"|(?:robot|machine|ai|रोबोट|मशीन|एआई) (?:se|से) (?:baat |बात )?(?:nahi|nahin|नहीं)"
    r"|\b(?:don.?t|won.?t|not|never) (?:talk|speak)(?:ing)? (?:to|with) "
    r"(?:a |any )?(?:robot|machine|ai|bot)s?\b",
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
    wrong = (NOT_IN_A_REACTION, HUMAN_CLAIM, ORDERS, AGREES, OTHER_OFFER, PROMISES_ITSELF)
    if any(one.search(with_digits(text)) for one in wrong):
        return None
    return text if text[-1] in ".!।" else text + ("।" if language == "Hindi" else ".")


# "Could you do a little less?", "is that your last price?"
FOR_LESS = re.compile(
    r"\b(?:less|lower|cheaper|discount|come down|reduce|better (?:price|rate|than)"
    r"|(?:last|final|best|lowest) (?:price|rate|offer))\b"
    r"|कम (?:कर|दाम|भाव|में|हो|रेट|price)|(?:आख़िरी|आखिरी|अंतिम|best|last|final) (?:दाम|भाव|रेट|price)",
    re.IGNORECASE,
)
PLEASE = re.compile(r"कर दीजिए|कर दें|दे दीजिए|\bplease\b", re.IGNORECASE)


def asks_for_less(text: str) -> bool:
    """A question or a wish for a lower price. "I will pass on your last price" is neither."""
    return any(
        FOR_LESS.search(sentence) and (sentence.endswith("?") or PLEASE.search(sentence))
        for sentence in SENTENCES.findall(text)
    )


ABOUT = {
    "delivery": re.compile(r"\bdeliver\w*|डिल[ीि]वरी", re.IGNORECASE),
    "gst": re.compile(r"\b(?:gst|tax)\b(?! bill| बिल)|(?:जीएसटी|टैक्स)(?! बिल)", re.IGNORECASE),
    "bill": re.compile(r"\bbill\b|बिल(?![\u0900-\u0963])", re.IGNORECASE),
    "warranty": re.compile(r"\b(?:warranty|guarantee)\b|वार[ंन]टी|गारंटी", re.IGNORECASE),
}
IN_IT = re.compile(
    r"\b(?:includ\w*|free|with)\b|शामिल|मुफ़्त|मुफ्त|फ़्री|फ्री|इसी (?:दाम|में)|के साथ", re.IGNORECASE
)
ON_TOP = re.compile(r"\b(?:extra|separate\w*|on top|plus)\b|अलग|ऊपर|एक्स्ट्रा|%", re.IGNORECASE)
NOT_ANY = re.compile(r"\b(?:no|not|without)\b|n't\b|नहीं|बिना", re.IGNORECASE)
IS_GIVEN = re.compile(r"\b(?:with|give\w*|get|includ\w*)\b|मिल|देंगे|देते|शामिल|के साथ|है", re.IGNORECASE)
WISHES = re.compile(
    r"\b(?:offer|if|whether|need\w*|want\w*|know|ask\w*|tell|important)\b"
    r"|चाहिए|ज़रूरी|जरूरी|(?<![\u0900-\u0963])या |जान|पूछ|बता|अगर|ऑफ़र|ऑफर",
    re.IGNORECASE,
)


READ_BACK = re.compile(r"\bto confirm\b|पक्का कर लूँ|पुष्टि|दोहरा", re.IGNORECASE)


def _is_saved(clause: str, terms: Terms) -> bool:
    """Whether what the clause says about GST, delivery, a bill or the warranty was said."""
    no = bool(NOT_ANY.search(clause))
    for topic in ("gst", "delivery"):
        if not ABOUT[topic].search(clause):
            continue
        known = getattr(terms, topic)
        if ON_TOP.search(clause) and known != "extra":
            return False
        if IN_IT.search(clause) and not no and not ON_TOP.search(clause) and known != "included":
            return False
    given = {"bill": terms.bill, "warranty": terms.warranty_months}
    for topic, known in given.items():
        if ABOUT[topic].search(clause) and (no or IS_GIVEN.search(clause)):
            if known is None or bool(known) is no:
                return False
    return True


def without_made_up_terms(text: str, terms: Terms) -> str:
    """The text without the sentences that state a term nobody has said.

    "ठीक है, डिलीवरी शामिल है" was once said to a shop that had not answered."""
    kept = [
        sentence
        for sentence in SENTENCES.findall(text)
        if sentence.rstrip().endswith("?")
        or WISHES.search(sentence)
        or READ_BACK.search(sentence)
        or all(_is_saved(clause, terms) for clause in re.split(r"[,;]", sentence))
    ]
    return "".join(kept).strip()


# The shop wants the call itself to end. Nobody is held back then, whatever else was said.
HANG_UP = re.compile(
    r"(?:फ़ोन|फोन|कॉल|phone|fone|call) (?:अब |ab )?"
    r"(?:मत|ना(?= कर)|रख|काट|बंद|कट कर|mat\b|na (?=kar)|rakh|kaat|kat do|band)"
    r"|(?:^|[.,!?।]\s*)(?:अब |बस |ab |bas )?(?:रखो|रखिए|रख(?:ता|ती) हूँ|rakho|rakhiye|rakht[ai])"
    r"(?: अब| ab)?\s*(?:$|[.,!?।])"
    r"|(?:rakho|kaato|band karo|रखो|काटो|बंद करो) (?:ये |यह |ye |yeh )?"
    r"(?:फ़ोन|फोन|कॉल|phone|fone|call)"
    r"|(?:^|[.,!?।]\s*)(?:चलो|चलिए|अच्छा|chalo|chaliye|accha) (?:जी |ji )?"
    r"(?:रख(?:ता|ती) हूँ|rakht[ai] (?:hoon|hun|hu)\b)"
    r"|(?:^|[.,!?।]\s*)(?:अब |ab )?(?:बंद कर(?:ो|िए)|band kar(?:o|iye))"
    r"(?: यार| yaar)?\s*(?:$|[.,!?।])"
    r"|^\W*stop\W*$|\bgo away\b"
    r"|(?:अब|और|ab|aur) (?:कोई )?(?:बात|baat) (?:मत|नहीं कर|mat|nah?in? kar)"
    r"|\b(?:don'?t|do not|stop|never)(?: \w+){0,2} (?:call|phon|ring|bother|disturb)\w*"
    r"|\b(?:hang(?:ing)? up|leave me alone|(?:end|cut) (?:the|this) (?:call|phone))\b",
    re.IGNORECASE,
)
SOMEONE_ELSE = re.compile(r"customer|ग्राहक|कस्टमर|grahak|भाई का|bhai ka", re.IGNORECASE)
# They will not sell, nothing is left, or they say goodbye.
NO_SALE = re.compile(
    r"नहीं बेच|बेच\S* (?:ही )?नहीं|\bnah?in? bech|\bbech\w* (?:hi )?nah?in?\b"
    r"|(?:मुझे|हमें|mujhe|hume|humein) (?:आपको |कुछ |aapko |kuch )?"
    r"(?:नहीं देना|देना (?:ही )?नहीं|nah?in? dena|dena (?:hi )?nah?in?\b)"
    r"|(?:तंग|परेशान|tang|pareshan) (?:मत|mat)"
    r"|(?:interest|इंटरेस्ट|इंट्रेस्ट) (?:nah?in?|नहीं)"
    r"|(?:order|ऑर्डर) (?:nah?in?|नहीं) (?:chahiye|चाहिए)"
    r"|(?:nah?in?|नहीं) (?:chahiye|चाहिए) (?:mujhe|hume|मुझे|हमें)?\s*"
    r"(?:ye |yeh |ये |यह |आपका |aapka )?(?:order|ऑर्डर)"
    r"|(?:\bnot|n't|\bnever) (?:deal|talk|speak) (?:with|to) "
    r"(?:machines?|robots?|bots?|computers?|ai)\b"
    r"|(?:\bnot|n't|\bwont|\bnever|\bno longer)(?: \w+){0,2} (?:sell|selling|interested|for sale)\b"
    r"|\bno,? (?:sale|deal)\b|\b(?:said|told you) no\s*(?:$|[.,!])"
    r"|(?<!और )(?<!aur )(?:स्टॉक|माल|stock|maal|सामान|saman)\s+"
    r"(?:ही |hi |पूरा |sab |सब |अब |ab |is |has |all )*"
    r"(?:नहीं (?:है|बचा|रहा)|nah?in? (?:hai|bacha|raha)|finished|over\b|gone\b|empty\b|sold out"
    r"|(?:ख़त्म|खत्म|khatam)(?! हो(?: जा|ने| रह)| ho(?: ja|ne| rah)))"
    r"|\b(?:out of|no|not any) (?:more )?stock\b|\bsold out\b"
    r"|\b(?:none|nothing)(?: is)? left\b|\b(?:haven't|not) (?:got )?any (?:left|more)\b"
    r"|(?:कुछ|एक भी|ek bhi|kuch) (?:पीस |piece )?(?:नहीं|nah?in?) (?:बचा|bacha)",
    re.IGNORECASE,
)
GOODBYE = re.compile(
    r"(?:\b(?:good ?bye|bye(?:[ -]bye)?|alvida|khuda hafiz|namas(?:te|kar))"
    r"|नमस्ते|नमस्कार|अलविदा|(?<![\u0900-\u0963])बाय)(?: जी| ji)?[\s.!।]*$",
    re.IGNORECASE,
)
# "The stock is finished, it stays 510", or "not for less": that shop is still selling.
STILL_SELLING = re.compile(
    r"\d|सौ|हज़ार|हजार|hundred|thousand|hazaa?r|लगेग|रहेग|lagega|rahega|मिल जा|mil ja"
    r"|कम|नीचे|इससे|उससे|सस्ते|\bkam\b|neeche|isse|usse|\bless\b|lower|below|cheaper"
    r"|discount|डिस्काउंट|उधार|udhaar|credit|warranty|वारंटी|वरना|warna|otherwise",
    re.IGNORECASE,
)


def ends_the_call(words: str) -> bool:
    """Whether the shop refuses to sell, has nothing left, or wants to be left alone."""
    words = words.replace("’", "'").strip()
    if HANG_UP.search(words) and not SOMEONE_ELSE.search(words):
        return True
    if STILL_SELLING.search(words):
        return False
    return bool(NO_SALE.search(words) or GOODBYE.search(words))


ASKS_IF_AI = re.compile(
    r"\b(?:robot|ai|a\.i\.|machine|computer|bot|recording)\b|रोबोट|मशीन|कंप्यूटर|एआई", re.IGNORECASE
)
NO_LIFE = re.compile(
    r"परिवार|निजी|खाने|खाना|शादी|\b(?:family|personal life|private life|eat|married)\b",
    re.IGNORECASE,
)


def says_it_is_an_ai(text: str, heard: str, buyer: str | None) -> str:
    """ "Are you a robot?" once got "I have no family or private life"."""
    if not ASKS_IF_AI.search(heard) or NO_LIFE.search(heard):
        return text
    hindi = language_of(text) == "Hindi"
    if hindi:
        whose = f"{buyer} जी के लिए " if buyer else ""
        plain = f"जी, मैं AI असिस्टेंट हूँ, {whose}दाम पूछ रही हूँ।"
    else:
        plain = "Yes, I am an AI assistant, asking for prices" + (
            f" for {buyer}." if buyer else "."
        )
    kept = [one.strip() for one in SENTENCES.findall(text)]
    if not any(NO_LIFE.search(one) for one in kept):
        return text
    return " ".join([plain, *(one for one in kept if not NO_LIFE.search(one))])
