"""Cérebro do agente: recebe texto, devolve a resposta. Não depende de canal.

O Telegram (ou, no futuro, o WhatsApp) só entrega o texto aqui e devolve a resposta.
"""
import json
import logging
import re
from datetime import date, datetime, time, timedelta

import requests

from . import annual, budget, config, finance, fuel, listing, reports, vision
from .categories import CATEGORIES, canon_category, display_category, infer_category, learn_key
from .config import TZ
from .cycle import get_cycle
from .db import Database
from .money import find_amount, format_brl
from .parser import (ParsedExpense, extract_due_day, extract_installments, installment_value_kind,
                     parse_expense, parse_parts)
from .textutil import norm

log = logging.getLogger("agente-gastos")

HELP = """💸 Agente de gastos

Registrar (qualquer ordem):
• mercado 87,50 crédito nubank
• uber 23,90 débito inter ontem
• aluguel 1.500 pix
• pizza 59,90 dinheiro 21:15
• farmácia 42 #saude  (força a categoria)
• 🎤 áudio: fale do mesmo jeito que escreveria
• 🧾 foto do cupom fiscal com o QR code (legenda opcional: crédito nubank)
• 📷 foto sem QR code: eu leio e você confirma com sim ou não

Abastecimento:
• gasolina 200 35L km 45200  (litros e km são opcionais)
• abastecimentos  (histórico e consumo em km/l)
• alterar 12 km 45200  |  alterar 12 35L

Compra parcelada (valor total):
• tv 3000 crédito nubank 10x

Orçamento e economia:
• fatura dia 1 fecha dia 25  (organiza tudo pela fatura do cartão)
• salario 5200 dia 5  (salário líquido e dia em que cai)
• orcamento  (sugestão: guardar 30% e dividir o resto)
• orcamento 40  (guardar 40%)  |  orcamento aplicar
• fixo aluguel 1500 dia 5  |  fixos
• parcela geladeira 350 8x nubank  (valor da parcela e quantas faltam)
• parcelas  (lista o que falta pagar)
• anual ipva 2980 3x fevereiro  |  anuais  (repetem todo ano)
• meta 1000  (quanto quer guardar por mês)
• economia  (projeção do mês e dos próximos 6)
Fixos, parcelas e anuais entram sozinhos na conta: não registre de novo como gasto.

Limites mensais:
• limite mercado 800
• limite total 4000
• limites  (lista)
• limite mercado 0  (remove)

Relatórios:
• resumo  |  resumo hoje  |  resumo semana
• resumo mes passado  |  resumo ano
• ultimos
• gastos  |  gastos tudo  |  gastos novembro  (lista completa)
• gastos nubank  |  gastos mercado mes passado

Alterar (só o que você escrever muda):
• alterar 12 95,90  |  alterar ultimo pix  |  alterar 12 #lazer
• alterar fixo 1 1600  |  alterar parcela 2 5x  |  alterar anual 1 3100
• alterar salario 5500  |  alterar meta 1200
• fixo/parcela com o mesmo nome atualiza o existente

Corrigir:
• apagar ultimo  |  apagar 12
• apagar fixo 3  |  apagar parcela 2  |  apagar anual 1
• categorias

Alertas automáticos aos 80% e 100% de cada limite."""

_LIMIT_FILLER = {"de", "da", "do", "para", "em", "no", "na"}
EDIT_WORDS = {"alterar", "editar", "corrigir", "mudar", "trocar", "atualizar"}
EDIT_TARGETS = {"ultimo", "ultima", "fixo", "fixos", "parcela", "parcelas", "anual", "anuais",
                "salario", "renda", "meta", "limite", "limites"}


YES_WORDS = {"sim", "s", "ok", "confirmar", "confirmo"}
NO_WORDS = {"nao", "n", "descartar", "cancelar"}


