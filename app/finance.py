"""Orçamento do mês: salário líquido, gastos fixos, parcelas no cartão e projeção de economia.

Fixos e parcelas NÃO viram lançamentos em 'expenses': eles são compromissos do mês,
somados aos gastos do dia a dia só na hora de projetar a economia. Assim nada é
contado duas vezes, desde que você não registre o aluguel também como gasto avulso.
"""
import calendar
import re
from datetime import datetime

from .categories import display_category
from .db import Database
from .money import find_amount, format_brl
from .parser import (
    TOTAL_CUES, extract_due_day, extract_installments, installment_value_kind, parse_expense,
    parse_parts,
)
from .textutil import norm
from .cycle import get_cycle, ym_label
from .reports import ym_total

MONTHS_AHEAD = 6
HISTORY_MONTHS = 3


# ---- meses como inteiros (ano*12 + mês-1). "Mês" = período de referência:
# mês do calendário, ou a fatura, se o usuário cadastrou 'fatura dia N' (ver cycle.py).
def ym_of(dt: datetime, db=None, chat_id=None) -> int:
    if db is not None:
        return get_cycle(db, chat_id).ym_of(dt)
    return dt.year * 12 + dt.month - 1


def _remaining(row, ym: int) -> int:
    """Quantas parcelas ainda faltam pagar a partir do mês ym (inclusive). 0 = quitada."""
    k = ym - row["start_ym"]
    if k < 0:
        return row["count"]
    return max(0, row["count"] - k)


def _due_this_month(row, ym: int) -> bool:
    return 0 <= ym - row["start_ym"] < row["count"]


def commitments(db: Database, chat_id: int, ym: int) -> tuple[int, int, list]:
    """(total de fixos, total de parcelas do mês, parcelas do mês)."""
    fixed_total = sum(r["cents"] for r in db.fixed(chat_id))
    due = [r for r in db.installments(chat_id) if _due_this_month(r, ym)]
    return fixed_total, sum(r["cents"] for r in due), due


def annual_due(db: Database, chat_id: int, ym: int) -> tuple[int, list]:
    """(total, itens) dos gastos anuais (IPVA, seguro...) que caem no mês ym."""
    from .annual import due

    items = due(db, chat_id, ym)
    return sum(i["cents"] for i in items), items


# ---- salário e meta
def _money_setting(db, chat_id, key, args, label, example, saved_msg):
    found = find_amount(args)
    if not found:
        cur = db.setting(chat_id, key)
        return f"{label}: {format_brl(cur)}" if cur else f"{label} não definido. Ex: {example}"
    cents = found[0]
    old = db.setting(chat_id, key)
    if cents == 0:
        db.set_setting(chat_id, key, None)
        return f"{label} removido."
    db.set_setting(chat_id, key, cents)
    if old and old != cents:
        return f"✏️ {label} alterado: {format_brl(old)} → {format_brl(cents)}"
    return saved_msg.format(format_brl(cents))


# ---- alteração: o que não for informado continua igual
EDIT_FILLER = {"valor", "para", "pra", "descricao", "nome", "categoria", "cartao",
               "data", "hora", "novo", "nova", "o", "a", "de", "do", "da", "pagamento"}


def clean_description(desc: str | None) -> str | None:
    """Tira palavras de ligação de 'alterar 12 valor para 95' (descrição vira None)."""
    if not desc:
        return None
    words = [w for w in desc.split() if norm(w) not in EDIT_FILLER]
    if not words:
        return None
    s = " ".join(words)
    return s[:1].upper() + s[1:]


def changes_text(pairs) -> str:
    """[(rótulo, antes, depois)] -> linhas só do que mudou."""
    lines = [f"• {label}: {a} → {b}" for label, a, b in pairs if a != b]
    return "\n".join(lines) if lines else "Nada mudou (os valores já eram esses)."


def _day_label(d):
    return f"dia {d}" if d else "sem dia"


