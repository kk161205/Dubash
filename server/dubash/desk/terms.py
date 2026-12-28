"""What an offer really includes: tax, delivery, a bill, a warranty and the brand.

The cheapest first price is often not the cheapest order, so offers are compared by what one
piece costs in the end. Nothing here is ever guessed: a term that nobody answered is unknown.
"""

import json
import re
import sqlite3
from dataclasses import asdict, dataclass, replace

from ..numbers import small_number, with_digits
from . import conditions
from .prices import PLUS_GST, charges, with_rupees
from .said_prices import gst_apart

# Most goods have this rate. It is used only if a shop says "plus GST" and gives no rate.
USUAL_GST = 18

TOPICS = {
    "gst": r"\bgst\b|\btax\b|जीएसटी|जी\.?एस\.?टी|टैक्स",
    # "The price is with GST" is not yet a promise of a bill.
    "bill": r"\bbill\b|\binvoice\b|\breceipt\b|\bslip\b|बिल(?!्?कुल)|रसीद|पर्ची",
    "delivery": r"\bdeliver\w*|\btransport\w*|\bfreight\b|\bpick ?up\b|\bcollect\b|\bbhada\b"
    r"|\btempo\b|डिलीवर|डिलिवर|भाड़ा|पहुँचा|पहुंचा|ट्रांसपोर्ट|टेम्पो|टेंपो|उठा|ले जाना",
    "warranty": r"\bwarrant\w*|\bguarant\w*|वारंटी|वॉरंटी|गारंटी",
    "brand": r"\bbrand\w*|\bcompany\b|\blocal\b|\bmake\b|ब्रांड|ब्रैंड|कंपनी|लोकल",
}
# "GST nahi lagta, slip milegi": no tax is added, and there is no bill for it either.
NO_GST = re.compile(
    r"\b(?:no|without|bina) gst\b(?! bill)|\bgst (?:nahi\w*|not|na)\b"
    r"|(?:बिना|बगैर) जीएसटी(?! बिल)|(?:जीएसटी|gst) नहीं"
    r"|\b(?:don.?t|do not|not) (?:charge|take|add|have) (?:any )?gst\b",
    re.IGNORECASE,
)
DELIVERY_SHARE = re.compile(
    r"(?:\bdeliver\w*|\btransport\w*|डिलीवर\S*|डिलिवर\S*|भाड़ा)(?:(?!gst|जीएसटी|tax)[^.।!?,\d])*"
    r"(\d+(?:\.\d+)?)\s*(?:%|percent|प्रतिशत|परसेंट)",
    re.IGNORECASE,
)
SHARE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|percent|प्रतिशत|परसेंट)", re.IGNORECASE)
# "GST इसी में है और delivery अलग": each part is about its own cost.
PARTS_OF_ANSWER = re.compile(
    r"[,.।!?;](?!\d)|\s(?:and|but|aur|lekin|और|लेकिन|मगर|पर)\s", re.IGNORECASE
)
ON_TOP = re.compile(
    r"%|\b(?:percent|extra|separate\w*|alag|upar|on top|additional)\b"
    r"|प्रतिशत|परसेंट|अलग|ऊपर|एक्स्ट्रा|वेगळ",
    re.IGNORECASE,
)
ADDED = re.compile(
    r"\b(?:plus|extra|separate\w*|alag|upar|on top|additional)\b|अलग|ऊपर|एक्स्ट्रा|प्लस|वेगळ",
    re.IGNORECASE,
)
# "GST जोड़ना पड़ेगा". Not "GST जोड़ दिया है", which is already in the price.
MUST_ADD = re.compile(
    r"(?:जोड़[\u0900-\u097f]*|\bjod\w*|\badd(?: (?:कर|kar)[\w\u0900-\u097f]*)?|देना|\bdena)\s+"
    r"(?:पड़|होग|लीजि|लेना|लो(?![\u0900-\u097f])|pad\w*|parega|hoga|lijiye|lena)"
    r"|\b(?:have to|need to|must|should|will|you) (?:add|pay)\b|\badd (?:the )?(?:gst|tax)\b",
    re.IGNORECASE,
)
NOT_ADDED = re.compile(r"\b(?:nahi\w*|not|no need)\b|n't\b|नहीं|मत ", re.IGNORECASE)
NOT_INCLUDED = re.compile(
    r"\bnot includ\w*|n't includ\w*|\b(?:includ\w*|shamil) nahi|(?:शामिल|include\w*) नहीं"
    r"|\b(?:nahi|not) shamil|\bfree (?:mein |me )?(?:nahi|not)"
    r"|\b(?:no|not) free\b|\bcosts? (?:you )?more\b"
    r"|(?:फ्री|फ़्री|मुफ़्त|मुफ्त|free) (?:में )?नहीं|\bat actuals?\b"
    r"|\bdelivery ke bina|\b(?:without|bina) deliver|डिलीवरी के बिना|बिना डिलीवरी|delivery के बिना"
    r"|(?:\b(?:kharch\w*|charges?|cost|kiraya|bhada)|ख़र्च\S*|खर्च\S*|चार्ज|किराया|भाड़ा)"
    r" (?:aapk[ao]|आपक[ाो]|baad|बाद|later)",
    re.IGNORECASE,
)
NOT_REALLY = re.compile(
    r"\b(?:no|not|nothing|without|nahi\w*|free|includ\w*|shamil"
    r"|discount|floor|isi (?:mein|me))\b|n't\b"
    r"|मंज़िल|मंजिल|नहीं|बिना|फ्री|फ़्री|मुफ़्त|मुफ्त|शामिल|इसी (?:में|दाम)",
    re.IGNORECASE,
)
# "दोनों इसी में हैं" answers more than the one thing that it names.
SAYS_BOTH = re.compile(
    r"\b(?:both|everything|dono|all(?! right| gst| bill))\b|\bsab\b(?! (?:mein|me|par|pe)\b)"
    r"|दोनों|दोनो|सब(?![\u0900-\u0963])(?! (?:में|पर))",
    re.IGNORECASE,
)
MONTHS = r"(?:months?|mahin\w*|mahee?n\w*|महीन\S*|माह|मंथ\S*)"
YEARS = r"(?:years?|yrs?|saal|sal|साल|वर्ष|वर्षों|वर्षे)"
LASTS = re.compile(
    rf"(\d+(?:\.\d+)?)[\s-]*(?:({MONTHS})|({YEARS}))(?![\w\u0900-\u0963])"
    r"(?!\s*(?:se|old|से|पुरान))",
    re.IGNORECASE,
)
# "50% advance before delivery" and "100% हो जाएगी" are no cost of the delivery.
NO_COST = re.compile(
    r"\b(?:advance|payment|cash|cod|discount)\b|एडवांस|पेमेंट|भुगतान|कैश|डिस्काउंट"
    r"|(?<!\d)100\s*(?:%|percent|प्रतिशत|परसेंट)",
    re.IGNORECASE,
)
ONE_YEAR = re.compile(r"(?<!\d )(?:\bsaa?l bhar\b|साल भर)", re.IGNORECASE)
NO_WARRANTY = re.compile(
    r"(?:\bwarrant\w*|\bguarant\w*|वारंटी|वॉरंटी|गारंटी)\s+(?:\S+\s+)?(?:nahi\w*|नहीं)"
    r"(?=\s*(?:$|[.,।!]|hai|है|mil|मिल|de|दे))"
    r"|\b(?:no|without|bina)\s+(?:warrant|guarant)\w*|(?:बिना|बगैर) (?:वारंटी|वॉरंटी|गारंटी)",
    re.IGNORECASE,
)
SMALL_NUMBER = re.compile(
    r"(?<![\w\u0900-\u0963])([^\W\d_][\w\u0900-\u0963]*)(?:[\s-]+([^\W\d_][\w\u0900-\u0963]*))?[\s-]+"
    rf"(?=(?:percent|प्रतिशत|परसेंट|{MONTHS}|{YEARS})(?![\w\u0900-\u0963]))",
    re.IGNORECASE,
)
# "You will get a GST bill" does not say that the tax comes on top.
SAYS_EXTRA = re.compile(
    r"%|percent|\b(?:plus|extra|separate\w*|alag|upar|on top|add\w*|jod\w*|lagega|lagta|charge\w*"
    r"|without|bina|not|no|nahi\w*|baad)\b|n't\b|\+|प्रतिशत|अलग|ऊपर|एक्स्ट्रा|जोड़|लगेगा|लगता|प्लस|बिना"
    r"|नहीं|वेगळ|वर\b",
    re.IGNORECASE,
)
ADDED = re.compile(
    r"\b(?:plus|extra|separate\w*|alag|upar|on top)\b|\+|अलग|ऊपर|एक्स्ट्रा|प्लस|वेगळ|वर\b",
    re.IGNORECASE,
)
NOT_ON_TOP = re.compile(
    r"\b(?:extra|separate\w*|alag|upar|includ\w*|shamil|on top)\b|अलग|ऊपर|शामिल|एक्स्ट्रा",
    re.IGNORECASE,
)
NOTHING_ON_TOP = re.compile(
    r"(?:gst|tax|जीएसटी|टैक्स)\W+(?:\w+\W+)?(?:extra|alag|upar|अलग|ऊपर|एक्स्ट्रा)(?: (?:se|से))?"
    r" (?:nahi\w*|नहीं)",
    re.IGNORECASE,
)
ONLY_A_SLIP = re.compile(
    r"\b(?:slip|parchi|kach+a (?:bill|slip)|plain (?:bill|receipt))\b|पर्ची|स्लिप|कच्च[ाी]"
    r"|\b(?:no|without|not? give(?: a)?)(?: \w+)? (?:gst )?bill\b"
    r"|\bbill (?:nahi\w*)\b|बिल नहीं|bill नहीं",
    re.IGNORECASE,
)
ONLY_YES = re.compile(
    r"\W*(?:(?:yes|yeah|haan|han|haa|ji|jee|ok|okay|theek hai|bilkul|sab"
    r"|हाँ|हां|जी|ठीक है|बिल्कुल|हो|होय)\W*)+",
    re.IGNORECASE,
)
# "Khud le jao": they do not bring it.
PICK_IT_UP = re.compile(
    r"\bkhud (?:hi |aa ?kar |aa ?ke )*(?:le ?ja\w*|utha\w*|aa ?kar)\b|\b(?:you|yourself) "
    r"(?:have to |must |can |will have to |need to )?(?:collect|pick (?:it |them )?up)\b"
    r"|\btake (?:it|them) (?:away )?yourself\b"
    r"|\btake (?:it|them) from (?:the|our|my) (?:shop|store|godown|warehouse)\b"
    r"|\b(?:no|not|don.?t|do not) deliver\w*\b(?! (?:charges?|cost|fees?|extra))"
    r"|\bdelivery aapko (?:hi )?karn|(?:डिलीवरी|delivery) आपको (?:ही )?करन"
    r"|\bdelivery (?:is |service )?not (?:there|available|possible|provided)\b"
    r"|\bdelivery nahi(?!\w* (?:lag|extra|alag))|(?:ख़ुद|खुद) (?:ही |आकर |आ कर |आके )*(?:ले ?जा|उठा)"
    r"|डिलीवरी नहीं (?:है|कर|द|हो)",
    re.IGNORECASE,
)
# Without one of these, nobody said that they do not deliver. "डिलीवरी 2 तारीख" was read as pickup.
NOT_BROUGHT = re.compile(
    r"\b(?:no|not|none|nahi\w*|don.?t|do not|can.?t|cannot|without|khud|self|yourself|collect\w*"
    r"|pick\w*|utha\w*|le ?ja\w*|aa ?k[ae]r?\w*|godown|warehouse|shop|store|dukaa?n|counter|ex)\b"
    r"|n't\b|नहीं|नही|ख़ुद|खुद|उठा|ले ?जा|आकर|आके|दुकान|गोदाम|बिना|शॉप|स्टोर|पिक|[\u0980-\u0d7f]",
    re.IGNORECASE,
)
GST_BILL = re.compile(
    r"(?:gst|tax|जीएसटी|टैक्स)\s+(?:ka |का |wala |वाला )?(?:bill|invoice|बिल)", re.I
)
SLIP_NOT_ONLY = re.compile(
    r"\bnot (?:a |just )?(?:a )?slip\b|पक्का बिल|\bpakka bill\b", re.IGNORECASE
)
# "Everything included" answers both the tax and the delivery.
ALL_INCLUDED = re.compile(
    r"\b(?:all|everything)(?: is| are)? includ\w*|\ball[- ]inclusive\b|\bincluding everything\b"
    r"|\bsab (?:kuch )?(?:shamil|mila ?ke?|mila ?kar|include\w*|jod ?ke?|jodkar)\b"
    r"|सब ?(?:कुछ )?(?:शामिल|मिलाकर|मिला के|जोड़कर|जोड़ के|include)"
    r"|(?:सगळं|सगळे|सर्व) ?(?:धरून|मिळून|समाविष्ट|पकडून)",
    re.IGNORECASE,
)
# "The rest is included" does not take back a cost that they named before.
REST_INCLUDED = re.compile(
    r"\b(?:rest|everything else|ba+[ck]?ki)\b[^.।?!]*(?:includ|shamil|शामिल)"
    r"|बा(?:क़|क)ी[^.।?!]*(?:includ|shamil|शामिल|इनक्लूड)",
    re.IGNORECASE,
)
# "Delivery by Saturday" was once saved as "delivery is included".
SAYS_INCLUDED = re.compile(
    r"\b(?:includ\w*|inclusive|free|with|shamil|saath|sath|samet|mila ?(?:ke?|kar)|same price"
    r"|is(?:i|hi)? (?:mein|me|daam|rate|price)|on us|our side|(?:hamari|apni) taraf"
    r"|no(?:thing)? (?:\w+ )?(?:extra|charges?|cost)|won.?t (?:charge|cost)|not (?:charge|extra))\b"
    r"|शामिल|फ्री|फ़्री|मुफ़्त|मुफ्त|साथ|समेत|सहित|मिला ?(?:कर|के)|इसी (?:दाम|रेट|में|price|rate)"
    r"|इस(?:में| दाम| रेट)|(?:हमारी|अपनी) (?:तरफ़|तरफ|ओर)|सकट|धरून|समाविष्ट|मोफत"
    r"|(?:charge|extra|चार्ज|ख़र्च|खर्च|पैसे|पैसा|एक्स्ट्रा|अलग(?: से)?|alag(?: se)?|lag\w*|लग\S*) "
    r"(?:nahi\w*|नहीं)|(?:nahi\w*|नहीं) (?:lag\w*|लग\S*)",
    re.IGNORECASE,
)
# "500, with GST and delivery" says it plainly, also if the agent did not send it.
_GST = r"(?:gst|tax|जीएसटी|टैक्स)"
_DELIVERY = r"(?:(?:home )?deliver(?:y|ies)|डिलीवरी|डिलिवरी)"
_BOTH = rf"(?:{_GST}|{_DELIVERY})(?:\s*(?:and|aur|&|और|,)\s*(?:{_GST}|{_DELIVERY}))?"
PLAINLY_WITH = re.compile(
    rf"(?<!\w)(?:with|including|inclusive of|includes|incl\.?)\s+(?:the\s+|free\s+)?({_BOTH})(?!\w)"
    r"(?!\s*(?:bill|invoice|receipt|slip|charge|cost|number|बिल|रसीद|चार्ज|ख़र्च|खर्च))"
    rf"|(?<!\w)({_BOTH})\s+(?:(?:is|are|bhi|dono|both|sab|भी|दोनों|सब)\s+)*"
    r"(?:(?:ke|के)\s+(?:saa?th|साथ)|included|inclusive|shamil|samet|mila ?(?:ke|kar)"
    r"|शामिल|सहित|समेत|मिला ?(?:के|कर))(?![\w\u0900-\u0963])",
    re.IGNORECASE,
)
SAYS_BILL = re.compile(
    r"\bbill (?:bhi |pakka |zaroor |to )*(?:milega|milegi|denge|dunga|doonga|de dunga)\b"
    r"|\bpakka bill\b"
    r"|\bwith (?:a )?(?:proper |pakka )?(?:gst |tax )?bill\b"
    r"|बिल (?:भी |पक्का |ज़रूर |तो )*(?:मिलेग|दें|दूँ|दूं)"
    r"|पक्का बिल",
    re.IGNORECASE,
)
PLAINLY_FREE = re.compile(
    rf"\bfree (?:home )?{_DELIVERY}|{_DELIVERY}\s+(?:(?:is|bhi|to|bilkul|भी|तो|बिल्कुल)\s+)*"
    r"(?:free|muft|फ्री|फ़्री|मुफ़्त|मुफ्त)(?![\w\u0900-\u0963])",
    re.IGNORECASE,
)
ONLY_IF = re.compile(
    r"\b(?:if|only|unless|agar|tabhi|above|over|upar|loge|lenge|lo (?:to|toh)|tha|thi|pehle|was"
    r"|earlier|before|local|bahar|outside)\b|"
    r"अगर|तभी|ऊपर|से ज़्यादा|लोगे|लो तो|था|थी|पहले|लोकल|बाहर",
    re.IGNORECASE,
)
# "It should be fine" is not an answer.
UNSURE = re.compile(
    r"\b(?:maybe|perhaps|probably|not sure|don.?t know|should be|have to (?:check|ask)|i think"
    r"|shayad|pata nahi|pakka nahi|dekh\w* (?:lenge|padega|hoga))\b"
    r"|शायद|पता नहीं|मालूम नहीं|पक्का नहीं|देखना (?:पड़ेगा|होगा)|देख ले|पूछना|पूछकर",
    re.IGNORECASE,
)


