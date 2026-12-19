from decimal import Decimal

UNIT_LABELS: dict[str, str] = {
    "g": "г",
    "ml": "мл",
    "pcs": "шт",
}


def format_qty(value: Decimal | int | float | str | None) -> str:
    """Форматирует число без научной записи (1E+3 -> 1000) и лишних нулей."""
    if value is None:
        return ""
    dec = value if isinstance(value, Decimal) else Decimal(str(value))
    if dec == 0:
        return "0"
    rendered = format(dec, "f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    return rendered


def format_unit(unit: str) -> str:
    """Возвращает русскую подпись единицы измерения."""
    return UNIT_LABELS.get(unit, unit)