def salary_command(db, chat_id, args):
    """salario 5200 | salario dia 1 | salario 5200 todo dia 5 | salario 0 (remove)"""
    day, rest = extract_due_day(args)
    lines = []
    if day:
        old_day = db.setting(chat_id, "salario_dia")
        db.set_setting(chat_id, "salario_dia", day)
        lines.append(f"✏️ Dia do salário: dia {old_day} → dia {day}" if old_day and old_day != day
                     else f"📅 Salário cai todo dia {day}.")
    if find_amount(rest) or not day:
        msg = _money_setting(
            db, chat_id, "salario", rest, "💼 Salário líquido", "salario 5200 dia 5",
            "💼 Salário líquido definido: {} por mês.",
        )
        if "removido" in msg:
            db.set_setting(chat_id, "salario_dia", None)
            return msg
        lines.insert(0, msg)
    pay_day = db.setting(chat_id, "salario_dia")
    if not day and pay_day and db.setting(chat_id, "salario"):
        lines.append(f"📅 Cai todo dia {pay_day}.")
    elif not pay_day and db.setting(chat_id, "salario"):
        lines.append("Qual dia ele cai? Ex: salario dia 5")
    elif day and not db.setting(chat_id, "salario"):
        lines.append("Agora diga o valor líquido. Ex: salario 5200")
    if db.setting(chat_id, "salario"):
        lines.append("Veja a projeção com: economia")
    return "\n".join(lines)


def next_payday(pay_day: int, now: datetime) -> datetime:
    """Próxima data de recebimento (dia 31 em mês de 30 dias cai no último dia)."""
    def on(y, m):
        return now.replace(year=y, month=m, day=min(pay_day, calendar.monthrange(y, m)[1]))
    this = on(now.year, now.month)
    if this.date() >= now.date():
        return this
    y, m = (now.year + 1, 1) if now.month == 12 else (now.year, now.month + 1)
    return on(y, m)


CLOSE_RE = re.compile(r"\bfecha\w*\s+(?:no\s+|todo\s+|em\s+)?(?:dia\s+)?(\d{1,2})\b", re.I)
DUE_RE = re.compile(r"\b(?:vence\w*\s+)?(?:no\s+|todo\s+|em\s+)?dia\s+(\d{1,2})\b|\bvence\w*\s+(\d{1,2})\b", re.I)


def invoice_command(db, chat_id, args, now):
    """fatura | fatura dia 1 | fatura dia 1 fecha dia 25 | fatura fecha dia 22 | fatura desligar"""
    a = norm(args).strip()
    if a in ("0", "desligar", "remover", "nao", "off", "calendario"):
        db.set_setting(chat_id, "fatura_dia", None)
        db.set_setting(chat_id, "fatura_fecha", None)
        return "📅 Fatura removida: o orçamento volta a seguir o mês do calendário."
    close = CLOSE_RE.search(a)
    rest = CLOSE_RE.sub(" ", a)
    due = DUE_RE.search(rest)
    changed = []
    if due:
        day = int(due.group(1) or due.group(2))
        if not 1 <= day <= 31:
            return "Dia de vencimento inválido. Ex: fatura dia 1"
        db.set_setting(chat_id, "fatura_dia", day)
        changed.append(f"vence todo dia {day}")
    if close:
        day = int(close.group(1))
        if not 1 <= day <= 31:
            return "Dia de fechamento inválido. Ex: fatura fecha dia 25"
        if not db.setting(chat_id, "fatura_dia"):
            return "Diga primeiro o vencimento. Ex: fatura dia 1 fecha dia 25"
        db.set_setting(chat_id, "fatura_fecha", day)
        changed.append(f"fecha dia {day}")
    if not changed and find_amount(args):
        return ("Não precisa registrar o pagamento da fatura: as compras e parcelas dela já estão "
                "contadas. Para configurar o ciclo: fatura dia 1 fecha dia 25")

    cycle = get_cycle(db, chat_id)
    if not cycle.is_invoice:
        return ("📅 Sem fatura cadastrada: o orçamento segue o mês do calendário.\n"
                "Para organizar pela fatura do cartão: fatura dia 1 fecha dia 25\n"
                "(dia 1 = vencimento; dia 25 = fechamento. Sem o fechamento, uso 7 dias antes.)")
    ym = cycle.ym_of(now)
    close_txt = (f"fecha dia {cycle.close_day}" if cycle.close_day
                 else "fecha 7 dias antes (ajuste com: fatura fecha dia 25)")
    head = ("✏️ Fatura: " + ", ".join(changed)) if changed else "💳 Fatura"
    return "\n".join([
        head,
        f"Vence todo dia {cycle.due_day} · {close_txt}",
        "",
        f"Agora: {cycle.label(ym)}",
        f"Próxima: {cycle.label(ym + 1)}",
        "",
        "Gastos, parcelas, limites, resumo e economia seguem a fatura.",
        "O salário que paga cada fatura é o que cai no mês do vencimento.",
    ])


def goal_command(db, chat_id, args):
    return _money_setting(
        db, chat_id, "meta", args, "🎯 Meta de economia", "meta 1000",
        "🎯 Meta de economia: {} por mês.",
    )


