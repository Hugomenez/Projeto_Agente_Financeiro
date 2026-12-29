"""Sugestão de orçamento a partir do salário: primeiro separa o que vai ser guardado (30% ou mais),
depois desconta fixos e parcelas e divide o que sobra entre as categorias do dia a dia.

  orcamento             sugestão guardando 30%
  orcamento 40          sugestão guardando 40%
  orcamento aplicar     transforma a sugestão em meta de economia e limites por categoria
"""
import re
from dataclasses import dataclass
from datetime import timedelta

from .categories import display_category
from .cycle import get_cycle
from .db import Database
from .finance import HISTORY_MONTHS, annual_due, commitments, ym_of
from .money import format_brl
from .reports import from_utc_str, to_utc_str, ym_total
from .textutil import norm

MIN_SAVE_PCT = 30
MAX_SAVE_PCT = 90
# Sem histórico: como dividir o dinheiro do dia a dia (soma 100)
DEFAULT_SHARES = {"mercado": 35, "transporte": 20, "alimentacao": 15, "lazer": 10, "saude": 8,
                  "compras": 7, "outros": 5}
# Num aperto, estas são preservadas e o corte começa pelas outras
ESSENTIAL = {"mercado", "transporte", "saude", "moradia", "educacao", "pet"}
FLEX_FLOOR = 0.3  # nem o supérfluo cai a menos de 30% do que é hoje: orçamento irreal não é seguido

START_TOLERANCE = 5   # começou a registrar até o 5º dia seguinte ao início: o período conta como completo
MIN_DAYS = 14         # sem período completo, a partir de quantos dias de registro dá para projetar
OTHERS_WARNING = 0.2  # fração em "Outros" a partir da qual a divisão fica pouco confiável


@dataclass
class Budget:
    salary: int
    pct: int                  # % do salário pedido para guardar
    save: int                 # valor a guardar
    fixed: int
    installments: int
    annual: int               # gastos anuais que caem neste período
    pool: int                 # sobra para o dia a dia (pode ser negativa)
    average: dict[str, int]   # média mensal por categoria; vazio = sem histórico
    periods: int              # meses (ou faturas) completos usados na média
    days: int                 # sem período completo: dias de registro usados na projeção
    split: dict[str, int]

    @property
    def slack(self) -> int:
        return self.pool - sum(self.split.values())


def _averages(db: Database, chat_id: int, ym: int, now) -> tuple[dict[str, int], int, int]:
    """(gasto mensal por categoria, períodos completos usados, dias usados na projeção).

    O período em que o uso do bot começou só conta se foi registrado quase desde o início: pela
    metade, ele puxaria a média para baixo. Sem nenhum completo, projeta os dias já registrados.
    """
    first = db.first_expense_ts(chat_id)
    if not first:
        return {}, 0, 0
    first = from_utc_str(first)
    cycle, totals, periods = get_cycle(db, chat_id), {}, 0

    def add(start, end):
        rows = db.between(chat_id, to_utc_str(start), to_utc_str(end))
        for r in rows:
            totals[r["category"]] = totals.get(r["category"], 0) + r["cents"]
        return bool(rows)

    for k in range(1, HISTORY_MONTHS + 1):
        start, end = cycle.bounds(ym - k)
        if start + timedelta(days=START_TOLERANCE) > first:
            periods += add(start, end)
    if periods:
        return {c: round(v / periods) for c, v in totals.items()}, periods, 0

    start, end = cycle.bounds(ym)
    since = max(first, cycle.bounds(ym - HISTORY_MONTHS)[0])
    days = (now.date() - since.date()).days + 1
    if days < MIN_DAYS or not add(since, now + timedelta(seconds=1)):
        return {}, 0, 0
    length = (end.date() - start.date()).days
    return {c: round(v * length / days) for c, v in totals.items()}, 0, days


