"""Slovak number, amount and date formats."""

from datetime import date, datetime
from decimal import Decimal


def money(value: Decimal | None) -> str:
    return "neuvedená" if value is None else f"{value:,.2f}".replace(",", " ").replace(".", ",") + " €"


def short_money(value: Decimal) -> str:
    """Rounded amount for charts and headlines, never broken into two lines."""
    if abs(value) >= 999_500:
        return f"{value / 1_000_000:,.1f}".replace(",", " ").replace(".", ",") + "\u00a0mil.\u00a0€"
    if abs(value) >= 1000:
        return f"{value / 1000:.0f}\u00a0tis.\u00a0€"
    return f"{value:.0f}\u00a0€"


def change(value: Decimal) -> str:
    return ("+" if value > 0 else "−" if value < 0 else "") + short_money(abs(value))


def number(value: int) -> str:
    return f"{value:,}".replace(",", " ")


def day(value: date | str | None) -> str:
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    return f"{value.day}. {value.month}. {value.year}" if value else "neuvedený"


def plural(n: int, one: str, few: str, many: str) -> str:
    return f"{number(n)} {one if n == 1 else few if 2 <= n <= 4 else many}"