def handle_message(db: Database, chat_id: int, text: str, now: datetime | None = None) -> str:
    now = (now or datetime.now(TZ)).astimezone(TZ)
    clean = (text or "").strip().lstrip("﻿")
    if not clean:
        return HELP
    # "alterar parcelamento #10 …", "excluir registro 4": número com # e a palavra "registro"
    clean = re.sub(r"#(\d+)\b", r"\1", clean)
    clean = re.sub(r"(?i)^(\s*\w+[,.]?\s+)(?:o\s+|a\s+)?(?:registro|gasto|item|lan[cç]amento)\s+(?=\d)",
                   r"\1", clean)
    clean = re.sub(r"(?i)\bparcelamentos?\b(?=\s+\d)", "parcela", clean)

    # 'Alterar, salário...' -> pontuação colada nas palavras não atrapalha os comandos
    words = [w.strip(",.;:!?") for w in norm(clean).lstrip("/").split()]
    words = [w for w in words if w]
    first = words[0].split("@")[0] if words else ""
    rest = " ".join(words[1:])
    args = clean.split(None, 1)[1] if len(clean.split()) > 1 else ""  # texto original

    if first in ("start", "ajuda", "help", "comandos"):
        return HELP
    if first in YES_WORDS or first in NO_WORDS:
        reply = _answer_pending(db, chat_id, first in YES_WORDS, args, now)
        if reply:
            return reply
        if len(words) == 1:
            return "Não há nenhuma foto esperando confirmação."
    if first in ("abastecimentos", "abastecimento", "consumo") and not rest:
        return fuel.history(db, chat_id)
    if first in ("resumo", "relatorio"):
        period = rest if rest in ("hoje", "semana", "mes passado", "ano") else "mes"
        if period in ("mes", "mes passado"):  # panorama completo da fatura/mês
            return finance.panorama(db, chat_id, now, back=1 if period == "mes passado" else 0)
        return reports.summary(db, chat_id, period, now)
    if first in ("salario", "renda"):
        reply = finance.salary_command(db, chat_id, args)
        if find_amount(extract_due_day(args)[1]) and db.setting(chat_id, "salario"):
            reply += "\n\n" + budget.command(db, chat_id, "", now)  # salário novo: já sugere a divisão
        return reply
    if first in ("orcamento", "sugestao") or (first == "aplicar" and rest.startswith("orcamento")):
        return budget.command(db, chat_id, clean if first == "aplicar" else args, now)
    if first == "meta":
        return finance.goal_command(db, chat_id, args)
    if first in ("fatura", "ciclo"):
        return finance.invoice_command(db, chat_id, args, now)
    if first in ("economia", "projecao", "planejamento", "sobra"):
        return finance.plan(db, chat_id, now)
    if first == "fixos" or (first == "fixo" and not rest):
        return finance.fixed_list(db, chat_id)
    if first == "fixo":
        return finance.fixed_command(db, chat_id, args, now)
    if first in ("parcelas", "parcela"):
        return finance.installment_command(db, chat_id, args if first == "parcela" else "", now)
    if first in ("anual", "anuais"):
        return annual.command(db, chat_id, args, now)
    if first in EDIT_WORDS and (len(words) == 1 or words[1].isdigit() or words[1] in EDIT_TARGETS):
        return _edit(db, chat_id, clean, words, now) if len(words) > 1 else EDIT_HELP
    if first in ("apagar", "remover", "excluir") and len(words) == 3 and words[2].isdigit():
        if words[1] in ("fixo", "fixos"):
            return finance.delete_fixed(db, chat_id, int(words[2]))
        if words[1] in ("parcela", "parcelas", "parcelamento"):
            return finance.delete_installment(db, chat_id, int(words[2]))
        if words[1] in ("anual", "anuais"):
            return annual.delete(db, chat_id, int(words[2]))
    if ((first == "gastos" or (first in ("listar", "lista", "meus", "todos") and "gastos" in words))
            and not find_amount(clean)):  # "gastos com mercado 50" continua sendo um registro
        return listing.command(db, chat_id, clean, now)
    if first in ("ultimos", "extrato", "historico"):
        return reports.recent_list(db, chat_id)
    if first == "categorias":
        return "Categorias: " + ", ".join(
            display_category(k) for k in CATEGORIES if k != "total"
        ) + "\n\nCrie outras com #nome (ex: 'ração 120 #cachorro')."
    if first in ("remover", "apagar") and rest.startswith("limite"):
        return _limit_command(db, chat_id, "limite " + rest[len("limite"):] + " 0")
    if first in ("apagar", "desfazer", "excluir") and (rest in ("", "ultimo") or rest.isdigit()):
        return _delete(db, chat_id, rest)
    if first in ("limite", "limites"):
        return _limit_command(db, chat_id, clean.split(None, 1)[1] if len(clean.split()) > 1 else "")

    return _register(db, chat_id, clean, now)


