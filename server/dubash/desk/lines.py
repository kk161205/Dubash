"""The desk's next move as a whole sentence, in Hindi and English.

In a text talk, Dubash says its own short reaction and then one of these. So the price that it names
always comes from code, and each exchange needs one request to the model less.
"""

from datetime import date

from ..clock import spoken_date
from ..money import format_rupees
from .jobs import Job, Reason
from .terms import USUAL_GST, Terms

HINDI_MONTHS = dict(
    zip(
        range(1, 13),
        "जनवरी फ़रवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर".split(),
        strict=True,
    )
)

# How the price is asked for. The numbers of earlier requests choose one, so it does not repeat.
LOWER_ENGLISH = (
    "could you do {price} rupees{each}?",
    "would {price} rupees{each} be possible?",
    "can we make it {price} rupees{each}?",
)
LOWER_HINDI = (
    "{price} रुपये में हो पाएगा?",
    "{price} रुपये तक आ पाएँगे?",
    "क्या {price} रुपये लग सकते हैं?",
)
# The first request names no price, so that they can come down further than Dubash would have asked.
OPEN_ENGLISH = "what better price could you do?"
OPEN_HINDI = "कुछ कम करके क्या भाव दे पाएँगे?"
RIVAL_ENGLISH = (
    "I do have another offer at {price} rupees{each}{terms}. Could you do better than that?"
)


def day_in_hindi(day: date) -> str:
    return f"{day.day} {HINDI_MONTHS[day.month]}"


def _starts(text: str) -> str:
    return text[:1].upper() + text[1:]


def _each(job: Job, count: int) -> str:
    """ "2,800 rupees each" sounds odd if only one is needed."""
    if job.unit:
        return f" for each {job.unit.one}"
    return " for the whole job" if not job.buys else " each" if count > 1 else ""


def lower(
    price: int, reason: Reason | None, asked: int, job: Job, count: int = 2
) -> tuple[str, str]:
    amount, each = format_rupees(price), _each(job, count)
    english = LOWER_ENGLISH[asked % 3].format(price=amount, each=each)
    hindi = LOWER_HINDI[asked % 3].format(price=amount)
    return (
        _starts(f"{reason.english}, {english}" if reason else english),
        f"{reason.hindi} {hindi}" if reason else f"जी, {hindi}",
    )


def open_request(reason: Reason | None) -> tuple[str, str]:
    return (
        _starts(f"{reason.english}, {OPEN_ENGLISH}" if reason else OPEN_ENGLISH),
        f"{reason.hindi} {OPEN_HINDI}" if reason else f"जी, {OPEN_HINDI}",
    )


def rival_terms(theirs: Terms, yours: Terms) -> tuple[str, str]:
    """What the other offer includes, if it differs. A price alone would then mislead."""
    if (theirs.gst, theirs.delivery) == (yours.gst, yours.delivery):
        return "", ""
    parts = (("GST", "जीएसटी", theirs.gst), ("delivery", "डिलीवरी", theirs.delivery))
    english, hindi = [], []
    for how, in_english, in_hindi in (
        ("included", "with {}", "{} के साथ"),
        ("extra", "with {} on top", "{} अलग से"),
    ):
        if any(value == how for *_, value in parts):
            english.append(in_english.format(" and ".join(p[0] for p in parts if p[2] == how)))
            hindi.append(in_hindi.format(" और ".join(p[1] for p in parts if p[2] == how)))
    return "".join(f", {one}" for one in english), "".join(f", {one}" for one in hindi)


def last_price(reason: Reason | None, job: Job) -> str:
    what = "order" if job.buys else "job"
    english = f"what is your very last price for this {what}?"
    return _starts(f"{reason.english}, {english}" if reason else english)


def rival(price: int, job: Job, count: int = 2, terms: str = "") -> str:
    return RIVAL_ENGLISH.format(price=format_rupees(price), each=_each(job, count), terms=terms)


