"""Gastos anuais: IPVA, seguro, manutenção. Repetem todo ano, no mesmo mês, à vista ou parcelados.

  anual ipva 2980 3x fevereiro        total de 2980 em 3x, de fevereiro a abril de todo ano
  anual manutenção carro 1000 agosto  à vista
  anual seguro 10x de 300 outubro     valor de cada parcela
  anual ipva 2980 3x fevereiro 2028   começa só em 2028
  anuais | alterar anual 1 3100 | apagar anual 1

Como fixos e parcelas, são compromissos: contam sozinhos no mês, sem virar gasto em 'expenses'.
"""
import re

from .cycle import MESES, get_cycle, ym_label
from .finance import changes_text, clean_description, ym_of
from .money import find_amount, format_brl
from .parser import extract_installments, installment_value_kind, parse_expense, parse_parts
from .textutil import norm

_MONTHS = {norm(m): i for i, m in enumerate(MESES)} | {norm(m)[:3]: i for i, m in enumerate(MESES)}
_MONTH_RE = re.compile(
    r"(?i)(?<!\w)(?:a\s+partir\s+(?:de\s+)?|em\s+|de\s+|no\s+m[eê]s\s+de\s+|todo\s+)*"
    r"(" + "|".join(sorted(set(_MONTHS) | {"março"}, key=len, reverse=True)) + r")"
    r"(?:\s*(?:/|de\s+)?\s*(20\d\d))?(?!\w)")
_FILLER_RE = re.compile(
    r"(?i)(?<!\w)(?:(?:de\s+)?todos?\s+(?:os\s+)?anos?|anualmente|por\s+ano|ao\s+ano|em\s+torno\s+de|cerca\s+de"
    r"|mais\s+ou\s+menos)(?!\w)")
EXAMPLE = "Ex: anual ipva 2980 3x fevereiro"


def shares(row) -> list[int]:
    """Valor de cada parcela; os centavos que não dividem certo vão na primeira."""
    base, extra = divmod(row["cents"], row["count"])
    return [base + extra] + [base] * (row["count"] - 1)


def due(db, chat_id: int, ym: int) -> list[dict]:
    """Gastos anuais que caem em ym: [{description, cents, card, pos, count}]."""
    out = []
    for r in db.annuals(chat_id):
        pos = (ym - r["start_ym"]) % 12
        if ym >= r["start_ym"] and pos < r["count"]:
            out.append({"description": r["description"], "cents": shares(r)[pos], "card": r["card"],
                        "pos": pos + 1, "count": r["count"]})
    return out


def label(item: dict) -> str:
    return item["description"] + (f" {item['pos']}/{item['count']}" if item["count"] > 1 else "")


def _extract_start(text: str, current: int) -> tuple[int | None, str]:
    """(mês da primeira cobrança, texto sem o mês). Sem ano: a próxima vez que o mês chegar."""
    text = _FILLER_RE.sub(" ", text)
    found = list(_MONTH_RE.finditer(text))
    if not found:
        return None, text
    m = found[-1]
    month = _MONTHS[norm(m.group(1))]
    rest = text[: m.start()] + " " + text[m.end():]
    if m.group(2):
        # "agosto 2028" é ano; em "manutenção agosto 2000" não sobra outro valor: 2000 é o preço
        if 0 <= int(m.group(2)) - current // 12 <= 10 and find_amount(extract_installments(rest)[1]):
            return int(m.group(2)) * 12 + month, rest
        rest = text[: m.start()] + " " + text[m.start(2):]
    return current + (month - current) % 12, rest


def command(db, chat_id, args, now):
    if not args.strip():
        return list_all(db, chat_id, now)
    current = ym_of(now, db, chat_id)
    start, rest = _extract_start(args, current)
    kind = installment_value_kind(rest)[0]  # antes de tirar o "10x": "10x de 300" é valor de cada uma
    n, rest = extract_installments(rest)
    if n is not None and not 1 <= n <= 12:
        return "Um gasto anual pode ter de 1 a 12 parcelas. " + EXAMPLE
    _, rest = installment_value_kind(rest)
    p = parse_expense(rest, now, db.known_cards(chat_id))
    if p is None:
        return "Qual o valor? " + EXAMPLE
    same = db.find_by_description("annuals", chat_id, p.description)
    if same:  # mesmo nome: atualiza em vez de duplicar
        return edit(db, chat_id, same["id"], args, now)
    if start is None:
        return "Em que mês começa? " + EXAMPLE
    count = n or 1
    cents = p.cents * count if kind == "parcela" else p.cents
    aid = db.add_annual(chat_id, p.description, cents, p.card, start, count)
    row = db.get("annuals", chat_id, aid)
    return "\n".join(["🗓️ Gasto anual cadastrado", _line(row, current), "",
                      f"Entra sozinho a partir de {ym_label(start)} e se repete todo ano.",
                      "Quando chegar a hora, não registre de novo como gasto ou parcela.",
                      f"Se o valor mudar: alterar anual {aid} 3100"])