# ---- gastos fixos
def fixed_command(db, chat_id, args, now):
    if not args.strip():
        return fixed_list(db, chat_id)
    due, rest = extract_due_day(args)
    p = parse_expense(rest, now)
    if p is None:
        return "Qual o valor? Ex: fixo aluguel 1500 dia 5"
    same = db.find_by_description("fixed", chat_id, p.description)
    if same:  # mesmo nome: atualiza em vez de duplicar
        return edit_fixed(db, chat_id, same["id"], args, now)
    fid = db.add_fixed(chat_id, p.description, p.cents, p.category, due)
    total = sum(r["cents"] for r in db.fixed(chat_id))
    day = f" · dia {due}" if due else ""
    return (f"📌 Fixo #{fid}: {p.description} · {format_brl(p.cents)}{day} · "
            f"{display_category(p.category)}\nTotal de fixos: {format_brl(total)}/mês")


def fixed_list(db, chat_id):
    rows = db.fixed(chat_id)
    if not rows:
        return "Nenhum gasto fixo. Ex: fixo aluguel 1500 dia 5"
    out = ["📌 Gastos fixos (por mês):"]
    for r in rows:
        day = f" · dia {r['due_day']}" if r["due_day"] else ""
        out.append(f"#{r['id']} · {r['description']} · {format_brl(r['cents'])}{day}")
    out.append(f"\nTotal: {format_brl(sum(r['cents'] for r in rows))}/mês")
    out.append(f"Para alterar: alterar fixo {rows[0]['id']} … · remover: apagar fixo {rows[0]['id']}")
    return "\n".join(out)


def edit_fixed(db, chat_id, fid, args, now):
    """alterar fixo 1 1600 | alterar fixo 1 dia 10 | alterar fixo 1 condomínio"""
    old = db.get("fixed", chat_id, fid)
    if not old:
        return "Não encontrei esse fixo. Use 'fixos' para ver os números."
    due, rest = extract_due_day(args)
    p = parse_parts(rest, now)
    desc = clean_description(p.description)
    fields = {}
    if p.cents:
        fields["cents"] = p.cents
    if due:
        fields["due_day"] = due
    if desc and norm(desc) != norm(old["description"]):
        fields["description"] = desc
    if p.tag:
        fields["category"] = p.tag
    if not fields:
        return ("O que quer mudar? Ex:\n• alterar fixo 1 1600  (valor)\n"
                "• alterar fixo 1 dia 10  (vencimento)\n• alterar fixo 1 condomínio  (nome)")
    new = db.update("fixed", chat_id, fid, **fields)
    total = sum(r["cents"] for r in db.fixed(chat_id))
    return (f"✏️ Fixo #{fid} alterado: {new['description']}\n" + changes_text([
        ("Nome", old["description"], new["description"]),
        ("Valor", format_brl(old["cents"]), format_brl(new["cents"])),
        ("Vencimento", _day_label(old["due_day"]), _day_label(new["due_day"])),
        ("Categoria", display_category(old["category"]), display_category(new["category"])),
    ]) + f"\nTotal de fixos: {format_brl(total)}/mês")


def delete_fixed(db, chat_id, fid):
    row = db.delete_fixed(chat_id, fid)
    if not row:
        return "Não encontrei esse fixo. Use 'fixos' para ver os números."
    return f"🗑️ Fixo #{row['id']} removido: {row['description']} · {format_brl(row['cents'])}"


# ---- parcelas
def _installment_line(r, ym):
    left = _remaining(r, ym)
    card = f" · {r['card']}" if r["card"] else ""
    last = ym_label(r["start_ym"] + r["count"] - 1)
    return (f"#{r['id']} · {r['description']} · {format_brl(r['cents'])}/mês{card} · "
            f"faltam {left} (até {last}) · {format_brl(r['cents'] * left)} a pagar")


