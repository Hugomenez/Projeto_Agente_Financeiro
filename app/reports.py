"""Períodos, relatórios e alertas de limite."""
import calendar
from collections import defaultdict
from datetime import datetime, time, timedelta, timezone

from .categories import display_category
from .config import TZ
from .cycle import MESES, Cycle, get_cycle  # noqa: F401  (MESES reexportado)
from .money import format_brl


def to_utc_str(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def from_utc_str(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).astimezone(TZ)


def _day_start(d) -> datetime:
    return datetime.combine(d, time(0, 0), tzinfo=TZ)


def month_bounds(year: int, month: int) -> tuple[datetime, datetime]:
    start = datetime(year, month, 1, tzinfo=TZ)
    end = datetime(year + (month == 12), month % 12 + 1, 1, tzinfo=TZ)
    return start, end


def period_range(name: str, now: datetime, cycle: Cycle | None = None):
    """name: hoje | semana | mes | mes passado | ano -> (início, fim, rótulo).
    'mes' e 'mes passado' seguem o ciclo (mês do calendário ou fatura)."""
    cycle = cycle or Cycle()
    today = now.date()
    if name in ("mes", "", "mes passado"):
        ym = cycle.ym_of(now) - (name == "mes passado")
        s, e = cycle.bounds(ym)
        return s, e, cycle.label(ym)
    if name == "hoje":
        s = _day_start(today)
        return s, s + timedelta(days=1), f"hoje ({today:%d/%m})"
    if name == "semana":
        mon = today - timedelta(days=today.weekday())
        s = _day_start(mon)
        return s, s + timedelta(days=7), f"semana ({mon:%d/%m} a {(mon + timedelta(days=6)):%d/%m})"
    if name == "mes passado":
        y, m = (now.year - 1, 12) if now.month == 1 else (now.year, now.month - 1)
        s, e = month_bounds(y, m)
        return s, e, f"{MESES[m - 1]}/{y}"
    if name == "ano":
        return datetime(now.year, 1, 1, tzinfo=TZ), datetime(now.year + 1, 1, 1, tzinfo=TZ), str(now.year)
    s, e = month_bounds(now.year, now.month)
    return s, e, f"{MESES[now.month - 1]}/{now.year}"


def bar(pct: float, width: int = 10) -> str:
    filled = max(0, min(width, round(pct / 100 * width)))
    return "▓" * filled + "░" * (width - filled)


def pay_label(pay_type: str | None, card: str | None) -> str:
    base = {
        "credito": "💳 Crédito",
        "debito": "💳 Débito",
        "pix": "⚡ Pix",
        "dinheiro": "💵 Dinheiro",
        "boleto": "🧾 Boleto",
    }.get(pay_type, "❔ Sem forma de pgto")
    return f"{base} · {card}" if card else base


def ym_total(db, chat_id, ym: int, category: str | None = None) -> int:
    """Total gasto no período de referência ym (mês ou fatura)."""
    s, e = get_cycle(db, chat_id).bounds(ym)
    return db.total(chat_id, to_utc_str(s), to_utc_str(e), category)


def month_total(db, chat_id, when: datetime, category: str | None = None) -> int:
    """Total do período de referência (mês ou fatura) em que 'when' cai."""
    return ym_total(db, chat_id, get_cycle(db, chat_id).ym_of(when), category)


def limit_alerts(db, chat_id, category: str, when: datetime) -> list[str]:
    """Linhas de alerta para a categoria do gasto e para o limite 'total'."""
    limits = db.limits(chat_id)
    lines = []
    for key in (category, "total"):
        limit = limits.get(key)
        if not limit:
            continue
        spent = month_total(db, chat_id, when, None if key == "total" else key)
        pct = spent / limit * 100
        name = display_category(key)
        if pct >= 100:
            lines.append(
                f"🚨 {name}: limite estourado! {format_brl(spent)} de {format_brl(limit)} "
                f"({format_brl(spent - limit)} acima)"
            )
        elif pct >= 80:
            lines.append(
                f"⚠️ {name}: {pct:.0f}% do limite ({format_brl(spent)} de {format_brl(limit)}). "
                f"Restam {format_brl(limit - spent)}"
            )
    return lines


def summary(db, chat_id, period: str, now: datetime) -> str:
    start, end, label = period_range(period, now, get_cycle(db, chat_id))
    rows = db.between(chat_id, to_utc_str(start), to_utc_str(end))
    if not rows:
        return f"📊 Nenhum gasto em {label}."

    total = sum(r["cents"] for r in rows)
    by_cat: dict[str, int] = defaultdict(int)
    by_pay: dict[str, int] = defaultdict(int)
    for r in rows:
        by_cat[r["category"]] += r["cents"]
        by_pay[pay_label(r["pay_type"], r["card"])] += r["cents"]

    is_month = period in ("mes", "")
    limits = db.limits(chat_id) if is_month else {}
    out = [f"📊 Resumo de {label}", f"Total: {format_brl(total)} ({len(rows)} gastos)"]

    if is_month:
        elapsed = max(1, (now.date() - start.date()).days + 1)
        length = (end.date() - start.date()).days
        word = "da fatura" if get_cycle(db, chat_id).is_invoice else "do mês"
        out.append(f"Projeção {word}: {format_brl(round(total / elapsed * length))}")
        if "total" in limits:
            pct = total / limits["total"] * 100
            out.append(f"{display_category('total')}: {format_brl(total)} / {format_brl(limits['total'])} "
                       f"{bar(pct)} {pct:.0f}%")

    out.append("\nPor categoria:")
    cats = set(by_cat) | {k for k in limits if k != "total"}
    for cat in sorted(cats, key=lambda c: -by_cat.get(c, 0)):
        spent = by_cat.get(cat, 0)
        line = f"{display_category(cat)}: {format_brl(spent)}"
        if cat in limits:
            pct = spent / limits[cat] * 100
            line += f" / {format_brl(limits[cat])} {bar(pct)} {pct:.0f}%"
            if pct >= 100:
                line += " 🚨"
            elif pct >= 80:
                line += " ⚠️"
        out.append(line)

    out.append("\nPor pagamento:")
    for label_, v in sorted(by_pay.items(), key=lambda kv: -kv[1]):
        out.append(f"{label_}: {format_brl(v)}")
    return "\n".join(out)


def recent_list(db, chat_id, n: int = 10) -> str:
    rows = db.recent(chat_id, n)
    if not rows:
        return "Nenhum gasto registrado ainda."
    out = [f"🧾 Últimos {len(rows)} gastos:"]
    for r in rows:
        dt = from_utc_str(r["ts_utc"])
        out.append(
            f"#{r['id']} · {dt:%d/%m %H:%M} · {r['description']} · {format_brl(r['cents'])} · "
            f"{display_category(r['category'])} · {pay_label(r['pay_type'], r['card'])}"
        )
    n = rows[0]["id"]
    out.append(f"\nPara corrigir: alterar {n} …  ·  apagar: apagar {n} (ou: apagar ultimo)")
    return "\n".join(out)