def handle_voice(db: Database, chat_id: int, transcript: str, now: datetime | None = None) -> str:
    """Áudio já transcrito: normaliza números falados e trata como mensagem de texto."""
    from .speech import normalize_spoken

    if not transcript.strip():
        return "🎤 Não consegui entender o áudio. Tente falar mais perto do microfone."
    reply = handle_message(db, chat_id, normalize_spoken(transcript), now)
    return f"🎤 Entendi: “{transcript}”\n\n{reply}"


_PAY_WORD = {"credito": "crédito", "debito": "débito", "pix": "pix", "dinheiro": "dinheiro"}


def handle_receipt(db: Database, chat_id: int, rec, caption: str = "",
                   now: datetime | None = None) -> str:
    """Cupom fiscal lido (app.receipt.Receipt) -> gasto. A legenda da foto complementa:
    'crédito nubank', '#casa', '10x'…"""
    from .receipt import short_store

    now = (now or datetime.now(TZ)).astimezone(TZ)
    if rec is None:
        return ("🧾 Não achei o QR code do cupom na foto.\n"
                "Tire a foto mais de perto, com o QR code inteiro e nítido, ou digite o gasto "
                "(ex: mercado 87,50 crédito nubank).")
    dup = db.receipt_expense(chat_id, rec.key)
    if dup:
        return (f"🧾 Esse cupom já foi registrado: #{dup['id']} · {dup['description']} · "
                f"{format_brl(dup['cents'])}\nPara corrigir: alterar {dup['id']} …")
    store = short_store(rec.store)
    if not rec.cents:
        return (f"🧾 Li o cupom de {rec.store or 'CNPJ ' + rec.cnpj} ({rec.uf}), mas a Sefaz não "
                f"mostrou o valor agora.\nDigite o gasto: {store.lower()} 87,50 crédito nubank")

    # legenda primeiro: o que você escrever vale mais do que o que veio do cupom
    parts = [caption.strip(), store, format_brl(rec.cents)]
    if rec.ml:
        parts.append(f"{rec.ml / 1000:.3f}L")
    if rec.when:
        parts.append(f"{rec.when:%d/%m/%Y %H:%M}")
    if rec.pay_type and not parse_parts(caption, now).pay_type:  # legenda já diz? ela vale
        parts.append(_PAY_WORD[rec.pay_type])
    reply = _register(db, chat_id, " ".join(p for p in parts if p), now, is_fuel=bool(rec.ml))

    last = db.last_expense(chat_id)
    if reply.startswith("✅") and last:
        db.save_receipt(chat_id, rec.key, last["id"])
    elif not reply.startswith("💳"):
        return reply
    origin = rec.store or f"CNPJ {rec.cnpj}"
    return f"🧾 Cupom fiscal lido ({rec.uf}): {origin}\n\n{reply}"


# ---- foto: QR code e Sefaz primeiro (grátis); a IA só entra quando eles não resolvem
def handle_photo(db: Database, chat_id: int, path: str, caption: str = "",
                 now: datetime | None = None) -> str:
    from . import receipt

    now = (now or datetime.now(TZ)).astimezone(TZ)
    rec = receipt.parse_qr(receipt.read_qr(path) or "")
    if rec:  # a página da Sefaz traz loja, data e pagamento (e o valor, no QR comum)
        try:
            receipt.fetch(rec)
        except requests.RequestException as exc:
            log.warning("Sefaz indisponível: %s", exc)
    solved = rec and (rec.cents or db.receipt_expense(chat_id, rec.key))
    if solved or not vision.enabled():
        return handle_receipt(db, chat_id, rec, caption, now)

    usage_key = f"ia_fotos_{now:%Y%m}"  # conta única (chat 0): o limite protege a fatura da API
    used = db.setting(0, usage_key) or 0
    if used >= config.GEMINI_MAX_FOTOS_MES:
        return (handle_receipt(db, chat_id, rec, caption, now)
                + f"\n\nℹ️ A leitura por IA chegou ao limite de {config.GEMINI_MAX_FOTOS_MES} fotos no mês.")
    db.set_setting(0, usage_key, used + 1)
    try:
        reading = vision.read_photo(path, now)
    except vision.VisionError as exc:
        log.warning("Leitura por IA falhou: %s", exc)
        return (handle_receipt(db, chat_id, rec, caption, now)
                + "\n\nℹ️ A leitura por IA também falhou agora. Tente a foto de novo mais tarde.")
    return handle_reading(db, chat_id, reading, caption, rec.key if rec else None, now)