def installment_command(db, chat_id, args, now):
    """parcela geladeira 350 8x nubank -> parcela de R$ 350, faltam 8 (contando este mês)."""
    if not args.strip():
        return installment_list(db, chat_id, now)
    n, rest = extract_installments(args)
    if not n:
        return ("Quantas parcelas faltam? Ex: parcela geladeira 350 8x nubank\n"
                "(350 = valor de cada parcela; 8x = parcelas que faltam, contando a deste mês)")
    is_total = bool(TOTAL_CUES.search(args))  # 'parcela notebook total 6580 20x'
    _, rest = installment_value_kind(rest)
    p = parse_expense(rest, now, db.known_cards(chat_id))
    if p is None:
        return "Qual o valor da parcela? Ex: parcela geladeira 350 8x nubank"
    same = db.find_by_description("installments", chat_id, p.description)
    if same and _remaining(same, ym_of(now, db, chat_id)) > 0:  # mesmo nome em aberto: atualiza
        return edit_installment(db, chat_id, same["id"], args, now)
    ym = ym_of(now, db, chat_id)
    per = round(p.cents / n) if is_total else p.cents
    iid = db.add_installment(chat_id, p.description, per, p.card, ym, n)
    row = {"id": iid, "description": p.description, "cents": per, "card": p.card,
           "start_ym": ym, "count": n}
    return "💳 Parcela cadastrada\n" + _installment_line(row, ym) + "\n\n" + _month_installments(db, chat_id, ym)


def _strip_number(description: str, raw: str) -> str:
    """Tira da descrição o valor que ficou nela ('Go pro 165' -> 'Go pro')."""
    num = re.sub(r"(?i)r\$\s*", "", raw).strip()
    words = [w for w in description.split() if w != num and norm(w) not in ("de", "r$")]
    s = " ".join(words) or description
    return s[:1].upper() + s[1:]


def find_open_installment_by_name(db, chat_id, text, now):
    """'Celular 15 Pro crédito inter' cita um parcelamento em aberto pelo nome
    (todas as palavras dele aparecem)? Devolve (linha, resto do texto) ou (None, texto)."""
    msg_words = [norm(w.strip(",.;:!?")) for w in text.split()]
    ym = ym_of(now, db, chat_id)
    best = None
    for r in db.installments(chat_id):
        words = [norm(w) for w in r["description"].split()]
        if len(words) >= 2 and _remaining(r, ym) > 0 and all(w in msg_words for w in words):
            if best is None or len(words) > len(best[1]):
                best = (r, words)
    if not best:
        return None, text
    rest_words = list(text.split())
    for w in best[1]:  # remove uma ocorrência de cada palavra do nome
        for i, rw in enumerate(rest_words):
            if norm(rw.strip(",.;:!?")) == w:
                del rest_words[i]
                break
    return best[0], " ".join(rest_words)


def register_purchase(db, chat_id, text, n, now):
    """Mensagem livre com 'Nx'. O valor pode ser o total ou o de cada parcela:
    'tv 3000 crédito nubank 10x'         -> total 3000 = 10x de 300
    'tv 10x de 300 nubank'               -> parcela 300
    'notebook 329 por mês restando 20x'  -> parcela 329, faltam 20 (contando este mês)
    """
    kind, _ = installment_value_kind(text)
    # "10x de 165": o valor é o que vem logo depois do "de", mesmo com outros números na frase
    explicit = re.search(r"\b\d{1,3}\s*x\s+de\s+((?:r\$\s*)?\d[\d.]*(?:,\d{1,2})?)", text, re.I)
    _, rest = extract_installments(text)
    _, rest = extract_due_day(rest)                      # "próximo vencimento dia 6" não é valor
    rest = re.sub(r"\b(?:pr[oó]xim[oa]s?\s+)?(?:vencimento|vence)\b", " ", rest, flags=re.I)
    rest = re.sub(r"\s/\s", " ", rest)
    _, rest = installment_value_kind(rest)  # tira 'por mês', 'restando'… da descrição
    p = parse_expense(rest, now, db.known_cards(chat_id), db.learned(chat_id))
    if p is None:
        return None
    if explicit:
        p.cents = find_amount(explicit.group(1))[0]
        p.description = _strip_number(p.description, explicit.group(1))
    per = p.cents if kind == "parcela" else round(p.cents / n)
    start = ym_of(p.when, db, chat_id)
    iid = db.add_installment(chat_id, p.description, per, p.card, start, n)
    card = f" · {p.card}" if p.card else ""
    if kind == "parcela":
        understood = (f"Entendi {format_brl(per)} como o valor de cada parcela.\n"
                      f"Se {format_brl(p.cents)} era o total: alterar parcela {iid} total {p.cents // 100}")
    else:
        understood = (f"Entendi {format_brl(p.cents)} como o valor total.\n"
                      f"Se era o valor de cada parcela: alterar parcela {iid} {p.cents // 100} por mês")
    out = [
        f"💳 Parcelamento #{iid}",
        f"{p.description} · {n}x de {format_brl(per)} = {format_brl(per * n)}{card}",
        f"Parcelas de {ym_label(start)} a {ym_label(start + n - 1)}.",
        understood,
        "",
        _month_installments(db, chat_id, ym_of(now, db, chat_id)),
    ]
    if not p.card:
        out.append("ℹ️ Sem nome do cartão. Ex: 'tv 3000 crédito nubank 10x'.")
    return "\n".join(out)


