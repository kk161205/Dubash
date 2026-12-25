import pytest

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