def _next_start(row, current: int) -> int:
    """Início da próxima vez que o gasto vence (a atual, se ainda houver parcela a pagar)."""
    start = row["start_ym"]
    while start + row["count"] <= current:
        start += 12
    return start


def _line(row, current: int) -> str:
    start, parts = _next_start(row, current), shares(row)
    value = format_brl(row["cents"])
    if row["count"] > 1:
        value += f" em {row['count']}x de {format_brl(parts[-1])}"
        when = f"{ym_label(start)} a {ym_label(start + row['count'] - 1)}"
    else:
        when = ym_label(start)
    card = f" · {row['card']}" if row["card"] else ""
    return f"#{row['id']} · {row['description']} · {value}{card} · {when}"


def list_all(db, chat_id, now):
    rows = db.annuals(chat_id)
    if not rows:
        return ("Nenhum gasto anual. Exemplos:\n• anual ipva 2980 3x fevereiro\n"
                "• anual seguro carro 3000 10x outubro\n• anual manutenção carro 1000 agosto")
    current = ym_of(now, db, chat_id)
    rows = sorted(rows, key=lambda r: _next_start(r, current))
    total = sum(r["cents"] for r in rows)
    out = ["🗓️ Gastos anuais (próxima vez):"] + [_line(r, current) for r in rows]
    out += ["", f"Total: {format_brl(total)} por ano (≈ {format_brl(round(total / 12))} por mês)", "",
            "📅 Próximas 12 faturas:" if get_cycle(db, chat_id).is_invoice else "📅 Próximos 12 meses:"]
    for ym in range(current, current + 12):
        items = due(db, chat_id, ym)
        if items:
            out.append(f"{ym_label(ym)}: {format_brl(sum(i['cents'] for i in items))} "
                       f"({', '.join(label(i) for i in items)})")
    out += ["", f"Para alterar: alterar anual {rows[0]['id']} … · remover: apagar anual {rows[0]['id']}"]
    return "\n".join(out)


def edit(db, chat_id, aid, args, now):
    """alterar anual 1 3100 | alterar anual 1 5x | alterar anual 1 março | alterar anual 1 nubank"""
    old = db.get("annuals", chat_id, aid)
    if not old:
        return "Não encontrei esse gasto anual. Use 'anuais' para ver os números."
    current = ym_of(now, db, chat_id)
    start, rest = _extract_start(args, current)
    kind = installment_value_kind(rest)[0]  # antes de tirar o "10x": "10x de 300" é valor de cada uma
    n, rest = extract_installments(rest)
    if n is not None and not 1 <= n <= 12:
        return "Um gasto anual pode ter de 1 a 12 parcelas. " + EXAMPLE
    _, rest = installment_value_kind(rest)
    p = parse_parts(rest, now, db.known_cards(chat_id))
    desc = clean_description(p.description)
    fields = {}
    if n:
        fields["count"] = n
    if p.cents:
        fields["cents"] = p.cents * (n or old["count"]) if kind == "parcela" else p.cents
    if p.card:
        fields["card"] = p.card
    if desc and norm(desc) != norm(old["description"]):
        fields["description"] = desc
    # mesmo mês de antes: mantém o início, para não pular a vez que está em andamento
    if start is not None and (start - old["start_ym"]) % 12:
        fields["start_ym"] = start
    if not fields and start is None:
        return ("O que quer mudar? Ex:\n• alterar anual 1 3100  (valor total)\n"
                "• alterar anual 1 5x  (parcelas)\n• alterar anual 1 março  (mês em que começa)\n"
                "• alterar anual 1 nubank  (cartão)")
    new = db.update("annuals", chat_id, aid, **fields)
    return f"✏️ Gasto anual #{aid} alterado: {new['description']}\n" + changes_text([
        ("Nome", old["description"], new["description"]),
        ("Valor total", format_brl(old["cents"]), format_brl(new["cents"])),
        ("Parcelas", f"{old['count']}x", f"{new['count']}x"),
        ("Começa em", ym_label(_next_start(old, current)), ym_label(_next_start(new, current))),
        ("Cartão", old["card"] or "sem cartão", new["card"] or "sem cartão"),
    ])


def delete(db, chat_id, aid):
    row = db.delete_annual(chat_id, aid)
    if not row:
        return "Não encontrei esse gasto anual. Use 'anuais' para ver os números."
    return f"🗑️ Gasto anual #{row['id']} removido: {row['description']} · {format_brl(row['cents'])}/ano"