def _month_installments(db, chat_id, ym):
    _, total, due = commitments(db, chat_id, ym)
    return f"Parcelas em {ym_label(ym)}: {format_brl(total)} ({len(due)})"


def installment_list(db, chat_id, now):
    ym = ym_of(now, db, chat_id)
    rows = [r for r in db.installments(chat_id) if _remaining(r, ym) > 0]
    if not rows:
        return ("Nenhuma parcela em aberto.\n"
                "Parcela que você já paga: parcela geladeira 350 8x nubank\n"
                "Compra nova parcelada: tv 3000 crédito nubank 10x")
    out = ["💳 Parcelas em aberto:"]
    out += [_installment_line(r, ym) for r in rows]

    by_card: dict[str, int] = {}
    for r in rows:
        if _due_this_month(r, ym):
            by_card[r["card"] or "Sem cartão"] = by_card.get(r["card"] or "Sem cartão", 0) + r["cents"]
    where = "Nesta fatura" if get_cycle(db, chat_id).is_invoice else "Neste mês"
    out.append(f"\n{where} ({ym_label(ym)}): "
               f"{format_brl(sum(by_card.values()))}")
    for card, v in sorted(by_card.items(), key=lambda kv: -kv[1]):
        out.append(f"• {card}: {format_brl(v)}")
    owed = sum(r["cents"] * _remaining(r, ym) for r in rows)
    out.append(f"Total ainda a pagar: {format_brl(owed)}")
    out.append(f"Para alterar: alterar parcela {rows[0]['id']} … · remover: apagar parcela {rows[0]['id']}")
    return "\n".join(out)


def edit_installment(db, chat_id, iid, args, now):
    """alterar parcela 2 380 | alterar parcela 2 total 6580 | alterar parcela 2 5x (faltam 5)
    | alterar parcela 2 inter"""
    old = db.get("installments", chat_id, iid)
    if not old:
        return "Não encontrei essa parcela. Use 'parcelas' para ver os números."
    ym = ym_of(now, db, chat_id)
    n, rest = extract_installments(args)
    is_total = bool(TOTAL_CUES.search(args))
    _, rest = installment_value_kind(rest)
    p = parse_parts(rest, now, db.known_cards(chat_id))
    desc = clean_description(p.description)
    fields = {}
    if p.cents:
        # 'total' = o que falta pagar no total: divide pelas parcelas restantes
        fields["cents"] = round(p.cents / (n or _remaining(old, ym) or 1)) if is_total else p.cents
    if p.card:
        fields["card"] = p.card
    if desc and norm(desc) != norm(old["description"]):
        fields["description"] = desc
    if n:
        fields["start_ym"], fields["count"] = ym, n
    if not fields:
        return ("O que quer mudar? Ex:\n• alterar parcela 2 380  (valor de cada parcela)\n"
                "• alterar parcela 2 total 6580  (total que falta pagar)\n"
                "• alterar parcela 2 5x  (quantas faltam, contando este mês)\n"
                "• alterar parcela 2 inter  (cartão)")
    new = db.update("installments", chat_id, iid, **fields)
    return (f"✏️ Parcela #{iid} alterada: {new['description']}\n" + changes_text([
        ("Nome", old["description"], new["description"]),
        ("Valor da parcela", format_brl(old["cents"]), format_brl(new["cents"])),
        ("Total a pagar", format_brl(old["cents"] * _remaining(old, ym)),
         format_brl(new["cents"] * _remaining(new, ym))),
        ("Cartão", old["card"] or "sem cartão", new["card"] or "sem cartão"),
        ("Faltam", f"{_remaining(old, ym)} (até {ym_label(old['start_ym'] + old['count'] - 1)})",
         f"{_remaining(new, ym)} (até {ym_label(new['start_ym'] + new['count'] - 1)})"),
    ]) + "\n\n" + _month_installments(db, chat_id, ym))


def delete_installment(db, chat_id, iid):
    row = db.delete_installment(chat_id, iid)
    if not row:
        return "Não encontrei essa parcela. Use 'parcelas' para ver os números."
    return f"🗑️ Parcela #{row['id']} removida: {row['description']} · {format_brl(row['cents'])}/mês"


