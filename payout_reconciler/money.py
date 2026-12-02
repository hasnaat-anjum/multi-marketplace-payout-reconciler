"""Money helpers.

Every amount in this project is an INTEGER number of cents.  Floats are
never used for money math: parsing goes through ``decimal.Decimal`` and is
rounded half-up to the nearest cent, and all arithmetic is integer math.
This avoids the classic 0.1 + 0.2 floating point errors that silently
corrupt financial totals.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

_ONE_CENT = Decimal("1")


def to_cents(value) -> int:
    """Parse a money value given in dollars and return integer cents.

    Accepts strings such as ``"$1,234.56"``, ``"(12.34)"`` (accounting
    negative), plain numbers, and ``Decimal`` values.  ``None`` and empty
    strings parse as zero.  Raises ``ValueError`` on unparseable input.
    """
    if value is None:
        return 0
    if isinstance(value, Decimal):
        dec = value
    elif isinstance(value, bool):
        raise ValueError(f"Cannot parse money value: {value!r}")
    elif isinstance(value, int):
        dec = Decimal(value)
    elif isinstance(value, float):
        # Go through str() so 12.34 stays 12.34 instead of 12.339999...
        dec = Decimal(str(value))
    else:
        text = str(value).strip()
        if not text:
            return 0
        text = text.replace("$", "").replace("£", "").replace("€", "")
        text = text.replace(",", "").strip()
        negative = False
        if text.startswith("(") and text.endswith(")"):
            negative = True
            text = text[1:-1].strip()
        if text.startswith("-"):
            negative = True
            text = text[1:]
        elif text.startswith("+"):
            text = text[1:]
        if not text:
            return 0
        try:
            dec = Decimal(text)
        except InvalidOperation:
            raise ValueError(f"Cannot parse money value: {value!r}")
        if negative:
            dec = -dec
    # Dollars -> cents, rounded half-up (e.g. $10.005 -> 1001 cents).
    return int((dec * 100).quantize(_ONE_CENT, rounding=ROUND_HALF_UP))


def format_money(cents: int, symbol: str = "$") -> str:
    """Format integer cents as a money string, e.g. 123456 -> ``$1,234.56``."""
    if cents is None:
        cents = 0
    sign = "-" if cents < 0 else ""
    whole = abs(cents) // 100
    frac = abs(cents) % 100
    return f"{sign}{symbol}{whole:,}.{frac:02d}"


def cents_to_dollars(cents: int) -> str:
    """Format integer cents as a plain dollars string, e.g. 123456 -> "1234.56".

    Integer arithmetic only -- used for CSV exports so no float ever
    touches a money value, even for display.
    """
    if cents is None:
        cents = 0
    sign = "-" if cents < 0 else ""
    return f"{sign}{abs(cents) // 100}.{abs(cents) % 100:02d}"


def percentage_of(amount_cents: int, pct) -> int:
    """Return ``pct`` percent of ``amount_cents``, rounded half-up to a cent.

    ``pct`` is a percentage such as 13.25 (meaning 13.25%).  Uses Decimal so
    the result is exact, e.g. 13.25% of $85.00 is 1126 cents ($11.26).
    """
    result = (
        Decimal(amount_cents) * Decimal(str(pct)) / Decimal(100)
    ).quantize(_ONE_CENT, rounding=ROUND_HALF_UP)
    return int(result)


def parse_date(value):
    """Parse a date from common formats; returns a ``date`` or ``None``.

    Accepts ISO ``YYYY-MM-DD``, US ``MM/DD/YYYY``, ``YYYY/MM/DD`` and a few
    human formats.  Returns ``None`` for empty or unparseable input instead
    of raising, so one bad cell never crashes an import.
    """
    if value is None:
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    text = str(value).strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%Y/%m/%d", "%b %d, %Y", "%d %b %Y",
                "%d-%b-%Y", "%m-%d-%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text).date()
    except ValueError:
        return None


def days_between(start, end) -> int | None:
    """Whole days from ``start`` to ``end`` (date objects or ISO strings)."""
    start_d = parse_date(start)
    end_d = parse_date(end)
    if start_d is None or end_d is None:
        return None
    return (end_d - start_d).days