def handle_reading(db: Database, chat_id: int, reading, caption: str, receipt_key: str | None,
                   now: datetime) -> str:
    """Dados lidos pela IA: entram na fila e só viram gasto depois do 'sim'."""
    data = {**reading.as_dict(), "caption": caption.strip(), "key": receipt_key}
    if not _merge_reading(db, chat_id, data, "", now)[0].cents:
        if reading.km:
            return (f"📷 Li {fuel.format_km(reading.km)} no painel, mas não achei um valor.\n"
                    f"Para juntar ao último abastecimento: alterar ultimo km {reading.km}")
        return ("📷 Não consegui ler o valor nessa foto.\n"
                "Tente mais de perto e com boa luz, ou digite: mercado 87,50 crédito nubank")
    db.add_pending(chat_id, json.dumps(data), reports.to_utc_str(now))
    queue = _pending(db, chat_id, now)
    text = _preview(db, chat_id, queue[0], now)
    if len(queue) > 1:
        text = f"📥 Foto guardada. Há {len(queue)} esperando; confirme uma de cada vez.\n\n{text}"
    return text


def _pending(db: Database, chat_id: int, now: datetime):
    return db.pending(chat_id, reports.to_utc_str(now - timedelta(days=1)))


def _merge_reading(db: Database, chat_id: int, data: dict, extra: str, now: datetime):
    """Junta as fontes, da mais forte para a mais fraca: resposta ('sim crédito nubank'),
    legenda da foto, leitura da IA. Retorna (gasto, nº de parcelas, abastecimento)."""
    fuelish = bool(data["ml"]) or fuel.is_fuel(f"{extra} {data['caption']} {data['store'] or ''}")
    texts, n, gas = [], None, fuel.Fuel()
    for source in (extra, data["caption"]):
        times, rest = extract_installments(source)
        found, rest = fuel.extract_fuel(rest, force=fuelish)
        kind, rest = installment_value_kind(rest) if times else ("total", rest)
        p = parse_parts(rest, now, db.known_cards(chat_id))
        if times and p.cents and installment_value_kind(source)[0] == "parcela":
            p.cents *= times
        texts.append(p)
        n = n or times
        gas = fuel.Fuel(*(a if a is not None else b for a, b in
                          ((gas.ml, found.ml), (gas.km, found.km), (gas.price, found.price))))
    if gas.ml is None and gas.price is None:
        gas.ml = data["ml"]
    if gas.km is None:
        gas.km = data["km"]

    def pick(name, fallback=None):
        return next((v for v in (getattr(p, name) for p in texts) if v is not None), fallback)

    pay = pick("pay_type", data["pay_type"])
    card = pick("card", data["card"] if pay == data["pay_type"] else None)
    if card:
        card = parse_parts(f"crédito {card}", now, db.known_cards(chat_id)).card or card
    day = pick("day", date.fromisoformat(data["day"]) if data["day"] else None)
    hm = pick("hm") or (tuple(map(int, data["hm"].split(":"))) if data["hm"] else None)
    if data["store"]:
        from .receipt import short_store
        store = short_store(data["store"])
    else:
        store = "Abastecimento" if fuelish else "Compra"
    desc = pick("description", store)
    tag = pick("tag")
    category = tag or infer_category(desc, db.learned(chat_id))
    if category == "outros" and desc != store:
        category = infer_category(store, db.learned(chat_id))
    if category == "outros" and gas:
        category = "transporte"
    when = datetime.combine(day or now.date(), time(*(hm or (now.hour, now.minute))), tzinfo=TZ)
    expense = ParsedExpense(pick("cents", data["cents"]), desc, category, pay,
                            card if pay in ("credito", "debito", None) else None, when, tag is not None)
    return expense, n if n and n >= 2 else None, gas