# ---- projeção de economia
def _period_days(db, chat_id, now) -> tuple[int, int]:
    """(dias já passados, dias que faltam) do período atual (mês ou fatura), contando hoje."""
    cycle = get_cycle(db, chat_id)
    s, e = cycle.bounds(cycle.ym_of(now))
    elapsed = max(1, (now.date() - s.date()).days + 1)
    left = max(1, (e.date() - now.date()).days)
    return elapsed, left


def _variable_estimate(db, chat_id, now) -> tuple[int, int, int | None, str]:
    """(gasto até agora, estimativa do período, estimativa p/ períodos futuros, como foi estimado)."""
    ym = ym_of(now, db, chat_id)
    spent = ym_total(db, chat_id, ym)
    history = [ym_total(db, chat_id, ym - k) for k in range(1, HISTORY_MONTHS + 1)]
    history = [h for h in history if h > 0]
    word = "fatura(s)" if get_cycle(db, chat_id).is_invoice else "mês(es)"
    if history:
        avg = round(sum(history) / len(history))
        return spent, max(spent, avg), avg, f"média das últimas {len(history)} {word}"
    elapsed, left = _period_days(db, chat_id, now)
    proj = round(spent / elapsed * (elapsed + left - 1))
    return spent, proj, proj, "no ritmo atual"


def plan(db: Database, chat_id: int, now: datetime) -> str:
    salary = db.setting(chat_id, "salario")
    if not salary:
        return ("Para projetar sua economia, cadastre:\n"
                "• salario 5200  (salário líquido)\n"
                "• fixo aluguel 1500 dia 5  (um por gasto fixo)\n"
                "• parcela geladeira 350 8x nubank  (parcelas que faltam)\n"
                "• meta 1000  (opcional: quanto quer guardar por mês)")

    ym = ym_of(now, db, chat_id)
    fixed_total, inst_total, due = commitments(db, chat_id, ym)
    year_total, year_items = annual_due(db, chat_id, ym)
    n_fixed = len(db.fixed(chat_id))
    spent, var_month, var_future, how = _variable_estimate(db, chat_id, now)
    saving = salary - fixed_total - inst_total - year_total - var_month
    goal = db.setting(chat_id, "meta")

    pay_day = db.setting(chat_id, "salario_dia")
    cycle = get_cycle(db, chat_id)
    noun = "a fatura" if cycle.is_invoice else "o mês"
    if cycle.is_invoice and pay_day:
        pay = f" (cai {cycle.payday(ym, pay_day):%d/%m/%Y})"
    else:
        pay = f" (todo dia {pay_day})" if pay_day else ""
    out = [
        f"💰 Planejamento: {cycle.label(ym)}",
        "",
        f"Salário líquido: {format_brl(salary)}{pay}",
        f"− Fixos ({n_fixed}): {format_brl(fixed_total)}",
        f"− Parcelas ({len(due)}): {format_brl(inst_total)}",
        *([f"− Anuais ({_annual_names(year_items)}): {format_brl(year_total)}"] if year_items else []),
        f"− Dia a dia: {format_brl(var_month)}",
        f"   gasto até agora {format_brl(spent)}; estimativa: {how}",
        f"= Economia prevista: {format_brl(saving)} ({saving / salary * 100:.0f}% do salário)",
    ]
    if saving < 0:
        out.append(f"🚨 No ritmo atual, {noun} fecha no vermelho.")

    _, days_left = _period_days(db, chat_id, now)
    rest_of = "até o fechamento da fatura" if cycle.is_invoice else "no resto do mês"
    free = salary - fixed_total - inst_total - year_total - spent - (goal or 0)
    if goal:
        out.append("")
        out.append(f"🎯 Meta: guardar {format_brl(goal)}")
        if free >= 0:
            out.append(f"Para bater a meta, gaste até {format_brl(free)} {rest_of} "
                       f"(≈ {format_brl(free // days_left)}/dia por {days_left} dia(s)).")
        else:
            out.append(f"⚠️ Meta comprometida: já passou {format_brl(-free)} do que permitiria.")
    elif free > 0:
        out.append(f"\nAinda livre {rest_of}: {format_brl(free)} (≈ {format_brl(free // days_left)}/dia)")

    if pay_day:
        nxt = (datetime.combine(cycle.payday(ym, pay_day), now.timetz()) if cycle.is_invoice
               else next_payday(pay_day, now))
        days = (nxt.date() - now.date()).days
        when = "hoje" if days == 0 else (f"em {days} dia(s)" if days > 0 else f"há {-days} dia(s)")
        what = "Salário que paga esta fatura" if cycle.is_invoice else "Próximo salário"
        out.append(f"💼 {what}: {nxt:%d/%m} ({when})")

    out.append("")
    word = "faturas" if cycle.is_invoice else "meses"
    out.append(f"📅 Próximas {MONTHS_AHEAD} {word} (dia a dia estimado em {format_brl(var_future)}):"
               if cycle.is_invoice else
               f"📅 Próximos {MONTHS_AHEAD} meses (dia a dia estimado em {format_brl(var_future)}):")
    rows = db.installments(chat_id)
    accumulated = 0
    for k in range(1, MONTHS_AHEAD + 1):
        m = ym + k
        inst = sum(r["cents"] for r in rows if _due_this_month(r, m))
        year_total, year_items = annual_due(db, chat_id, m)
        s = salary - fixed_total - inst - year_total - var_future
        accumulated += s
        ended = [r["description"] for r in rows if r["start_ym"] + r["count"] == m]
        note = f"  (acabou: {', '.join(ended)})" if ended else ""
        if year_items:
            note += f"  (🗓️ {_annual_names(year_items)}: {format_brl(year_total)})"
        out.append(f"{ym_label(m)}: {format_brl(s)}{note}")
    out.append(f"Total em {MONTHS_AHEAD} {word}: {format_brl(accumulated)}")
    return "\n".join(out)