SENTENCE = re.compile(r"[^.।!?]+[.।!?]?")

# How the report says each problem, in English and in Hindi. "But it ..."
PROBLEMS = {
    "no_bill": ("gives no GST bill", "जीएसटी बिल नहीं देते"),
    "bill_unknown": ("did not say if there is a GST bill", "जीएसटी बिल के बारे में नहीं बताया"),
    "no_warranty": ("gives no warranty", "वारंटी नहीं देते"),
    "short_warranty": ("gives a shorter warranty than you need", "आपकी ज़रूरत से कम वारंटी देते हैं"),
    "warranty_unknown": ("did not say if there is a warranty", "वारंटी के बारे में नहीं बताया"),
    "other_brand": ("has another brand", "दूसरा ब्रांड रखते हैं"),
    "brand_unknown": ("did not name the brand", "ब्रांड नहीं बताया"),
    "no_delivery": ("does not deliver", "डिलीवरी नहीं करते"),
    "minimum_order": ("sells only larger orders", "इससे बड़ा ऑर्डर ही लेते हैं"),
    "delivery_unknown": ("did not say if they deliver", "डिलीवरी के बारे में नहीं बताया"),
}


DRAWBACKS = {
    "no_bill": ("no GST bill", "जीएसटी बिल नहीं"),
    "no_warranty": ("no warranty", "वारंटी नहीं"),
    "no_delivery": ("no delivery", "डिलीवरी नहीं"),
    "local_brand": ("a local brand", "लोकल ब्रांड"),
}
HAS_DRAWBACK = {
    "no_bill": "gives no GST bill",
    "no_warranty": "gives no warranty",
    "no_delivery": "does not deliver",
    "local_brand": "has a local brand",
}
LOCAL = re.compile(r"\blocal|\bno brand|\bunbranded|लोकल", re.IGNORECASE)


