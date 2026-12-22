import re
from decimal import Decimal, InvalidOperation

_CLEAN_RE = re.compile(r"[^0-9,.\-+]")


def parse_decimal(raw: str | None) -> Decimal | None:
    """Разбирает пользовательский ввод: '1 234,56', '$1,234.56', '0.5'."""
    if raw is None:
        return None

    text = raw.strip().replace(" ", " ").replace(" ", "")
    for symbol in ("₽", "$", "€", "%", "usdt", "USDT", "руб", "РУБ"):
        text = text.replace(symbol, "")

    text = _CLEAN_RE.sub("", text)
    if not text:
        return None

    sign = ""
    if text[0] in "+-":
        sign, text = text[0], text[1:]
    text = re.sub(r"[-+]", "", text)
    # Убираем хвостовую пунктуацию: Steam отдаёт «2576,84 руб.», и точка
    # от сокращения не должна становиться десятичным разделителем.
    text = text.rstrip(".,")
    if not text:
        return None

    if "," in text and "." in text:
        decimal_sep = "," if text.rfind(",") > text.rfind(".") else "."
        thousand_sep = "." if decimal_sep == "," else ","
        text = text.replace(thousand_sep, "").replace(decimal_sep, ".")
    elif "," in text:
        text = text.replace(",", ".")

    if text.count(".") > 1:
        parts = text.split(".")
        if all(len(part) == 3 for part in parts[1:]):
            text = "".join(parts)
        else:
            head, tail = text.rsplit(".", 1)
            text = head.replace(".", "") + "." + tail

    try:
        value = Decimal(sign + text)
    except InvalidOperation:
        return None

    if not value.is_finite():
        return None
    return value


def validate_positive(value: Decimal | None, *, max_value: Decimal | None = None) -> bool:
    if value is None or value <= 0:
        return False
    if max_value is not None and value > max_value:
        return False
    return True


def clamp_text(value: str, limit: int) -> str:
    value = " ".join(value.split())
    if len(value) <= limit:
        return value
    return value[: max(0, limit - 1)].rstrip() + "…"