def _annual_names(items) -> str:
    from .annual import label

    return ", ".join(label(i) for i in items)


def _pct(v: float) -> str:
    return f"{v:.1f}".replace(".", ",") + "%"


def panorama(db: Database, chat_id: int, now: datetime, back: int = 0) -> str:
    """'resumo' (back=0) e 'resumo mes passado' (back=1): tudo da fatura/mês num lugar só.
    Gastos por categoria (dia a dia + fixos + parcelas), total, salário, economia e %."""
    from .reports import bar, pay_label, to_utc_str

    cycle = get_cycle(db, chat_id)
    ym = cycle.ym_of(now) - back
    s, e = cycle.bounds(ym)
    rows = db.between(chat_id, to_utc_str(s), to_utc_str(e))
    fixed = list(db.fixed(chat_id))
    inst = [r for r in db.installments(chat_id) if _due_this_month(r, ym)]
    year_total, year_items = annual_due(db, chat_id, ym)
    salary = db.setting(chat_id, "salario")
    if not (rows or fixed or inst or year_items or salary):
        return f"📊 Nenhum gasto em {cycle.label(ym)}."

    daily = sum(r["cents"] for r in rows)
    fixed_total = sum(r["cents"] for r in fixed)
    inst_total = sum(r["cents"] for r in inst)
    total = daily + fixed_total + inst_total + year_total

    # ---- por categoria: gastos do dia a dia + fixos (cada fixo tem categoria),
    # e dentro de cada categoria os itens somados pelo nome ("Uber (3x): R$ 70,00")
    by_cat: dict[str, int] = {}
    items: dict[str, dict[str, list]] = {}  # categoria -> nome normalizado -> [nome, total, vezes]

    def add_item(cat, name, cents):
        by_cat[cat] = by_cat.get(cat, 0) + cents
        it = items.setdefault(cat, {}).setdefault(norm(name), [name, 0, 0])
        it[1] += cents
        it[2] += 1

    for r in rows:
        add_item(r["category"], r["description"], r["cents"])
    for r in fixed:
        add_item(r["category"], f"{r['description']} (fixo)", r["cents"])
    limits = db.limits(chat_id)

    def item_lines(cat):
        out_ = []
        for name, cents, times in sorted(items.get(cat, {}).values(), key=lambda it: -it[1]):
            times_txt = f" ({times}x)" if times > 1 else ""
            out_.append(f"   • {name}{times_txt}: {format_brl(cents)}")
        return out_

    out = [f"📊 Panorama: {cycle.label(ym)}", "", "Gastos por categoria:"]
    lines = []
    if inst_total:
        names = "\n".join(f"   • {r['description']}: {format_brl(r['cents'])}"
                          f" ({_remaining(r, ym)}x restantes)"
                          for r in sorted(inst, key=lambda r: -r["cents"]))
        lines.append((inst_total, f"💳 Parcelas no cartão: {format_brl(inst_total)}\n{names}"))
    if year_items:
        names = "\n".join(f"   • {_annual_names([i])}: {format_brl(i['cents'])}" for i in year_items)
        lines.append((year_total, f"🗓️ Gastos anuais: {format_brl(year_total)}\n{names}"))
    for cat, v in by_cat.items():
        line = f"{display_category(cat)}: {format_brl(v)}"
        if cat in limits:
            used = sum(r["cents"] for r in rows if r["category"] == cat)
            p = used / limits[cat] * 100
            line += (f" / {format_brl(limits[cat])}" if used == v
                     else f" · dia a dia {format_brl(used)} / {format_brl(limits[cat])}")
            line += f" {bar(p)} {p:.0f}%" + (" 🚨" if p >= 100 else " ⚠️" if p >= 80 else "")
        lines.append((v, "\n".join([line] + item_lines(cat))))
    out += [text for _, text in sorted(lines, key=lambda x: -x[0])] or ["(nenhum gasto ainda)"]
    for cat in limits:  # limites sem gasto ainda
        if cat != "total" and cat not in by_cat:
            out.append(f"{display_category(cat)}: R$ 0,00 / {format_brl(limits[cat])}")

    out += ["", f"💸 Total de gastos: {format_brl(total)}",
            f"   dia a dia {format_brl(daily)} ({len(rows)}) · parcelas {format_brl(inst_total)} · "
            f"fixos {format_brl(fixed_total)}"
            + (f" · anuais {format_brl(year_total)}" if year_total else "")]
    if "total" in limits:
        p = daily / limits["total"] * 100
        out.append(f"   limite do dia a dia: {format_brl(daily)} / {format_brl(limits['total'])} {bar(p)} {p:.0f}%")

    # ---- salário, economia e %
    out.append("")
    if salary:
        pay_day = db.setting(chat_id, "salario_dia")
        when = ""
        if pay_day:
            when = f" ({cycle.payday(ym, pay_day):%d/%m/%Y})" if cycle.is_invoice else f" (dia {pay_day})"
        saving = salary - total
        out.append(f"💼 Salário{when}: {format_brl(salary)}")
        out.append(f"💰 Economia: {format_brl(saving)} ({_pct(saving / salary * 100)} do salário)")
        if saving < 0:
            out.append("🚨 Os gastos já passaram do salário.")
    else:
        out.append("💰 Economia: cadastre o salário para ver (ex: salario 5200 dia 1)")

    if back == 0:  # período em andamento: projeta até o fechamento
        _, var_month, _, how = _variable_estimate(db, chat_id, now)
        proj_total = var_month + fixed_total + inst_total + year_total
        if var_month > daily:
            line = f"📈 Projeção até o fechamento ({how}): gastos {format_brl(proj_total)}"
            if salary:
                ps = salary - proj_total
                line += f" · economia {format_brl(ps)} ({_pct(ps / salary * 100)})"
            out.append(line)
        else:
            out.append(f"📈 Projeção: gastos {format_brl(proj_total)} (sem gastos do dia a dia para projetar)"
                       if not daily else f"📈 Projeção: gastos {format_brl(proj_total)}")
        goal = db.setting(chat_id, "meta")
        if goal and salary:
            ps = salary - proj_total
            out.append(f"🎯 Meta {format_brl(goal)}: " + ("✅ no caminho" if ps >= goal
                                                         else f"⚠️ faltam {format_brl(goal - ps)}"))

    # ---- por cartão / forma de pagamento (inclui parcelas)
    by_pay: dict[str, int] = {}
    for r in rows:
        k = pay_label(r["pay_type"], r["card"])
        by_pay[k] = by_pay.get(k, 0) + r["cents"]
    for r in inst:
        k = pay_label("credito", r["card"])
        by_pay[k] = by_pay.get(k, 0) + r["cents"]
    for i in year_items:
        k = pay_label("credito" if i["card"] else None, i["card"])
        by_pay[k] = by_pay.get(k, 0) + i["cents"]
    if by_pay:
        out += ["", "Por cartão / pagamento (sem fixos):"]
        out += [f"{k}: {format_brl(v)}" for k, v in sorted(by_pay.items(), key=lambda kv: -kv[1])]
    return "\n".join(out)


def summary_footer(db, chat_id, now) -> str:
    """Linha extra no 'resumo' do mês, lembrando dos compromissos fora dos gastos."""
    fixed_total, inst_total, _ = commitments(db, chat_id, ym_of(now, db, chat_id))
    if not (fixed_total or inst_total or db.setting(chat_id, "salario")):
        return ""
    return (f"\n\nFora deste resumo: fixos {format_brl(fixed_total)} · parcelas "
            f"{format_brl(inst_total)}\nProjeção de economia: economia")