def _preview(db: Database, chat_id: int, row, now: datetime) -> str:
    p, n, gas = _merge_reading(db, chat_id, json.loads(row["payload"]), "", now)
    out = ["📷 Li na foto. Confira:",
           f"{p.description} · {format_brl(p.cents)}" + (f" em {n}x" if n else ""),
           f"{display_category(p.category)} · {reports.pay_label(p.pay_type, p.card)} · {p.when:%d/%m/%Y %H:%M}"]
    if gas and not n:
        warning = fuel.complete(gas, p.cents)
        if gas.ml or gas.km:
            out.append(fuel.describe(gas.ml, gas.km, p.cents))
        if warning:
            out.append(warning)
    out += ["", "Responda sim para registrar ou não para descartar.",
            "Dá para corrigir junto: sim 45,90  |  sim crédito nubank  |  sim ontem"]
    return "\n".join(out)


def _answer_pending(db: Database, chat_id: int, yes: bool, extra: str, now: datetime) -> str | None:
    """'sim …' ou 'não' para a foto mais antiga da fila. None se não houver nenhuma."""
    queue = _pending(db, chat_id, now)
    if not queue:
        return None
    data = json.loads(queue[0]["payload"])
    if yes:
        p, n, gas = _merge_reading(db, chat_id, data, extra, now)
        if n:
            pay = " ".join(x for x in (_PAY_WORD.get(p.pay_type), p.card) if x)
            reply = finance.register_purchase(
                db, chat_id, f"{p.description} {format_brl(p.cents)} {pay} {n}x {p.when:%d/%m/%Y}", n, now)
        else:
            reply = _save_expense(db, chat_id, p, now, gas)
            if data["key"]:
                db.save_receipt(chat_id, data["key"], db.last_expense(chat_id)["id"])
    else:
        reply = "🗑️ Foto descartada. Nada foi registrado."
    db.delete_pending(chat_id, queue[0]["id"])
    if len(queue) > 1:
        reply += "\n\n— Próxima foto —\n" + _preview(db, chat_id, queue[1], now)
    return reply


def _register(db: Database, chat_id: int, text: str, now: datetime, is_fuel: bool = False) -> str:
    gas, text = fuel.extract_fuel(text, force=is_fuel)
    if gas and not parse_parts(text, now).cents and fuel.total_cents(gas):
        text += " " + format_brl(fuel.total_cents(gas))  # "40 litros a 3,99 o litro"
    n, without_n = extract_installments(text)
    if not n:
        # "Celular 15 Pro crédito Inter": nome de um parcelamento + só o cartão -> atualiza o cartão
        inst, rest = finance.find_open_installment_by_name(db, chat_id, text, now)
        if inst and not find_amount(rest) and parse_parts(rest, now, db.known_cards(chat_id)).card:
            return ("Entendi como o cartão do parcelamento existente.\n"
                    + finance.edit_installment(db, chat_id, inst["id"], rest, now))
    if n and n >= 2:
        reply = finance.register_purchase(db, chat_id, text, n, now)
        if reply:
            return reply
    elif n == 1:
        text = without_n

    p = parse_expense(text, now, db.known_cards(chat_id), db.learned(chat_id))
    if p is None:
        return ("Não achei o valor 🤔 Exemplo: mercado 87,50 crédito nubank\n"
                "Digite 'ajuda' para ver tudo.")
    if gas and p.category == "outros":
        p.category = "transporte"
    return _save_expense(db, chat_id, p, now, gas)


