"""Transforma uma frase solta em um gasto estruturado (sem IA, custo zero).

Exemplos aceitos:
  mercado 87,50 crédito nubank
  uber 99 23,90 débito inter ontem
  aluguel 1.500 pix
  pizza R$ 59,90 dinheiro 21:15
  farmácia 42 #saude
"""
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from .categories import canon_category, infer_category
from .config import TZ
from .money import find_amount
from .textutil import norm

PAY_WORDS = {
    "credito": "credito",
    "cred": "credito",
    "debito": "debito",
    "deb": "debito",
    "pix": "pix",
    "dinheiro": "dinheiro",
    "especie": "dinheiro",
    "boleto": "boleto",
}

BANKS = {
    "nubank": "Nubank", "nu": "Nubank", "inter": "Inter", "itau": "Itaú",
    "bradesco": "Bradesco", "santander": "Santander", "c6": "C6",
    "picpay": "PicPay", "caixa": "Caixa", "bb": "Banco do Brasil",
    "xp": "XP", "sicredi": "Sicredi", "sicoob": "Sicoob", "neon": "Neon",
    "next": "Next", "original": "Original", "btg": "BTG", "safra": "Safra",
    "mercadopago": "Mercado Pago", "pagbank": "PagBank", "pagseguro": "PagBank",
    "will": "Will Bank", "willbank": "Will Bank", "digio": "Digio", "pan": "Banco Pan",
    "bmg": "BMG", "agibank": "Agibank", "banrisul": "Banrisul", "c6bank": "C6",
}
# Bancos com nome de duas palavras viram uma só antes da leitura ("mercado pago" não é Mercado)
MULTIWORD_BANKS = re.compile(r"\bmercado\s+pago\b|\bwill\s+bank\b|\bc6\s+bank\b|\bbanco\s+inter\b"
                             r"|\bbanco\s+do\s+brasil\b|\bbanco\s+pan\b", re.I)
_MULTIWORD_TOKEN = {"mercado pago": "mercadopago", "will bank": "willbank", "c6 bank": "c6bank",
                    "banco inter": "inter", "banco do brasil": "bb", "banco pan": "pan"}

DROP_WORDS = {"reais", "real", "gastei", "paguei", "comprei", "cartao"}
EDGE_STOPWORDS = {"no", "na", "nos", "nas", "de", "do", "da", "com", "em", "pelo",
                  "pela", "por", "via", "a", "o", "e", "r$"}

TIME_RE = re.compile(r"(?<!\d)(?:as\s+|às\s+)?([01]?\d|2[0-3])[:h]([0-5]\d)(?!\d)", re.I)
DATE_RE = re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?(?![\d/])")
TAG_RE = re.compile(r"#(?!\d+\b)(\w+)")  # "#10" é número de registro, não categoria
INSTALLMENTS_RE = re.compile(
    r"(?<![\w,.])(?:em\s+)?(\d{1,3})\s*(?:x|vezes|parcelas?)(?!\w)", re.I
)
DUE_DAY_RE = re.compile(
    r"\b(?:todo\s+)?dia\s+(\d{1,2}|primeiro)(?:\s*[º°ª]|\s*o\b)?(?!\d)"
    r"(?:\s+de\s+(?:todo|cada)\s+m[eê]s)?",
    re.I,
)


# Valor de parcela x valor total ("notebook 329 por mês restando 20x" x "tv 3000 em 10x")
TOTAL_CUES = re.compile(r"\b(?:valor\s+)?total\b|(?<!\w)[aà]\s+vista\b|\bno\s+total\b", re.I)
PER_CUES = re.compile(
    r"(?:\b(?:por|ao|p/)\s*m[eê]s\b|/\s*m[eê]s\b|\bmensa(?:l|is)\b|\bcada\b"
    r"|\b(?:restando|restantes?|faltam|faltando|falta)\b"
    r"|\bparcelas?\s+(?:de\s+)?(?=(?:r\$\s*)?\d)"
    r"|\b\d{1,3}\s*x\s+de\b)",
    re.I,
)
CUE_WORDS = re.compile(
    r"\b(?:(?:valor\s+)?total|no\s+total|por\s+m[eê]s|ao\s+m[eê]s|p/\s*m[eê]s|mensal|mensais|cada"
    r"|restando|restantes?|faltam|faltando|falta|ainda|parcelas?)\b|(?<!\w)[aà]\s+vista\b|/\s*m[eê]s\b",
    re.I,
)


def installment_value_kind(text: str) -> tuple[str, str]:
    """('parcela' | 'total', texto sem as palavras-pista). Sem pista nenhuma: 'total'."""
    kind = "total" if TOTAL_CUES.search(text) or not PER_CUES.search(text) else "parcela"
    return kind, CUE_WORDS.sub(" ", text)


def extract_installments(text: str) -> tuple[int | None, str]:
    """'tv 3000 10x' -> (10, 'tv 3000 '). Aceita 10x, 10 x, 10 vezes, 10 parcelas."""
    m = INSTALLMENTS_RE.search(text)
    if not m:
        return None, text
    return int(m.group(1)), text[: m.start()] + " " + text[m.end():]


def extract_due_day(text: str) -> tuple[int | None, str]:
    """'internet 99 dia 10' -> (10, 'internet 99 '). Aceita 'dia 1°', 'dia 1º', 'dia primeiro'."""
    m = DUE_DAY_RE.search(text)
    if not m:
        return None, text
    day = 1 if m.group(1).lower() == "primeiro" else int(m.group(1))
    if not 1 <= day <= 31:
        return None, text
    return day, text[: m.start()] + " " + text[m.end():]


