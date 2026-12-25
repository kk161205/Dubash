"""Money is whole paise in integers. Floats are never used."""

from decimal import Decimal, InvalidOperation

MAX_PAISE = 10**12


def rupees_to_paise(value: object) -> int | None:
    """Read a rupee amount such as 680, "680.50" or "₹1,200".

    Returns None when it is not a clear positive amount in whole paise.
    """
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip().removeprefix("₹").removeprefix("Rs.").replace(",", "").strip()
    try:
        paise = Decimal(text) * 100
    except InvalidOperation:
        return None
    if not paise.is_finite() or not 0 < paise <= MAX_PAISE or paise != paise.to_integral_value():
        return None
    return int(paise)


def format_rupees(paise: int) -> str:
    """70000 becomes "700" and 68050 becomes "680.50"."""
    rupees, rest = divmod(paise, 100)
    return f"{rupees}.{rest:02d}" if rest else str(rupees)