def _save_expense(db: Database, chat_id: int, p: ParsedExpense, now: datetime,
                  gas: fuel.Fuel | None = None) -> str:
    ts = reports.to_utc_str(p.when)
    exp_id = db.add_expense(chat_id, ts, p.cents, p.description, p.category, p.pay_type, p.card)

    if p.explicit_category:
        key = learn_key(p.description)
        if key:
            db.learn(chat_id, key, p.category)

    cat_name = display_category(p.category)
    out = [
        f"✅ Registrado #{exp_id}",
        f"{p.description} · {format_brl(p.cents)}",
        f"{cat_name} · {reports.pay_label(p.pay_type, p.card)} · {p.when:%d/%m %H:%M}",
    ]
    if gas:
        warning = fuel.complete(gas, p.cents)
        if gas.ml or gas.km is not None:
            db.save_fuel(chat_id, exp_id, gas.ml, gas.km)
            out.extend(fuel.report_lines(db, chat_id, exp_id))
        if warning:
            out.append(warning)

    spent = reports.month_total(db, chat_id, p.when, p.category)
    limit = db.limits(chat_id).get(p.category)
    cycle = get_cycle(db, chat_id)
    where = cycle.short(cycle.ym_of(p.when))  # "no mês" ou "na fatura jan/2027"
    out.append("")
    if limit:
        out.append(f"{cat_name} {where}: {format_brl(spent)} de {format_brl(limit)} "
                   f"({spent / limit * 100:.0f}%)")
    else:
        out.append(f"{cat_name} {where}: {format_brl(spent)}")

    if cycle.ym_of(p.when) == cycle.ym_of(now):
        out.extend(reports.limit_alerts(db, chat_id, p.category, p.when))
    if p.pay_type in ("credito", "debito") and not p.card:
        out.append("ℹ️ Sem nome do cartão. Ex: 'crédito nubank'.")
    return "\n".join(out)


EDIT_HELP = """O que quer alterar? Exemplos:
• alterar 12 95,90  (valor do gasto #12)
• alterar ultimo pix  |  alterar 12 crédito inter  |  alterar 12 #lazer  |  alterar 12 ontem
• alterar 12 35L km 45200  (litros e km do abastecimento)
• alterar fixo 1 1600  |  alterar fixo 1 dia 10
• alterar parcela 2 380  |  alterar parcela 2 5x  (faltam 5)
• alterar anual 1 3100  |  alterar anual 1 março
• alterar salario 5500  |  alterar meta 1200  |  alterar limite mercado 900
Os números aparecem em: ultimos, fixos, parcelas, anuais."""


def _edit(db: Database, chat_id: int, clean: str, words: list[str], now: datetime) -> str:
    original = [w for w in clean.split() if w.strip(",.;:!?")]  # alinhado com 'words'
    target = words[1]
    # salário, meta e limite: o próprio comando já substitui o valor
    if target in ("salario", "renda", "meta", "limite", "limites"):
        return handle_message(db, chat_id, " ".join(original[1:]), now)
    if target in ("fixo", "fixos", "parcela", "parcelas", "anual", "anuais"):
        if len(words) < 3 or not words[2].isdigit():
            return EDIT_HELP
        args = " ".join(original[3:])
        if target.startswith("fixo"):
            return finance.edit_fixed(db, chat_id, int(words[2]), args, now)
        if target.startswith("anua"):
            return annual.edit(db, chat_id, int(words[2]), args, now)
        return finance.edit_installment(db, chat_id, int(words[2]), args, now)
    if target.isdigit():
        exp_id = int(target)
    elif target in ("ultimo", "ultima"):
        last = db.last_expense(chat_id)
        if not last:
            return "Nenhum gasto registrado ainda."
        exp_id = last["id"]
    else:
        return EDIT_HELP
    return _edit_expense(db, chat_id, exp_id, " ".join(original[2:]), now)