def split_pool(pool: int, average: dict[str, int]) -> dict[str, int]:
    """Divide a sobra entre as categorias. Nunca passa de 'pool'; o resto vira folga."""
    if pool <= 0:
        return {}
    if not average:
        raw = {c: pool * share / 100 for c, share in DEFAULT_SHARES.items()}
    elif sum(average.values()) <= pool:
        raw = dict(average)  # já cabe: mantém os hábitos e deixa a diferença como folga
    else:
        essential = sum(v for c, v in average.items() if c in ESSENTIAL)
        flexible = sum(average.values()) - essential
        for_flexible = max(pool - essential, min(flexible, pool) * FLEX_FLOOR)
        for_essential = min(essential, pool - for_flexible)
        raw = {c: v * (for_essential / essential if c in ESSENTIAL else for_flexible / flexible)
               for c, v in average.items()}
    step = 1000 if pool >= 50_000 else 100  # arredonda para baixo: de R$ 10 em R$ 10
    rounded = {c: int(v) // step * step for c, v in raw.items()}
    return {c: v for c, v in sorted(rounded.items(), key=lambda kv: -kv[1]) if v > 0}


def build(db: Database, chat_id: int, now, pct: int | None = None) -> Budget:
    salary = db.setting(chat_id, "salario")
    ym = ym_of(now, db, chat_id)
    save = -(-salary * (pct or MIN_SAVE_PCT) // 100)  # arredonda para cima: nunca menos que o mínimo
    if pct is None:  # meta maior que 30% já cadastrada continua valendo
        save = min(max(save, db.setting(chat_id, "meta") or 0), salary)
    fixed, installments, _ = commitments(db, chat_id, ym)
    annual, _ = annual_due(db, chat_id, ym)
    pool = salary - save - fixed - installments - annual
    average, periods, days = _averages(db, chat_id, ym, now)
    return Budget(salary, round(save / salary * 100), save, fixed, installments, annual, pool, average, periods,
                  days, split_pool(pool, average))


def command(db: Database, chat_id: int, args: str, now) -> str:
    words = norm(args).replace("%", " ").split()
    apply = any(w.startswith("aplic") for w in words)
    number = next((int(w) for w in words if re.fullmatch(r"\d{1,3}", w)), None)
    if not db.setting(chat_id, "salario"):
        return ("Para sugerir um orçamento, preciso do seu salário líquido.\n"
                "Ex: salario 5200 dia 5\n\n"
                "Cadastre também os fixos (fixo aluguel 1500 dia 5) e as parcelas "
                "(parcela geladeira 350 8x) para a conta ficar certa.")
    if number is not None and not MIN_SAVE_PCT <= number <= MAX_SAVE_PCT:
        return (f"A sugestão guarda de {MIN_SAVE_PCT}% a {MAX_SAVE_PCT}% do salário. "
                "Ex: orcamento 35")
    b = build(db, chat_id, now, number)
    if b.pool <= 0:
        return _does_not_fit(b)
    return _apply(db, chat_id, b) if apply else _describe(db, chat_id, b, now, number)


def _header(b: Budget) -> list[str]:
    def pct(v):
        return f"({v / b.salary * 100:.0f}%)"

    return [f"Salário líquido: {format_brl(b.salary)}",
            f"🐷 Guardar: {format_brl(b.save)} {pct(b.save)}",
            f"📌 Fixos: {format_brl(b.fixed)} {pct(b.fixed)}",
            f"💳 Parcelas: {format_brl(b.installments)} {pct(b.installments)}",
            *([f"🗓️ Anuais: {format_brl(b.annual)} {pct(b.annual)}"] if b.annual else [])]


def _does_not_fit(b: Budget) -> str:
    committed = b.fixed + b.installments + b.annual
    out = ["🧮 Sugestão de orçamento", ""] + _header(b) + [""]
    if committed >= b.salary:
        out.append(f"🚨 Fixos e parcelas passam do salário ou o consomem inteiro ({format_brl(committed)}).")
    else:
        out.append(f"🚨 Guardando {b.pct}%, não sobra nada para mercado, transporte e o resto do mês.")
        out.append(f"Sem guardar nada, sobrariam {format_brl(b.salary - committed)}.")
    out.append("O caminho é reduzir os compromissos: veja 'fixos' e 'parcelas' e evite compra "
               "parcelada nova até uma delas acabar.")
    return "\n".join(out)


def _describe(db: Database, chat_id: int, b: Budget, now, number: int | None) -> str:
    cycle = get_cycle(db, chat_id)
    word = "fatura(s)" if cycle.is_invoice else "mês(es)"
    out = ["🧮 Sugestão de orçamento", ""] + _header(b)
    out += [f"🛍️ Dia a dia: {format_brl(b.pool)} ({b.pool / b.salary * 100:.0f}%)", "", "Divisão do dia a dia:"]
    for cat, cents in b.split.items():
        line = f"{display_category(cat)}: {format_brl(cents)}"
        if b.average.get(cat, 0) - cents >= 1000:  # diferença só de arredondamento não é corte
            line += f"  (hoje {format_brl(b.average[cat])})"
        out.append(line)
    if b.slack > 0:
        out.append(f"🛟 Folga para imprevistos: {format_brl(b.slack)}")
    out.append("")
    if b.average:
        total = sum(b.average.values())
        if b.days:
            out.append(f"Projetado dos seus {b.days} dias de registro: {format_brl(total)} por mês no dia a dia. "
                       "Fica mais certo quando fechar um mês completo.")
        else:
            out.append(f"Baseado na sua média de {b.periods} {word}: {format_brl(total)} no dia a dia.")
        if total > b.pool:
            out.append(f"✂️ Para caber, corte {format_brl(total - b.pool)} por mês, começando pelo que não é essencial.")
    else:
        out.append(f"Ainda não há {MIN_DAYS} dias de gastos registrados: usei uma divisão padrão. "
                   "Com o seu histórico, a sugestão passa a seguir os seus hábitos.")
    out += _others_warning(db, chat_id, b, now)
    spent = ym_total(db, chat_id, cycle.ym_of(now))
    if spent:
        out.append(f"Já gasto {cycle.short(cycle.ym_of(now))}: {format_brl(spent)} de {format_brl(b.pool)}.")
    if not b.fixed:
        out.append("⚠️ Nenhum fixo cadastrado. Se paga aluguel ou contas, cadastre antes: fixo aluguel 1500 dia 5")
    suffix = f" {number}" if number else ""
    out += ["", f"Para usar como meta e limites: orcamento{suffix} aplicar",
            "Para guardar mais: orcamento 40"]
    return "\n".join(out)


def _others_warning(db: Database, chat_id: int, b: Budget, now) -> list[str]:
    """Muito gasto sem categoria: mostra os maiores, já com o comando para corrigir."""
    others = b.average.get("outros", 0)
    if not others or others < sum(b.average.values()) * OTHERS_WARNING:
        return []
    start = get_cycle(db, chat_id).bounds(ym_of(now, db, chat_id) - HISTORY_MONTHS)[0]
    rows = [r for r in db.between(chat_id, to_utc_str(start), to_utc_str(now + timedelta(seconds=1)))
            if r["category"] == "outros"]
    rows.sort(key=lambda r: -r["cents"])
    out = [f"⚠️ {others / sum(b.average.values()) * 100:.0f}% dos gastos estão em Outros, "
           "e isso distorce a divisão. Os maiores:"]
    out += [f"   • #{r['id']} {r['description']}: {format_brl(r['cents'])}" for r in rows[:3]]
    out.append(f"   Para corrigir: alterar {rows[0]['id']} #mercado")
    return out


def _apply(db: Database, chat_id: int, b: Budget) -> str:
    old_goal, old = db.setting(chat_id, "meta"), db.limits(chat_id)
    db.set_setting(chat_id, "meta", b.save)
    new = {**b.split, "total": b.pool}
    out = ["✅ Orçamento aplicado", ""]

    def change(before, after):
        return (f"{format_brl(before)} → {format_brl(after)}" if before and before != after
                else format_brl(after))

    out.append(f"🎯 Meta de economia: {change(old_goal, b.save)}")
    for cat, cents in new.items():
        db.set_limit(chat_id, cat, cents)
        name = "🛍️ Total do dia a dia" if cat == "total" else display_category(cat)
        out.append(f"{name}: {change(old.get(cat), cents)}")
    kept = [display_category(c) for c in old if c not in new]
    if kept:
        out.append(f"\nLimites antigos mantidos: {', '.join(kept)}")
    out += ["", "Aviso quando um limite chegar a 80% e a 100%.",
            "Ajuste o que quiser: limite lazer 300",
            "Refaça quando o salário, um fixo ou uma parcela mudar: orcamento"]
    return "\n".join(out)
