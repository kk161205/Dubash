"""Prices the way practice suppliers say them: "seven sixty", or "साढ़े सात सौ"."""

from ..numbers import _ENGLISH, _HINDI, _TENS


def in_hindi_words(number: int) -> str:
    """The way a shopkeeper says it: 750 is "साढ़े सात सौ", and 1250 "साढ़े बारह सौ"."""
    names = [words.split(",")[0].strip() for words in _HINDI.split("|")]
    if not 0 < number < 10_000:
        return str(number)
    if number < 100:
        return names[number - 1]
    special = {150: "डेढ़ सौ", 250: "ढाई सौ", 1500: "डेढ़ हज़ार", 2500: "ढाई हज़ार"}
    if number in special:
        return special[number]
    hundreds, rest = divmod(number, 100)
    if rest == 50 and hundreds < 20 and hundreds != 10:
        return f"साढ़े {names[hundreds - 1]} सौ"
    if number > 3000 and number % 1000 == 500:
        return f"साढ़े {names[number // 1000 - 1]} हज़ार"
    parts = []
    if hundreds >= 10 and (hundreds % 10 == 0 or hundreds > 19):
        parts.append(f"{names[hundreds // 10 - 1]} हज़ार")
        hundreds %= 10
    if hundreds:
        parts.append(f"{names[hundreds - 1]} सौ")
    if rest:
        parts.append(names[rest - 1])
    return " ".join(parts)


def in_english_words(number: int) -> str:
    """ "Seven sixty" for 760, as people say prices."""
    ones, tens = _ENGLISH.split(), ["", "", *_TENS.split()]

    def small(value: int) -> str:
        if value < 20:
            return ones[value - 1]
        return tens[value // 10] + (f" {ones[value % 10 - 1]}" if value % 10 else "")

    hundreds, rest = divmod(number, 100)
    if not 100 <= number < 10_000 or 0 < rest < 20:
        return str(number)
    if not rest and hundreds % 10 == 0:
        return f"{small(hundreds // 10)} thousand"
    return f"{small(hundreds)} {small(rest) if rest else 'hundred'}"