def _edit_expense(db: Database, chat_id: int, exp_id: int, args: str, now: datetime) -> str:
    old = db.get("expenses", chat_id, exp_id)
    if not old:
        return "Não encontrei esse gasto. Use 'ultimos' para ver os números."
    old_gas = db.fuel_of(chat_id, exp_id)
    gas, args = fuel.extract_fuel(args, force=bool(old_gas) or old["category"] == "transporte"
                                  or fuel.is_fuel(old["description"]))
    p = parse_parts(args, now, db.known_cards(chat_id))
    desc = finance.clean_description(p.description)

    fields = {}
    if p.cents:
        fields["cents"] = p.cents
    if p.pay_type:
        fields["pay_type"] = p.pay_type
        if p.pay_type not in ("credito", "debito"):
            fields["card"] = None  # pix/dinheiro/boleto não têm cartão
    if p.card:
        fields["card"] = p.card
    if desc and norm(desc) != norm(old["description"]):
        fields["description"] = desc
        if not p.tag:
            fields["category"] = infer_category(desc, db.learned(chat_id))
    if p.tag:
        fields["category"] = p.tag
        key = learn_key(desc or old["description"])
        if key:
            db.learn(chat_id, key, p.tag)
    if p.day or p.hm:
        old_dt = reports.from_utc_str(old["ts_utc"])
        day = p.day or old_dt.date()
        h, m = p.hm or (old_dt.hour, old_dt.minute)
        fields["ts_utc"] = reports.to_utc_str(datetime.combine(day, time(h, m), tzinfo=TZ))
    if not fields and not gas:
        return EDIT_HELP

    new = db.update("expenses", chat_id, exp_id, **fields)
    gas_changes, gas_warning = [], None
    if gas:
        gas_warning = fuel.complete(gas, new["cents"])
        if gas.ml or gas.km is not None:
            db.save_fuel(chat_id, exp_id, gas.ml, gas.km)
            saved = db.fuel_of(chat_id, exp_id)
            before = old_gas or {"ml": None, "km": None}
            gas_changes = [("Litros", fuel.format_liters(before["ml"]), fuel.format_liters(saved["ml"])),
                           ("Km", fuel.format_km(before["km"]), fuel.format_km(saved["km"]))]
    old_dt, new_dt = reports.from_utc_str(old["ts_utc"]), reports.from_utc_str(new["ts_utc"])
    out = [f"✏️ Gasto #{exp_id} alterado: {new['description']}", finance.changes_text([
        ("Descrição", old["description"], new["description"]),
        ("Valor", format_brl(old["cents"]), format_brl(new["cents"])),
        ("Categoria", display_category(old["category"]), display_category(new["category"])),
        ("Pagamento", reports.pay_label(old["pay_type"], old["card"]),
         reports.pay_label(new["pay_type"], new["card"])),
        ("Data", f"{old_dt:%d/%m %H:%M}", f"{new_dt:%d/%m %H:%M}"),
        *gas_changes,
    ])]
    if gas or (old_gas and p.cents):
        out.extend(fuel.report_lines(db, chat_id, exp_id))
    if gas_warning:
        out.append(gas_warning)
    if get_cycle(db, chat_id).ym_of(new_dt) == get_cycle(db, chat_id).ym_of(now):
        alerts = reports.limit_alerts(db, chat_id, new["category"], new_dt)
        if alerts:
            out.append("")
            out.extend(alerts)
    return "\n".join(out)


def _delete(db: Database, chat_id: int, rest: str) -> str:
    if rest.isdigit():
        row = db.delete_expense(chat_id, int(rest))
    else:
        last = db.last_expense(chat_id)
        row = db.delete_expense(chat_id, last["id"]) if last else None
    if not row:
        return "Não encontrei esse gasto. Use 'ultimos' para ver os números."
    return f"🗑️ Apagado #{row['id']}: {row['description']} · {format_brl(row['cents'])}"


def _limit_command(db: Database, chat_id: int, args: str) -> str:
    args = args.strip()
    if not args:
        limits = db.limits(chat_id)
        if not limits:
            return "Nenhum limite definido. Ex: limite mercado 800"
        now = datetime.now(TZ)
        lines = ["🎯 Limites mensais:"]
        for cat, cents in sorted(limits.items()):
            spent = reports.month_total(db, chat_id, now, None if cat == "total" else cat)
            lines.append(f"{display_category(cat)}: {format_brl(spent)} / {format_brl(cents)} "
                         f"{reports.bar(spent / cents * 100)} {spent / cents * 100:.0f}%")
        return "\n".join(lines)

    found = find_amount(args)
    name_part = args if not found else args[: found[1][0]] + " " + args[found[1][1]:]
    name_words = [w for w in name_part.split() if norm(w) not in _LIMIT_FILLER]
    if not name_words:
        return "Qual categoria? Ex: limite mercado 800"
    cat = canon_category(" ".join(name_words))

    if not found:
        cur = db.limits(chat_id).get(cat)
        return (f"{display_category(cat)}: limite de {format_brl(cur)}" if cur
                else f"{display_category(cat)}: sem limite. Ex: limite {name_words[0]} 800")

    cents = found[0]
    if cents == 0:
        ok = db.remove_limit(chat_id, cat)
        return f"Limite de {display_category(cat)} removido." if ok else "Esse limite não existia."
    db.set_limit(chat_id, cat, cents)
    return f"🎯 Limite de {display_category(cat)} definido: {format_brl(cents)} por mês."