@dataclass
class ParsedExpense:
    cents: int
    description: str
    category: str
    pay_type: str | None
    card: str | None
    when: datetime
    explicit_category: bool


def _extract_when(t: str, now: datetime) -> tuple[str, date | None, tuple[int, int] | None]:
    """Tira data/hora do texto. Retorna (texto, dia ou None, (hora, min) ou None)."""
    day: date | None = None
    hm: tuple[int, int] | None = None

    tm = TIME_RE.search(t)
    if tm:
        hm = (int(tm.group(1)), int(tm.group(2)))
        t = t[: tm.start()] + " " + t[tm.end():]

    for word, delta in (("anteontem", 2), ("ontem", 1), ("hoje", 0)):
        pat = re.compile(rf"\b{word}\b", re.I)
        if pat.search(t):
            day = now.date() - timedelta(days=delta)
            t = pat.sub(" ", t, count=1)
            break

    dm = DATE_RE.search(t)
    if dm:
        d, m = int(dm.group(1)), int(dm.group(2))
        y = int(dm.group(3)) if dm.group(3) else now.year
        if y < 100:
            y += 2000
        try:
            parsed = date(y, m, d)
            if not dm.group(3) and parsed > now.date() + timedelta(days=1):
                parsed = date(y - 1, m, d)
            day = parsed
            t = t[: dm.start()] + " " + t[dm.end():]
        except ValueError:
            pass

    return t, day, hm


@dataclass
class Parts:
    """Tudo o que foi achado no texto; None = não informado."""
    cents: int | None
    description: str | None
    tag: str | None
    pay_type: str | None
    card: str | None
    day: date | None
    hm: tuple[int, int] | None


def parse_parts(text: str, now: datetime, known_cards: dict[str, str] | None = None) -> Parts:
    """Lê o que houver no texto, sem exigir nada. Base do registro e da alteração."""
    t = MULTIWORD_BANKS.sub(lambda m: _MULTIWORD_TOKEN[" ".join(norm(m.group(0)).split())], text.strip())
    # "banco santander", "banco itaú"…: o "banco" não faz parte da descrição
    t = re.sub(r"\bbanco\s+(\w+)", lambda m: m.group(1) if norm(m.group(1)) in BANKS else m.group(0),
               t, flags=re.I)
    # "à vista" (pagamento de uma vez) não é descrição; "cartãode crédito", "decrédito" colados
    t = re.sub(r"(?<!\w)[aà]\s+vista\b", " ", t, flags=re.I)
    t = re.sub(r"\bcart[aã]o\s*d[eo]\b", " ", t, flags=re.I)
    t = re.sub(r"\bd[eo](?=(?:cr[eé]dito|d[eé]bito)\b)", " ", t, flags=re.I)
    known_cards = known_cards or {}

    tag = None
    tm = TAG_RE.search(t)
    if tm:
        tag = canon_category(tm.group(1))
        t = t[: tm.start()] + " " + t[tm.end():]

    t, day, hm = _extract_when(t, now)

    cents = None
    found = find_amount(t)
    if found:
        cents, (a, b) = found
        t = t[:a] + " " + t[b:]

    tokens = [tok for tok in t.split() if tok.strip(",.;:!?")]
    pay: str | None = None
    pay_idx: int | None = None
    card: str | None = None
    kept: list[tuple[int, str]] = []

    for i, tok in enumerate(tokens):
        n = norm(tok.strip(",.;:!?"))
        if n in PAY_WORDS and pay is None:
            pay, pay_idx = PAY_WORDS[n], i
        elif n in BANKS:
            card = BANKS[n]
        elif n in known_cards:
            card = known_cards[n]
        elif n in DROP_WORDS:
            continue
        else:
            kept.append((i, tok))

    # cartão desconhecido: palavra única logo após "crédito/débito"
    if pay in ("credito", "debito") and card is None and pay_idx is not None:
        after = [
            (i, tok) for i, tok in kept
            if i > pay_idx and norm(tok.strip(",.;:!?")) not in EDGE_STOPWORDS
        ]
        if len(after) == 1 and after[0][1].strip(",.;:!?").isalpha():
            card = after[0][1].strip(",.;:!?").title()
            kept = [(i, tok) for i, tok in kept if i != after[0][0]]

    words = [tok.strip(",;:!?") for _, tok in kept]
    while words and norm(words[0]) in EDGE_STOPWORDS:
        words.pop(0)
    while words and norm(words[-1]) in EDGE_STOPWORDS:
        words.pop()
    description = " ".join(words).strip(" .")
    description = (description[:1].upper() + description[1:]) if description else None
    return Parts(cents, description, tag, pay, card, day, hm)


def parse_expense(
    text: str,
    now: datetime,
    known_cards: dict[str, str] | None = None,
    learned: dict[str, str] | None = None,
) -> ParsedExpense | None:
    """Retorna None se não houver valor no texto.

    known_cards: {nome_normalizado: nome_exibição} de cartões já usados.
    learned: {palavra: categoria} aprendidas quando você usou #categoria.
    """
    p = parse_parts(text, now, known_cards)
    if not p.cents or p.cents <= 0:
        return None
    hour, minute = p.hm or (now.hour, now.minute)
    when = datetime.combine(p.day or now.date(), time(hour, minute), tzinfo=TZ)
    description = p.description or "Sem descrição"
    category = p.tag or infer_category(description, learned)
    return ParsedExpense(p.cents, description, category, p.pay_type, p.card, when, p.tag is not None)
