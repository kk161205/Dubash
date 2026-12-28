import unicodedata

import pytest

from dubash.desk.prices import with_rupees
from dubash.numbers import UNITS, with_digits


@pytest.mark.parametrize(
    ("said", "written"),
    [
        ("साढ़े छह सौ रुपये प्रति piece", "650 रुपये प्रति piece"),
        ("सात सौ बीस रुपये, पचास chairs", "720 रुपये, पचास chairs"),
        ("पौने सात सौ", "675"),
        ("डेढ़ सौ", "150"),
        ("छत्तीस हज़ार", "36000"),
        ("36 हजार", "36000"),
        ("six hundred and fifty rupees", "650 rupees"),
        ("Two thousand five hundred.", "2500."),
        # Two amounts at once are unclear, so they stay.
        ("कोई छह सात सौ", "कोई छह सात सौ"),
        ("fifty chairs by the first", "fifty chairs by the first"),
        ("₹720 है", "₹720 है"),
    ],
)
def test_amounts_in_words(said, written):
    assert with_digits(said) == written


def test_every_hindi_number_up_to_99_is_known():
    hindi = {value for word, value in UNITS.items() if not word.isascii()}
    assert hindi == set(range(1, 100))


@pytest.mark.parametrize(
    ("said", "written"),
    [
        ("ஒரு நாற்காலிக்கு ஏழுநூறு", "ஒரு நாற்காலிக்கு ₹700"),
        ("எழுநூற்றைம்பது ரூபாய்", "₹750"),
        ("நூற்றி இருபத்தி ஐந்து", "₹125"),
        ("முந்நூற்று நாற்பத்தைந்து", "₹345"),
        ("எண்ணூற்றுப் பத்து ரூபாய்", "₹810"),
        ("தொள்ளாயிரத்து தொண்ணூற்றொன்பது", "₹999"),
        ("நூத்தி அம்பது", "₹150"),
        ("இரண்டாயிரத்து ஐநூறு", "₹2500"),
        ("எழுநூற்றுக்கு வேண்டும்", "₹700க்கு வேண்டும்"),
        ("எழுநூறு ஒரு நாற்காலிக்கு", "₹700 ஒரு நாற்காலிக்கு"),
        ("எழுபத்தைந்து ரூபாய்", "₹75"),
        ("ఏడు వందలు", "₹700"),
        ("ఏడువందలయాభై రూపాయలు", "₹750"),
        ("నూట ఇరవై ఐదు", "₹125"),
        ("ఐదొందలు", "₹500"),
        ("ఒక్కోటి మూడు వందలు", "ఒక్కోటి ₹300"),
        ("సాతశో", "సాతశో"),
        ("সাতশো পঞ্চাশ", "₹750"),
        ("সাড়ে সাতশো টাকা", "₹750"),
        ("দেড়শো টাকা", "₹150"),
        ("ন'শো নিরানব্বই", "₹999"),
        ("পাঁচ হাজার টাকা", "₹5000"),
        ("সাতশোর মধ্যে", "₹700র মধ্যে"),
        ("పన్నెండు వందలు", "₹1200"),
        ("పదిహేను వందల యాభై", "₹1550"),
        ("বারোশো", "₹1200"),
        ("পঁচিশশো টাকা", "₹2500"),
        ("৭৫০ টাকা", "₹750"),
        # Counts are not prices, and two amounts at once are unclear.
        ("ஐநூறு கிலோ அரிசி", "500 கிலோ அரிசி"),
        ("ఐదు వందల కిలోలు", "500 కిలోలు"),
        ("একশোটা চেয়ার", "100টা চেয়ার"),
        ("পঞ্চাশটা চেয়ার", "পঞ্চাশটা চেয়ার"),
        ("ஆறு ஏழு நூறு", "ஆறு ஏழு நூறு"),
        ("ఆరు ఏడు వందలు", "ఆరు ఏడు వందలు"),
        ("ছয় সাতশো", "ছয় সাতশো"),
        ("ஏழு லட்சம்", "ஏழு லட்சம்"),
    ],
)
def test_prices_in_tamil_telugu_and_bengali_words(said, written):
    assert with_rupees(unicodedata.normalize("NFC", said)) == unicodedata.normalize("NFC", written)


TELUGU = """ఒకటి రెండు మూడు నాలుగు ఐదు ఆరు ఏడు ఎనిమిది తొమ్మిది పది పదకొండు పన్నెండు పదమూడు
పద్నాలుగు పదిహేను పదహారు పదిహేడు పద్దెనిమిది పందొమ్మిది""".split()
TELUGU_TENS = "ఇరవై ముప్పై నలభై యాభై అరవై డెబ్బై ఎనభై తొంభై".split()


def in_telugu(number: int) -> str:
    if number >= 100:
        rest = number % 100
        words = "నూట" if number < 200 else f"{TELUGU[number // 100 - 1]} వందల"
        return f"{words} {in_telugu(rest)}" if rest else f"{words.removesuffix('ల')}లు"
    if number >= 20:
        unit = number % 10
        return TELUGU_TENS[number // 10 - 2] + (f" {TELUGU[unit - 1]}" if unit else "")
    return TELUGU[number - 1]


def test_every_telugu_number_up_to_999():
    for number in range(1, 1000):
        if number == 100:
            continue
        assert with_rupees(f"{in_telugu(number)} రూపాయలు") == f"₹{number}"