def missing(
    price: bool, count: int | None, day: bool, job: Job, pick_up: bool = False
) -> tuple[str, str]:
    """`count` is the number of pieces to ask about, or None."""
    english, hindi = [], []
    if price:
        english.append(
            f"what would one {job.unit.one if job.unit else 'piece'} cost"
            if job.buys
            else "what would the whole job cost"
        )
        one = f"एक {job.unit.hindi}" if job.unit else "एक"
        hindi.append(f"{one} का क्या दाम होगा" if job.buys else "पूरे काम का कितना लगेगा")
    if count:
        english.append(f"could you supply all {job.count(count)[0]}")
        hindi.append(f"पूरे {job.count(count)[1]} मिल जाएँगे")
    if day and pick_up:
        english.append("which date can it be picked up")
        hindi.append("सामान किस तारीख़ को उठा सकते हैं")
    elif day:
        english.append("which date would you deliver" if job.buys else "which day could you come")
        hindi.append("डिलीवरी किस तारीख़ को हो जाएगी" if job.buys else "आप किस दिन आ पाएँगे")
    return _starts(f"{', and '.join(english)}?"), f"जी, {', और '.join(hindi)}?"


def terms_wanted(count: int, day: date, job: Job) -> tuple[str, str]:
    if job.buys:
        return (
            f"Could you supply all {job.count(count)[0]} by {spoken_date(day)}, or earlier?",
            f"जी, क्या पूरे {job.count(count)[1]} {day_in_hindi(day)} तक या उससे पहले मिल सकते हैं?",
        )
    return (
        f"Could you come by {spoken_date(day)}, or earlier?",
        f"जी, क्या आप {day_in_hindi(day)} तक या उससे पहले आ सकते हैं?",
    )


def fewer_wanted(count: int, job: Job) -> tuple[str, str]:
    """They sell only larger orders."""
    return (
        f"The order is for {job.count(count)[0]} only. Could you sell just {count}?",
        f"जी, ऑर्डर सिर्फ़ {job.count(count)[1]} का है। क्या आप इतने ही दे पाएँगे?",
    )


def repeat(
    order: str, price: int, count: int, day: date, terms: Terms, job: Job
) -> tuple[str, str]:
    """`order` is the English repeat, as the desk has always written it."""
    amount = format_rupees(price)
    ready = "उठाने के लिए तैयार" if terms.delivery == "none" else "डिलीवरी"
    one, all_of_it = (
        (f"एक {job.unit.hindi}", job.count(count)[1]) if job.unit else ("एक", str(count))
    )
    parts = (
        [f"{amount} रुपये", "एक पीस का ऑर्डर", f"{day_in_hindi(day)} तक {ready}"]
        if job.buys and count == 1 and not job.unit
        else [
            f"{one} का {amount} रुपये",
            f"पूरे {all_of_it} का ऑर्डर",
            f"{day_in_hindi(day)} तक {ready}",
        ]
        if job.buys
        else [f"पूरे काम के {amount} रुपये", f"{day_in_hindi(day)} को आना"]
    )
    if "with installation" in order:
        parts.append("लगाने के साथ")
    parts += terms_in_hindi(terms)
    return (
        f"Just to confirm: {order}. Is that right?",
        f"जी, एक बार पक्का कर लूँ: {', '.join(parts)}। यह सही है?",
    )


def terms_in_hindi(terms: Terms) -> list[str]:
    parts = []
    if terms.gst:
        parts.append(
            "जीएसटी के साथ"
            if terms.gst == "included"
            else "बिना जीएसटी"
            if terms.gst == "none"
            else f"{terms.gst_percent or USUAL_GST:g}% जीएसटी अलग से"
        )
    # "By 1 January, delivery" already says that they deliver.
    if terms.delivery == "included":
        parts.append("डिलीवरी इसी दाम में")
    elif terms.delivery == "none":
        parts.append("डिलीवरी के बिना")
    elif terms.delivery == "extra":
        cost = (
            f"{format_rupees(terms.delivery_paise)} रुपये"
            if terms.delivery_paise
            else f"{terms.delivery_percent:g}%"
            if terms.delivery_percent
            else "कुछ"
        )
        parts.append(f"डिलीवरी के {cost} अलग से")
    if terms.bill is not None:
        parts.append("जीएसटी बिल के साथ" if terms.bill else "जीएसटी बिल के बिना")
    if terms.warranty_months == 1:
        parts.append("वारंटी के साथ")
    elif terms.warranty_months:
        parts.append(f"{terms.warranty_months} महीने की वारंटी")
    if condition := terms.condition(hindi=True):
        parts.append(condition)
    return parts
