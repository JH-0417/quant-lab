from __future__ import annotations

from decimal import Decimal, ROUND_DOWN


def to_decimal(value: object, default: str = "0") -> Decimal:
    if value is None or value == "":
        return Decimal(default)
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value).replace(",", ""))


def dec_str(value: Decimal | str | int, places: int | None = None) -> str:
    number = to_decimal(value)
    if places is not None:
        quant = Decimal("1") if places == 0 else Decimal("0." + "0" * (places - 1) + "1")
        number = number.quantize(quant, rounding=ROUND_DOWN)
    return format(number, "f")


def infer_market(symbol: str) -> str:
    return "KR" if symbol.isdigit() else "US"


def infer_currency(symbol: str) -> str:
    return "KRW" if infer_market(symbol) == "KR" else "USD"


def limit_price_str(symbol: str, price: Decimal | str) -> str:
    number = to_decimal(price)
    if infer_market(symbol) == "KR":
        return dec_str(number, places=0)
    if number < 1:
        return dec_str(number, places=4)
    return dec_str(number, places=2)