def _months(count: int) -> str:
    return f"{count} month{'s' * (count != 1)}"


@dataclass(frozen=True)
class Needs:
    """What the user will not do without."""

    bill: bool = False
    warranty_months: int | None = None
    brand: str | None = None
    delivery: bool = False
    # "A warranty would be nice": every shop is asked, but no offer is dropped for it.
    asks_warranty: bool = False

    def in_words(self) -> list[str]:
        words = ["a GST bill"] if self.bill else []
        if self.warranty_months:
            # One month stands for "with a warranty", because they named no length.
            some = self.warranty_months == 1
            words.append("a warranty" if some else f"a warranty of {self.warranty_months} months")
        if self.brand:
            words.append(f"the brand {self.brand}")
        if self.delivery:
            words.append("delivery")
        return words


@dataclass(frozen=True)
class Terms:
    # "included", "extra", or "none" if the shop takes no GST at all. None if nobody said.
    gst: str | None = None
    gst_percent: float | None = None
    bill: bool | None = None
    # "included", "extra", or "none" if they do not deliver.
    delivery: str | None = None
    # For the whole order.
    delivery_paise: int | None = None
    delivery_percent: float | None = None
    # 0 means that there is none.
    warranty_months: int | None = None
    brand: str | None = None
    # What they want in return for this price.
    advance: bool | None = None
    advance_percent: float | None = None
    advance_paise: int | None = None
    pay_today: bool | None = None
    cash: bool | None = None
    # The smallest order that they take, if the user's is smaller. 0 if they take that one too.
    least: int | None = None

    def condition(self, hindi: bool = False) -> str:
        return conditions.in_hindi(self) if hindi else conditions.in_english(self)

    def needs_condition(self, hindi: bool = False) -> str:
        """A whole sentence for the user, or nothing."""
        if not (condition := self.condition(hindi)):
            return ""
        return f"यह दाम {condition} ही है।" if hindi else f"This price needs {condition}."

    def all_in(self, price_paise: int, quantity: int) -> int:
        """What one piece costs in the end, as far as it is known."""
        extra = 0.0
        if self.gst == "extra":
            extra += self.gst_percent or USUAL_GST
        if self.delivery == "extra":
            extra += self.delivery_percent or 0
        paise = price_paise + round(price_paise * extra / 100)
        if self.delivery == "extra" and self.delivery_paise:
            paise += -(-self.delivery_paise // quantity)
        return paise

    def asks_more_than(self, before: "Terms") -> bool:
        """A new cost or condition. A yes that comes with one is not yet a yes to it."""
        costs = ("delivery_paise", "delivery_percent")
        return (
            (self.condition() != before.condition() and bool(self.condition()))
            or (self.gst == "extra" and before.gst != "extra")
            or (self.delivery == "extra" and before.delivery != "extra")
            or any((getattr(self, one) or 0) > (getattr(before, one) or 0) for one in costs)
        )

    @property
    def delivery_cost_is_open(self) -> bool:
        cost = self.delivery_paise or self.delivery_percent
        return self.delivery == "extra" and not cost

    @property
    def cost_is_known(self) -> bool:
        answered = self.gst is not None and self.delivery is not None
        return answered and not self.delivery_cost_is_open

    def drawbacks(self) -> list[str]:
        """What they said that a buyer would want to know, as keys of DRAWBACKS."""
        found = {
            "no_bill": self.bill is False,
            "no_warranty": self.warranty_months == 0,
            "no_delivery": self.delivery == "none",
            "local_brand": bool(self.brand and LOCAL.search(self.brand)),
        }
        return [name for name, true in found.items() if true]

    def problems(self, needs: Needs) -> list[str]:
        """The needs that are not met, as keys of PROBLEMS. No answer counts as not met."""
        found = ["minimum_order"] if self.least else []
        if needs.bill and not self.bill:
            found.append("no_bill" if self.bill is False else "bill_unknown")
        if needs.warranty_months and (self.warranty_months or 0) < needs.warranty_months:
            if self.warranty_months is None:
                found.append("warranty_unknown")
            else:
                found.append("short_warranty" if self.warranty_months else "no_warranty")
        if needs.brand and not (self.brand and needs.brand.lower() in self.brand.lower()):
            found.append("brand_unknown" if self.brand is None else "other_brand")
        if needs.delivery and self.delivery in (None, "none"):
            found.append("no_delivery" if self.delivery else "delivery_unknown")
        return found

    def told(self) -> str:
        """Everything that matters, also what nobody said, so that a model cannot fill it in."""
        delivery = "not said"
        if self.delivery == "included":
            delivery = "included in the price"
        elif self.delivery == "none":
            delivery = "not offered"
        elif self.delivery == "extra":
            delivery = "costs extra"
        warranty = "not said"
        if self.warranty_months is not None:
            warranty = _months(self.warranty_months) if self.warranty_months else "none"
        gst = {
            None: "not said",
            "included": "included in the price",
            "extra": "costs extra",
            "none": "not charged",
        }
        bill = {None: "not said", True: "yes", False: "no"}
        return (
            f"GST: {gst[self.gst]}. GST bill: {bill[self.bill]}."
            f" Delivery: {delivery}. Warranty: {warranty}. Brand: {self.brand or 'not said'}."
            + (f" Their condition for this price: {self.condition()}." if self.condition() else "")
        )

    def in_words(self) -> str:
        """For the repeat, so that the supplier also says yes to these."""
        parts = []
        if self.gst:
            parts.append(
                "with GST"
                if self.gst == "included"
                else "without GST"
                if self.gst == "none"
                else f"plus {self.gst_percent or USUAL_GST:g}% GST"
            )
        if self.delivery == "included":
            parts.append("with delivery")
        elif self.delivery == "none":
            parts.append("without delivery")
        elif self.delivery == "extra":
            cost = (
                f"{self.delivery_paise // 100} rupees"
                if self.delivery_paise
                else f"{self.delivery_percent:g}%"
                if self.delivery_percent
                else "something"
            )
            parts.append(f"with {cost} extra for delivery")
        if self.bill is not None:
            parts.append("with a GST bill" if self.bill else "without a GST bill")
        if self.warranty_months:
            parts.append(f"with {_months(self.warranty_months)} of warranty")
        if condition := self.condition():
            parts.append(f"with {condition}")
        return ", ".join(parts)


def cost_in_words(terms: Terms, language: str) -> str:
    """What comes with the price or on top of it, for the report."""
    hindi = language == "Hindi"
    included = [
        ("GST", "जीएसटी")[hindi] if terms.gst == "included" else "",
        ("delivery", "डिलीवरी")[hindi] if terms.delivery == "included" else "",
    ]
    extra = [
        ("GST", "जीएसटी")[hindi] if terms.gst == "extra" else "",
        ("delivery", "डिलीवरी")[hindi] if terms.delivery == "extra" else "",
    ]
    both = " और " if hindi else " and "
    included, extra = both.join(filter(None, included)), both.join(filter(None, extra))
    if hindi:
        return ", ".join(
            filter(None, (included and f"{included} के साथ", extra and f"{extra} अलग से"))
        )
    return ", ".join(filter(None, (included and f"with {included}", extra and f"plus {extra}")))


def _small_numbers(words: str) -> str:
    """ "ढाई percent" is 2.5 percent, and "छह महीने" is 6 months."""

    def in_digits(found: re.Match[str]) -> str:
        first, last = found[1], found[2]
        if last is None:
            value = small_number(first)
        elif (value := small_number(first, last)) is None:
            value = small_number(last)
            if value is not None:
                return f"{first} {value:g} "
        return found[0] if value is None else f"{value:g} "

    return SMALL_NUMBER.sub(in_digits, words)


def _delivery_on_top(words: str) -> tuple[bool, float | None]:
    """Whether they said that delivery costs extra, and the percentage if it can be read."""
    for part in PARTS_OF_ANSWER.split(words):
        place = re.search(TOPICS["delivery"], part, re.IGNORECASE)
        if not place:
            continue
        before, after = part[: place.start()], part[place.start() :]
        # "GST 18% extra, delivery ..." in one breath: only the words after "delivery" are about it.
        tax = [one.end() for one in re.finditer(TOPICS["gst"], before, re.IGNORECASE)]
        about = after if tax else part
        if later := re.search(TOPICS["gst"], about[1:], re.IGNORECASE):
            about = about[: later.start() + 1]
        if NOT_INCLUDED.search(about) or (ON_TOP.search(about) and not NOT_REALLY.search(about)):
            share = SHARE.search(about)
            return True, float(share[1]) if share else None
    return False, None


def _plainly_included(words: str) -> set[str]:
    """ "gst" and "delivery", where a sentence says without any "but" that the price has them."""
    found = set()
    for sentence in SENTENCE.findall(words):
        if sentence.rstrip().endswith("?"):
            continue
        for clause in re.split(r"[,.।!;](?!\d)", sentence):
            # "GST ke saath 460 lagega" puts nothing on top.
            plain = re.sub(r"\blag(?:ega|ta)\b|लगेगा|लगता|डिल[ीि]वरी", "", clause)
            if SAYS_EXTRA.search(plain) or UNSURE.search(plain) or ONLY_IF.search(plain):
                continue
            for one in PLAINLY_WITH.finditer(clause):
                named = one[1] or one[2]
                found |= {"gst"} if re.search(_GST, named, re.IGNORECASE) else set()
                found |= {"delivery"} if re.search(_DELIVERY, named, re.IGNORECASE) else set()
            if PLAINLY_FREE.search(clause):
                found.add("delivery")
    return found


def _delivery_included(words: str) -> bool:
    """Whether the words say that delivery is in the price. A guess must not overrule that."""
    return any(
        SAYS_INCLUDED.search(part)
        and re.search(TOPICS["delivery"], part, re.IGNORECASE)
        and not NOT_INCLUDED.search(part)
        and not PICK_IT_UP.search(part)
        for part in PARTS_OF_ANSWER.split(words)
    )


def _gst_on_top(words: str) -> tuple[bool, float | None]:
    """Whether they said that GST comes on top, and the rate if it can be read."""
    only_gst = not re.search(TOPICS["delivery"], words, re.IGNORECASE)
    for part in PARTS_OF_ANSWER.split(words):
        others = f"{TOPICS['bill']}|{TOPICS['delivery']}"
        share = SHARE.search(part)
        # "You get a GST bill, 18% on top" names the tax only once.
        named = re.search(TOPICS["gst"], part, re.IGNORECASE) or (only_gst and share)
        if (
            named
            and not re.search(others, part, re.IGNORECASE)
            and (
                NOT_INCLUDED.search(part)
                or (ADDED.search(part) and not NOT_REALLY.search(part))
                or (MUST_ADD.search(part) and not NOT_ADDED.search(part))
            )
        ):
            return True, float(share[1]) if share else None
    return False, None


def _warranty_said(words: str, asked: bool) -> set[int]:
    """The lengths in months that the words give the warranty."""
    parts = re.split(r"[,.।!?](?!\d)", ONE_YEAR.sub("1 साल", words))
    topic = re.compile(TOPICS["warranty"], re.IGNORECASE)
    named = [part for part in parts if topic.search(part)]
    if not named:
        others = re.compile(f"{TOPICS['delivery']}|{TOPICS['gst']}", re.IGNORECASE)
        parts = [part for part in parts if asked and not others.search(part)]
    if NO_WARRANTY.search(words):
        return {0}
    return {
        round(float(found[1]) * (12 if found[3] else 1))
        for part in named or parts
        for found in LASTS.finditer(part)
    }


def only_what_was_said(heard: Terms, words: str | None, asked: set[str]) -> Terms:
    """Check the agent's claims: the words must be about it, or answer Dubash's question."""
    if words is None:
        return Terms()
    if UNSURE.search(words):
        # "The warranty is 6 months. I will ask the owner for a better price." The first is sure.
        # What is left must name its topic, because the unsure part may be the answer.
        sentences = SENTENCE.findall(words)
        if any(UNSURE.search(one) and len(one.split()) <= 2 for one in sentences):
            # "We give a GST bill. Maybe." The second sentence is about the first.
            return Terms()
        words = "".join(one for one in sentences if not UNSURE.search(one))
        asked = set()
        if not words.strip():
            return Terms()
    words = with_digits(_small_numbers(words)).replace("परसेंट", "percent")
    named = {topic for topic in TOPICS if re.search(TOPICS[topic], words, re.IGNORECASE)}
    others = named & {"gst", "bill", "warranty"}
    if others and "delivery" not in named and (len(others) > 1 or not SAYS_BOTH.search(words)):
        # "With GST?" and "with delivery?" were asked together, and only GST was answered.
        # "Yes, the price is with GST" is no promise about the delivery either.
        asked = asked - {"delivery"}
    if any(
        ALL_INCLUDED.search(sentence) and not sentence.endswith("?")
        for sentence in SENTENCE.findall(words)
    ):
        heard = replace(heard, gst="included", delivery="included")
        asked = asked | {"gst", "delivery"}
    if ONLY_YES.fullmatch(words):
        # "Is it with GST and delivery?" "Haan." Both are in the price then. The model once saved
        # that both cost extra. The repeat at the end names them, so a wrong one is still found.
        heard = replace(
            heard,
            gst="included" if "gst" in asked else heard.gst,
            delivery="included" if "delivery" in asked else heard.delivery,
        )
    # "Can you take it today?" and "if you take it now" only close the deal.
    told = "".join(one for one in SENTENCE.findall(words) if not one.rstrip().endswith("?"))
    if PICK_IT_UP.search(told) and not _delivery_included(told):
        heard = replace(heard, delivery="none", delivery_paise=None, delivery_percent=None)
        asked = asked | {"delivery"}
    no_gst = any(
        NO_GST.search(clause) and not NOT_ON_TOP.search(clause)
        for clause in re.split(r"[,.।!?]", words)
    )
    if no_gst:
        heard = replace(heard, gst="none", gst_percent=None, bill=False)
        asked = asked | {"gst", "bill"}
    elif ONLY_A_SLIP.search(words) and not SLIP_NOT_ONLY.search(words):
        heard = replace(heard, bill=False)
        about_tax = re.search(TOPICS["gst"], GST_BILL.sub("bill", words), re.IGNORECASE)
        if not about_tax and ("gst" in asked or heard.gst == "extra"):
            # "Slip milegi" as the answer to "is it with GST?": this shop takes no GST.
            # "No GST bill" does not ask for GST on top either. That was once added.
            heard = replace(heard, gst="none" if "gst" in asked else None, gst_percent=None)
        asked = asked | {"bill"}
    if "delivery" in named and "gst" not in named and heard.gst == "included":
        if not SAYS_BOTH.search(words) and not ALL_INCLUDED.search(words):
            asked = asked - {"gst"}
    gst_extra, rate = _gst_on_top(words)
    if heard.gst in (None, "included") and gst_extra:
        heard = replace(heard, gst="extra", gst_percent=rate)
    if heard.gst is None and PLUS_GST.search(words):
        # "GST alag se nahi" says that it is in the price.
        heard = replace(heard, gst="included" if NOTHING_ON_TOP.search(words) else "extra")
    # "The bill is with GST. No, no." has its "no" in another sentence.
    about_gst = " ".join(
        one for one in SENTENCE.findall(words) if re.search(TOPICS["gst"], one, re.IGNORECASE)
    )
    on_top_of_it = SAYS_EXTRA.search(about_gst or words) or ADDED.search(words)
    if heard.gst == "extra" and not gst_extra and not on_top_of_it:
        heard = replace(heard, gst=None, gst_percent=None)
    costs = ", ".join(part for part in PARTS_OF_ANSWER.split(words) if not NO_COST.search(part))
    on_top, share = _delivery_on_top(costs)
    if on_top:
        # "Delivery का खर्च price के ऊपर 3% लगेगा", also if the agent did not send it.
        heard = replace(heard, delivery="extra", delivery_percent=share or heard.delivery_percent)
    elif share_said := DELIVERY_SHARE.search(costs):
        heard = replace(heard, delivery="extra", delivery_percent=float(share_said[1]))
    if (months := _warranty_said(words, "warranty" in asked)) and (
        heard.warranty_months not in months
    ):
        # "6 months" was once saved as 12.
        heard = replace(heard, warranty_months=min(months))
    if added := charges(words):
        # "590 plus 600 tempo", also if the agent did not send the tempo.
        heard = replace(heard, delivery="extra", delivery_paise=round(added[0] * 100))
        asked = asked | {"delivery"}

    plainly = _plainly_included(words)
    if heard.gst is None and "gst" in plainly and not gst_extra:
        heard = replace(heard, gst="included")
    if heard.delivery is None and "delivery" in plainly and not on_top:
        heard = replace(heard, delivery="included")

    if apart := gst_apart(with_rupees(words)):
        heard = replace(heard, gst="extra", gst_percent=apart[1])
        asked = asked | {"gst"}
    if heard.bill is None and SAYS_BILL.search(told) and not ONLY_IF.search(told):
        heard = replace(heard, bill=True)

    def about(topic: str) -> bool:
        return topic in asked or bool(re.search(TOPICS[topic], words, re.IGNORECASE))

    def named(number: float | None) -> bool:
        return number is not None and f"{number:g}" in words.replace(",", "")

    if heard.gst_percent is not None and not apart and not named(heard.gst_percent):
        heard = replace(heard, gst_percent=None)
    if heard.delivery_percent is not None and not named(heard.delivery_percent):
        heard = replace(heard, delivery_percent=None)
    if heard.delivery_paise is not None and not named(heard.delivery_paise / 100):
        heard = replace(heard, delivery_paise=None)
    if not about("gst"):
        heard = replace(heard, gst=None, gst_percent=None)
    if not about("bill"):
        heard = replace(heard, bill=None)
    if (
        heard.delivery == "included"
        and "delivery" not in asked
        and not ALL_INCLUDED.search(words)
        and not any(
            # "The price is with GST. Delivery by Saturday" says nothing about the delivery.
            SAYS_INCLUDED.search(clause) and re.search(TOPICS["delivery"], clause, re.IGNORECASE)
            for clause in re.split(r"[,.।!?]", words)
        )
    ):
        heard = replace(heard, delivery=None)
    if heard.delivery == "none" and not NOT_BROUGHT.search(words):
        heard = replace(heard, delivery=None)
    if not about("delivery"):
        heard = replace(heard, delivery=None, delivery_paise=None, delivery_percent=None)
    if not about("warranty"):
        heard = replace(heard, warranty_months=None)
    if not about("brand"):
        heard = replace(heard, brand=None)
    return heard


def load_needs(db: sqlite3.Connection, task_id: str) -> Needs:
    row = db.execute("SELECT needs FROM tasks WHERE id = ?", (task_id,)).fetchone()
    return Needs(**json.loads(row["needs"]))


def load_terms(db: sqlite3.Connection, conversation_id: str) -> Terms:
    row = db.execute(
        "SELECT terms FROM offer_terms WHERE conversation_id = ?", (conversation_id,)
    ).fetchone()
    return Terms(**json.loads(row["terms"])) if row else Terms()


def add_terms(db: sqlite3.Connection, conversation_id: str, heard: Terms) -> Terms:
    """What a shop says later counts more than what it said before."""
    new = {name: value for name, value in asdict(heard).items() if value is not None}
    terms = replace(load_terms(db, conversation_id), **new)
    if new:
        db.execute(
            "INSERT OR REPLACE INTO offer_terms VALUES (?, ?)",
            (conversation_id, json.dumps(asdict(terms), ensure_ascii=False)),
        )
    return terms


def questions(terms: Terms, needs: Needs, goods: bool) -> dict[str, str]:
    """What is still unknown and matters, by topic. The most important comes first."""
    asks = {}
    if terms.gst is None:
        asks["gst"] = "if the price is with GST"
    if goods and (terms.delivery is None or terms.delivery_cost_is_open):
        asks["delivery"] = (
            "how much the delivery costs"
            if terms.delivery == "extra"
            else "if delivery is included"
        )
    if needs.bill and terms.bill is None:
        asks["bill"] = "if they give a GST bill"
    # A tester could compare repair offers only by reading every talk for the warranty.
    wanted = not goods or needs.warranty_months or needs.asks_warranty
    if wanted and terms.warranty_months is None:
        asks["warranty"] = f"how long the warranty {'' if goods else 'on the work '}is"
    if needs.brand and terms.brand is None:
        asks["brand"] = "which brand it is"
    return asks
