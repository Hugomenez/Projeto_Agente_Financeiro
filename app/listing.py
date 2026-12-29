"""Lista detalhada dos gastos, para conferir com o extrato ou a fatura.

  gastos                      mês (ou fatura) atual
  gastos tudo                 desde o primeiro registro
  gastos mes passado | gastos novembro | gastos hoje | gastos semana | gastos ano
  gastos nubank | gastos pix | gastos mercado mes passado     (filtros combinam com o período)
"""
from datetime import datetime, timedelta

from .categories import ALIASES, CATEGORIES, KEYWORD_TO_CATEGORY, canon_category, display_category
from .config import TZ
from .cycle import MESES, get_cycle
from .db import Database
from .money import format_brl
from .parser import BANKS, PAY_WORDS
from .reports import from_utc_str, pay_label, period_range, to_utc_str
from .textutil import norm

FILLER = {"de", "do", "da", "dos", "das", "no", "na", "em", "com", "os", "as", "o", "a", "meus",
          "gastos", "gasto", "listar", "lista", "fatura", "cartao", "categoria", "este", "esse", "deste"}
ALL_WORDS = {"tudo", "todos", "todas", "completo", "geral"}
MONTHS = {norm(m): i for i, m in enumerate(MESES)}


def command(db: Database, chat_id: int, text: str, now: datetime) -> str:
    words = [w.strip(",.;:!?#") for w in norm(text).split()]
    cycle, cards, history = get_cycle(db, chat_id), db.known_cards(chat_id), _all_rows(db, chat_id, now)
    if not history:
        return "Nenhum gasto registrado ainda."
    used = {r["category"] for r in history}
    period, card, pay, category = "mes", None, None, None
    if "mes passado" in " ".join(words):
        period = "mes passado"
        words = [w for w in words if w not in ("mes", "passado")]
    for w in words:
        if w in ALL_WORDS:
            period = "tudo"
        elif w in ("hoje", "semana", "mes", "ano"):
            period = w
        elif w in MONTHS:
            ym = cycle.ym_of(now)
            period = ym - (ym - MONTHS[w]) % 12  # o mais recente com esse nome, sem ir ao futuro
        elif w in cards or w in BANKS:
            card = cards.get(w) or BANKS[w]
        elif w in PAY_WORDS:
            pay = PAY_WORDS[w]
        elif w in CATEGORIES or w in ALIASES or w in KEYWORD_TO_CATEGORY or canon_category(w) in used:
            category = canon_category(w)
        elif w and w not in FILLER:
            return (f"Não reconheci “{w}”. Exemplos:\n• gastos  |  gastos tudo  |  gastos mes passado\n"
                    "• gastos novembro  |  gastos nubank  |  gastos mercado")

    if period == "tudo":
        rows, label = history, "todos os registros"
    else:
        if isinstance(period, int):
            (start, end), label = cycle.bounds(period), cycle.label(period)
        else:
            start, end, label = period_range(period, now, cycle)
        rows = db.between(chat_id, to_utc_str(start), to_utc_str(end))
    rows = [r for r in rows if (card is None or r["card"] == card) and (pay is None or r["pay_type"] == pay)
            and (category is None or r["category"] == category)]
    filters = [x for x in (card, pay_label(pay, None) if pay else None,
                           display_category(category) if category else None) if x]
    title = " · ".join([label] + filters)
    if not rows:
        return f"🧾 Nenhum gasto em {title}.\nPara ver tudo: gastos tudo"
    return "\n".join(_lines(rows, title, period in ("tudo", "ano")))


def _all_rows(db, chat_id, now):
    return db.between(chat_id, "0000", to_utc_str(now + timedelta(days=36500)))


def _lines(rows, title: str, with_year: bool) -> list[str]:
    days: dict = {}
    for r in rows:
        days.setdefault(from_utc_str(r["ts_utc"]).astimezone(TZ).date(), []).append(r)
    total = sum(r["cents"] for r in rows)
    out = [f"🧾 Gastos: {title}", f"{len(rows)} registro(s) · {format_brl(total)}"]
    for day, items in days.items():
        out += ["", f"📅 {day:%d/%m/%Y}" if with_year else f"📅 {day:%d/%m}"]
        for r in items:
            icon = display_category(r["category"]).split()[0]
            out.append(f"#{r['id']} {icon} {r['description']} · {format_brl(r['cents'])} · "
                       f"{pay_label(r['pay_type'], r['card']).split(' ', 1)[1]}")
    last = rows[-1]["id"]
    out += ["", f"Total: {format_brl(total)}", "Fixos, parcelas e anuais ficam à parte: fixos  |  parcelas  |  anuais",
            f"Para corrigir: alterar {last} 95,90  ·  apagar {last}"]
    return out
