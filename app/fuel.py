"""Abastecimento: lê litros, preço por litro e km de uma frase e calcula o consumo (km/l).

  gasolina 200 35L km 45200
  etanol 40 litros a 3,99 o litro      -> o total é calculado
  gasolina 200 5,79/l                  -> os litros são calculados

Tudo em inteiros: ml (mililitros), price (milésimos de real por litro), km.
"""
import re
from dataclasses import dataclass
from decimal import Decimal

from .money import format_brl
from .textutil import norm

FUEL_WORDS = {"gasolina", "etanol", "diesel", "combustivel", "combustiveis", "abastecimento",
              "abasteci", "abastecer", "posto"}

_PRICE_RE = re.compile(
    r"(?<![\w,.])(?:a\s+)?(?:r\$\s*)?(\d{1,2}[.,]\d{1,3})\s*(?:/\s*l(?:itro)?|(?:o|por)\s+litro)(?!\w)", re.I)
_LITERS_RE = re.compile(r"(?<![\w,.])(\d{1,3}(?:[.,]\d{1,3})?)\s*(?:l|lts?|litros?)(?!\w)", re.I)
_KM_NUMBER = r"(\d{1,3}(?:\.\d{3})+|\d{3,7})"
_KM_RES = (
    re.compile(rf"(?<!\w)(?:km|quilometragem|h?od[oô]metro)\s*:?\s*{_KM_NUMBER}(?![\d,]|\.\d)", re.I),
    re.compile(rf"(?<![\w,.]){_KM_NUMBER}\s*(?:km|quil[oô]metros?)(?!\w)", re.I),
)

MIN_PRICE, MAX_PRICE = 1_000, 20_000   # R$ 1 a R$ 20 por litro: fora disso, algo foi lido errado
MAX_ML = 500_000


@dataclass
class Fuel:
    ml: int | None = None
    km: int | None = None
    price: int | None = None

    def __bool__(self) -> bool:
        return any(v is not None for v in (self.ml, self.km, self.price))


def _milli(raw: str) -> int:
    return int((Decimal(raw.replace(",", ".")) * 1000).to_integral_value())


def is_fuel(text: str) -> bool:
    words = set(re.findall(r"[a-z0-9]+", norm(text)))
    return bool(words & FUEL_WORDS) or ("alcool" in words and "gel" not in words)


def extract_fuel(text: str, force: bool = False) -> tuple[Fuel, str]:
    """(dados do abastecimento, texto sem eles). Sem cara de combustível, devolve o texto intacto:
    'leite 2L 12,90' e 'uber 15 km 23,90' continuam gastos comuns."""
    fuel, rest = Fuel(), text
    m = _PRICE_RE.search(rest)
    if m:
        fuel.price = _milli(m.group(1))
        rest = rest[:m.start()] + " " + rest[m.end():]
    # "200 km 45200" e "45200 km 200 reais" casam dos dois jeitos: o odômetro é o maior número
    found = [m for m in (r.search(rest) for r in _KM_RES) if m]
    if found:
        m = max(found, key=lambda x: int(x.group(1).replace(".", "")))
        fuel.km = int(m.group(1).replace(".", ""))
        rest = rest[:m.start()] + " " + rest[m.end():]
    m = _LITERS_RE.search(rest)
    if m:
        fuel.ml = _milli(m.group(1)) or None
        rest = rest[:m.start()] + " " + rest[m.end():]
    if force or is_fuel(text) or (fuel.ml and fuel.km):
        return fuel, rest
    return Fuel(), text


def total_cents(fuel: Fuel) -> int | None:
    return round(fuel.ml * fuel.price / 10_000) if fuel.ml and fuel.price else None


def complete(fuel: Fuel, cents: int) -> str | None:
    """Calcula os litros pelo preço e descarta litros impossíveis. Devolve um aviso, se houver."""
    if fuel.ml is None and fuel.price:
        fuel.ml = round(cents * 10_000 / fuel.price)
    if fuel.ml is None:
        return None
    price = round(cents * 10_000 / fuel.ml)
    if fuel.ml > MAX_ML or not MIN_PRICE <= price <= MAX_PRICE:
        fuel.ml = None
        return "⚠️ Ignorei os litros: a conta não bate com o valor. Confira os números."
    return None


# ---- exibição
def format_liters(ml: int | None) -> str:
    return "—" if ml is None else f"{ml / 1000:.2f}".replace(".", ",") + " L"


def format_km(km: int | None) -> str:
    return "—" if km is None else f"{km:,}".replace(",", ".") + " km"


def describe(ml: int | None, km: int | None, cents: int) -> str:
    parts = []
    if ml:
        parts += [format_liters(ml), f"R$ {cents * 10 / ml:.2f}/L".replace(".", ",")]
    if km is not None:
        parts.append(format_km(km))
    return "⛽ " + " · ".join(parts)


# ---- consumo
def consumption(rows, index: int) -> tuple[int, int] | None:
    """(km rodados, ml gastos) desde o último abastecimento com km. rows em ordem de data.

    Considera tanque cheio a cada registro com km. Abastecimentos sem km no meio entram na
    soma dos litros. None = falta dado para calcular.
    """
    current = rows[index]
    if current["km"] is None or not current["ml"]:
        return None
    ml = current["ml"]
    for row in reversed(rows[:index]):
        if row["km"] is not None:
            return current["km"] - row["km"], ml
        if not row["ml"]:
            return None
        ml += row["ml"]
    return None


def format_consumption(km: int, ml: int) -> str:
    return f"{km * 1000 / ml:.1f} km/l".replace(".", ",")


def report_lines(db, chat_id, expense_id) -> list[str]:
    """Linhas de abastecimento mostradas depois de registrar ou alterar um gasto."""
    rows = db.fuel_rows(chat_id)
    index = next((i for i, r in enumerate(rows) if r["id"] == expense_id), None)
    if index is None:
        return []
    row = rows[index]
    out = [describe(row["ml"], row["km"], row["cents"])]
    used = consumption(rows, index)
    if used and used[0] > 0:
        out.append(f"🚗 {format_consumption(*used)} ({format_km(used[0])} desde o último com km)")
    elif used:
        out.append("⚠️ O km não é maior que o do abastecimento anterior. "
                   f"Para corrigir: alterar {expense_id} km 45200")
    elif row["km"] is None:
        out.append(f"ℹ️ Para calcular o consumo, informe o km: alterar {expense_id} km 45200")
    return out


def history(db, chat_id, n: int = 10) -> str:
    from .reports import from_utc_str

    rows = db.fuel_rows(chat_id)
    if not rows:
        return "Nenhum abastecimento com litros ou km. Ex: gasolina 200 35L km 45200"
    lines, km_sum, ml_sum = [], 0, 0
    for i, r in enumerate(rows):
        used = consumption(rows, i)
        text = f"#{r['id']} · {from_utc_str(r['ts_utc']):%d/%m} · {format_brl(r['cents'])}"
        text += "\n   " + describe(r["ml"], r["km"], r["cents"])[2:]
        if used and used[0] > 0:
            km_sum, ml_sum = km_sum + used[0], ml_sum + used[1]
            text += f" · {format_consumption(*used)}"
        lines.append(text)
    out = [f"⛽ Últimos {min(n, len(rows))} abastecimentos:"] + lines[-n:][::-1]
    if ml_sum:
        out.append(f"\nMédia geral: {format_consumption(km_sum, ml_sum)} em {format_km(km_sum)}")
    out.append("\nO consumo supõe tanque cheio e um carro só.")
    return "\n".join(out)
