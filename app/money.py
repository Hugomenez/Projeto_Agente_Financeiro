"""Valores em reais: leitura de texto livre e formatação. Tudo em centavos (int)."""
import re
from decimal import Decimal

AMOUNT_RE = re.compile(
    r"(?<![\w,.:/#])(?:r\$\s*)?"
    r"(\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d+(?:[.,]\d{1,2})?)"
    r"(?!\w|[.,]\d)",
    re.IGNORECASE,
)
_DECIMAL_TAIL = re.compile(r"[.,]\d{1,2}$")
_THOUSANDS = re.compile(r"\d{1,3}(\.\d{3})+")


def to_cents(raw: str) -> int:
    s = raw.lower().replace("r$", "").strip()
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif _THOUSANDS.fullmatch(s):
        s = s.replace(".", "")
    return int((Decimal(s) * 100).to_integral_value())


def find_amount(text: str):
    """Acha o valor no texto. Retorna (centavos, (inicio, fim)) ou None.

    Prefere números com centavos ('uber 99 23,90' -> 23,90); senão, o último.
    """
    matches = list(AMOUNT_RE.finditer(text))
    if not matches:
        return None
    with_decimals = [m for m in matches if _DECIMAL_TAIL.search(m.group(1))]
    chosen = with_decimals[-1] if with_decimals else matches[-1]
    return to_cents(chosen.group(1)), chosen.span()


def format_brl(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    reais, c = divmod(abs(cents), 100)
    return f"{sign}R$ {reais:,}".replace(",", ".") + f",{c:02d}"
