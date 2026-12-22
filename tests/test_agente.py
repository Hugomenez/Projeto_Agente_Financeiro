from datetime import datetime

import pytest

from app.config import TZ
from app.db import Database
from app.money import find_amount, format_brl
from app.parser import parse_expense
from app.service import handle_message

NOW = datetime(2026, 11, 25, 18, 40, tzinfo=TZ)
CHAT = 42


@pytest.fixture
def db(tmp_path):
    return Database(str(tmp_path / "t.db"))


def test_valores():
    assert find_amount("mercado 87,50")[0] == 8750
    assert find_amount("aluguel 1.500")[0] == 150000
    assert find_amount("tv R$ 1.299,90")[0] == 129990
    assert find_amount("uber 99 23,90")[0] == 2390
    assert find_amount("cafe 8.5")[0] == 850
    assert find_amount("sem valor aqui") is None
    assert format_brl(123456) == "R$ 1.234,56"


def test_parser_credito_com_banco():
    p = parse_expense("mercado 87,50 crédito nubank", NOW)
    assert (p.cents, p.category, p.pay_type, p.card) == (8750, "mercado", "credito", "Nubank")
    assert p.description == "Mercado"


def test_parser_ontem_debito():
    p = parse_expense("uber 99 23,90 débito inter ontem", NOW)
    assert (p.cents, p.category, p.pay_type, p.card) == (2390, "transporte", "debito", "Inter")
    assert p.when.day == 24


def test_parser_pix_e_hora():
    p = parse_expense("pizza R$ 59,90 dinheiro 21:15", NOW)
    assert p.cents == 5990 and p.pay_type == "dinheiro"
    assert (p.when.hour, p.when.minute) == (21, 15)
    assert parse_expense("aluguel 1.500 pix", NOW).category == "moradia"


def test_parser_cartao_desconhecido_e_tag():
    p = parse_expense("pão de queijo 12 crédito bradesco", NOW)
    assert p.description == "Pão de queijo" and p.card == "Bradesco"
    p = parse_expense("ração 120 crédito carrefourcard #pet", NOW)
    assert p.category == "pet" and p.card == "Carrefourcard"
    assert parse_expense("só texto", NOW) is None


def test_registro_e_resposta(db):
    r = handle_message(db, CHAT, "mercado 87,50 crédito nubank", NOW)
    assert "✅ Registrado #1" in r and "R$ 87,50" in r and "Nubank" in r


def test_alerta_80_e_100(db):
    handle_message(db, CHAT, "limite mercado 100", NOW)
    r1 = handle_message(db, CHAT, "mercado 85 débito inter", NOW)
    assert "⚠️" in r1 and "85%" in r1
    r2 = handle_message(db, CHAT, "mercado 30 pix", NOW)
    assert "🚨" in r2 and "R$ 15,00 acima" in r2


def test_limite_total_e_remocao(db):
    handle_message(db, CHAT, "limite total 100", NOW)
    r = handle_message(db, CHAT, "lazer 90 pix", NOW)
    assert "Total do mês" in r and "⚠️" in r
    assert "removido" in handle_message(db, CHAT, "limite total 0", NOW)


def test_resumo(db):
    handle_message(db, CHAT, "limite mercado 500", NOW)
    handle_message(db, CHAT, "mercado 100 crédito nubank", NOW)
    handle_message(db, CHAT, "uber 30 pix", NOW)
    r = handle_message(db, CHAT, "resumo", NOW)
    assert "R$ 130,00" in r and "Mercado" in r and "Crédito · Nubank" in r
    assert "Projeção" in r


def test_virada_de_mes_usa_fuso_brasil(db):
    # 30/11 23:30 (UTC-3) já é 01/12 em UTC: tem que contar em novembro
    dec = datetime(2026, 12, 2, 10, 0, tzinfo=TZ)
    handle_message(db, CHAT, "mercado 50 pix 30/11 23:30", dec)
    assert "R$ 50,00" in handle_message(db, CHAT, "resumo mes passado", dec)
    assert "Nenhum gasto" in handle_message(db, CHAT, "resumo", dec)


def test_data_futura_vira_ano_anterior():
    p = parse_expense("mercado 50 pix 30/11", NOW)
    assert p.when.year == 2025


def test_apagar_e_aprender(db):
    handle_message(db, CHAT, "mercado 10 pix", NOW)
    assert "Apagado #1" in handle_message(db, CHAT, "apagar ultimo", NOW)
    handle_message(db, CHAT, "xicara 20 pix #lazer", NOW)
    assert "Lazer" in handle_message(db, CHAT, "xicara 15 pix", NOW)


def test_salario_e_meta(db):
    assert "R$ 5.200,00" in handle_message(db, CHAT, "salário 5.200", NOW)
    assert "R$ 5.200,00" in handle_message(db, CHAT, "salario", NOW)
    assert "R$ 1.000,00" in handle_message(db, CHAT, "meta 1000", NOW)
    assert "removido" in handle_message(db, CHAT, "meta 0", NOW)


def test_fixos(db):
    r = handle_message(db, CHAT, "fixo aluguel 1500 dia 5", NOW)
    assert "Fixo #1" in r and "dia 5" in r and "R$ 1.500,00" in r
    handle_message(db, CHAT, "fixo internet 99,90", NOW)
    assert "R$ 1.599,90" in handle_message(db, CHAT, "fixos", NOW)
    assert "removido" in handle_message(db, CHAT, "apagar fixo 2", NOW)
    assert "R$ 1.500,00/mês" in handle_message(db, CHAT, "fixos", NOW)
    assert "Nenhum gasto registrado" in handle_message(db, CHAT, "ultimos", NOW)


def test_parcela_existente(db):
    r = handle_message(db, CHAT, "parcela geladeira 350 8x nubank", NOW)
    assert "faltam 8 (até jun/2027)" in r and "Nubank" in r
    # dois meses depois faltam 6
    jan = datetime(2027, 1, 10, 12, 0, tzinfo=TZ)
    assert "faltam 6" in handle_message(db, CHAT, "parcelas", jan)
    # depois da última não aparece mais
    jul = datetime(2027, 7, 1, 12, 0, tzinfo=TZ)
    assert "Nenhuma parcela" in handle_message(db, CHAT, "parcelas", jul)


def test_compra_parcelada_valor_total(db):
    r = handle_message(db, CHAT, "tv 3000 crédito nubank 10x", NOW)
    assert "10x de R$ 300,00" in r and "Entendi R$ 3.000,00 como o valor total" in r and "ago/2027" in r
    assert "Nenhum gasto registrado" in handle_message(db, CHAT, "ultimos", NOW)
    assert "apagar parcela" in handle_message(db, CHAT, "parcelas", NOW)
    assert "removida" in handle_message(db, CHAT, "apagar parcela 1", NOW)


@pytest.mark.parametrize("msg, per, n, desc", [
    # as duas mensagens reais que foram registradas errado (valor da parcela dividido)
    ("Notebook dell inspiron 329 restando ainda 20x", 32900, 20, "Notebook dell inspiron"),
    ("Celular 15 Pro 580 por mes restando 7x", 58000, 7, "Celular 15 Pro"),
    # outras formas de dizer "valor da parcela"
    ("tv 10x de 300 crédito nubank", 30000, 10, "Tv"),
    ("geladeira parcela de 350 faltam 8 parcelas", 35000, 8, "Geladeira"),
    ("curso 199,90 ao mês 12x", 19990, 12, "Curso"),
    ("sofá 450 cada 6x", 45000, 6, "Sofá"),
    # valor total
    ("tv 3000 em 10x", 30000, 10, "Tv"),
    ("notebook total 6580 restando 20x", 32900, 20, "Notebook"),
    ("celular 2400 à vista em 12x", 20000, 12, "Celular"),
])
def test_parcela_ou_total(db, msg, per, n, desc):
    r = handle_message(db, CHAT, msg, NOW)
    row = db.installments(CHAT)[-1]
    assert (row["cents"], row["count"], row["description"]) == (per, n, desc), r


def test_bancos_de_duas_palavras():
    p = parse_expense("notebook 329 crédito mercado pago", NOW)
    assert (p.card, p.category, p.description) == ("Mercado Pago", "outros", "Notebook")
    assert parse_expense("iphone 580 crédito Banco Inter", NOW).card == "Inter"
    assert parse_expense("mercado 50 pix", NOW).category == "mercado"  # 'mercado' sozinho segue igual


def test_banco_mais_nome(db):
    assert parse_expense("tv 300 crédito banco santander", NOW).description == "Tv"
    assert parse_expense("tv 300 crédito banco itaú", NOW).card == "Itaú"
    assert parse_expense("banco de madeira 200 pix", NOW).description == "Banco de madeira"
    handle_message(db, CHAT, "Go pro 10x de 165", NOW)
    r = handle_message(db, CHAT, "alterar parcela 1 cartão de crédito banco santander", NOW)
    assert "sem cartão → Santander" in r and "Nome" not in r


def test_alterar_cartao_da_parcela(db):
    handle_message(db, CHAT, "Notebook dell inspiron 329 restando ainda 20x", NOW)
    r = handle_message(db, CHAT, "alterar parcela 1 credito Mercado Pago", NOW)
    assert "sem cartão → Mercado Pago" in r


def test_parcela_mensagem_explica_e_corrige(db):
    r = handle_message(db, CHAT, "Notebook dell inspiron 329 restando ainda 20x", NOW)
    assert "Entendi R$ 329,00 como o valor de cada parcela" in r and "20x de R$ 329,00 = R$ 6.580,00" in r
    # se fosse o total, dá para corrigir:
    r = handle_message(db, CHAT, "alterar parcela 1 total 6580", NOW)
    assert "R$ 329,00" in r and "Nada mudou" in r
    r = handle_message(db, CHAT, "alterar parcela 1 total 3290", NOW)
    assert "R$ 329,00 → R$ 164,50" in r and "R$ 6.580,00 → R$ 3.290,00" in r
    r = handle_message(db, CHAT, "alterar parcela 1 329 por mês", NOW)
    assert "R$ 164,50 → R$ 329,00" in r
    # comando 'parcela' com total
    handle_message(db, CHAT, "parcela iphone total 4060 7x", NOW)
    assert db.installments(CHAT)[-1]["cents"] == 58000


def test_ciclo_da_fatura():
    from datetime import date

    from app.cycle import Cycle
    jan27, fev27, dez26 = 2027 * 12 + 0, 2027 * 12 + 1, 2026 * 12 + 11
    c = Cycle(due_day=1)                       # vence dia 1, fecha 7 dias antes
    assert c.ym_of(date(2026, 11, 24)) == dez26
    assert c.ym_of(date(2026, 11, 25)) == jan27
    assert c.ym_of(date(2026, 12, 25)) == jan27
    assert c.ym_of(date(2026, 12, 26)) == fev27
    c = Cycle(due_day=1, close_day=22)         # fecha dia 22 do mês anterior
    assert c.ym_of(date(2026, 11, 23)) == jan27 and c.ym_of(date(2026, 12, 23)) == fev27
    c = Cycle(due_day=10, close_day=3)         # fecha dia 3 do próprio mês
    assert c.ym_of(date(2026, 12, 3)) == dez26 and c.ym_of(date(2026, 12, 4)) == jan27
    assert Cycle().ym_of(date(2026, 11, 30)) == 2026 * 12 + 10  # sem fatura: calendário


def test_tudo_pela_fatura_de_janeiro(db):
    # cenário real: hoje 25/11, fatura vence dia 1, salário cai dia 1
    r = handle_message(db, CHAT, "fatura dia 1", NOW)
    assert "Agora: fatura de janeiro/2027 (25/11 a 25/12)" in r
    assert "Próxima: fatura de fevereiro/2027 (26/12 a 25/01)" in r

    r = handle_message(db, CHAT, "Notebook dell inspiron 329 restando ainda 20x", NOW)
    assert "Parcelas de jan/2027 a ago/2028" in r
    handle_message(db, CHAT, "Celular 15 Pro 580 por mes restando 7x crédito inter", NOW)
    assert "faltam 7 (até jul/2027)" in handle_message(db, CHAT, "parcelas", NOW)

    r = handle_message(db, CHAT, "mercado 100 pix", NOW)
    assert "Mercado na fatura jan/2027: R$ 100,00" in r
    handle_message(db, CHAT, "farmácia 30 pix 20/11", NOW)   # antes do fechamento: dezembro
    assert "fatura de janeiro/2027" in handle_message(db, CHAT, "resumo", NOW)
    assert "R$ 30,00" in handle_message(db, CHAT, "resumo mes passado", NOW)

    handle_message(db, CHAT, "salario 5200 dia 1", NOW)
    r = handle_message(db, CHAT, "economia", NOW)
    assert "Planejamento: fatura de janeiro/2027" in r
    assert "Salário líquido: R$ 5.200,00 (cai 01/01/2027)" in r
    assert "− Parcelas (2): R$ 909,00" in r
    assert "Salário que paga esta fatura: 01/01 (em 37 dia(s))" in r
    assert "Próximas 6 faturas" in r and "fev/2027" in r


def test_fatura_fechamento_e_desligar(db):
    r = handle_message(db, CHAT, "fatura dia 1 fecha dia 22", NOW)
    assert "fecha dia 22" in r and "fatura de janeiro/2027 (23/11 a 22/12)" in r
    assert "Fatura removida" in handle_message(db, CHAT, "fatura desligar", NOW)
    r = handle_message(db, CHAT, "fatura", NOW)
    assert "Sem fatura cadastrada" in r
    assert "Não precisa registrar" in handle_message(db, CHAT, "fatura 2300 pix", NOW)


def test_mensagens_reais_de_28_11(db):
    handle_message(db, CHAT, "fatura dia 1", NOW)
    # 1) o valor é o que vem depois de "10x de", não o "dia 6"
    r = handle_message(db, CHAT, "Go pro 10x de 165 / proximo vencimento dia 6", NOW)
    row = db.installments(CHAT)[-1]
    assert (row["description"], row["cents"], row["count"]) == ("Go pro", 16500, 10), r
    # 2) nome do parcelamento + cartão: atualiza o cartão, não registra gasto de R$ 17
    handle_message(db, CHAT, "Celular 15 Pro 580 por mes restando 7x", NOW)
    r = handle_message(db, CHAT, "Celular 15 Pro Credito Banco Inter", NOW)
    assert "sem cartão → Inter" in r and "Registrado" not in r
    handle_message(db, CHAT, "Notebook Dell Inspiron 329 restando 20x", NOW)
    r = handle_message(db, CHAT, "Notebook Dell Inspiron credito Mercado Pago", NOW)
    assert "sem cartão → Mercado Pago" in r
    assert "Nenhum gasto registrado" in handle_message(db, CHAT, "ultimos", NOW)
    # compra nova de verdade com nome parecido continua sendo gasto
    assert "Registrado" in handle_message(db, CHAT, "capinha celular 15 pro 50 crédito inter", NOW)


def test_resumo_itens_por_categoria(db):
    handle_message(db, CHAT, "uber 20 pix", NOW)
    handle_message(db, CHAT, "Uber 30 pix ontem", NOW)
    handle_message(db, CHAT, "gasolina 200 crédito inter", NOW)
    handle_message(db, CHAT, "mercado 87,50 pix", NOW)
    r = handle_message(db, CHAT, "resumo", NOW)
    # categoria com total, e dentro dela cada item somado pelo nome (maior primeiro)
    assert "🚗 Transporte: R$ 250,00\n   • Gasolina: R$ 200,00\n   • Uber (2x): R$ 50,00" in r
    assert "🛒 Mercado: R$ 87,50\n   • Mercado: R$ 87,50" in r
    assert r.index("Transporte") < r.index("Mercado")  # categorias do maior para o menor


@pytest.mark.parametrize("msg, desc, cat, pay", [
    # mensagens reais de 01 a 05/12
    ("Mercado a vista 53,27 crédito santander", "Mercado", "mercado", "credito"),
    ("Uber a vista 61 cartãode crédito santander", "Uber", "transporte", "credito"),
    ("Estacionamento a vista 30 decrédito santander", "Estacionamento", "transporte", "credito"),
    ("Abastecimento à vista 133 crédito santander", "Abastecimento", "transporte", "credito"),
    ("Mcdonald's a vista 32 crédito santander", "Mcdonald's", "alimentacao", "credito"),
    ("Xbox gamepass a vista 77 crédito santander", "Xbox gamepass", "assinaturas", "credito"),
    ("Gemini AI a vista 25 crédito santander", "Gemini AI", "assinaturas", "credito"),
])
def test_a_vista_e_palavras_coladas(msg, desc, cat, pay):
    p = parse_expense(msg, NOW)
    assert (p.description, p.category, p.pay_type, p.card) == (desc, cat, pay, "Santander")


def test_alterar_parcelamento_com_hashtag_e_registro(db):
    handle_message(db, CHAT, "Seguro carro 301 7x crédito santander", NOW)
    r = handle_message(db, CHAT, "Alterar parcelamento #1 301 por mes", NOW)
    assert "R$ 43,00 → R$ 301,00" in r and "Registrado" not in r
    handle_message(db, CHAT, "mercado 10 pix", NOW)
    assert "Apagado #1" in handle_message(db, CHAT, "excluir registro 1", NOW)
    assert "Nenhum gasto registrado" in handle_message(db, CHAT, "ultimos", NOW)


def test_log_nao_grava_token(monkeypatch):
    import logging

    from app import config
    from app.logsafe import RedactingFormatter
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "123:SEGREDO")
    rec = logging.LogRecord("x", logging.WARNING, "", 0,
                            "Rede indisponível (%s)", ("url=/bot123:SEGREDO/getUpdates",), None)
    out = RedactingFormatter("%(message)s").format(rec)
    assert "SEGREDO" not in out and "/bot<token>/getUpdates" in out


def test_economia(db):
    assert "salario 5200" in handle_message(db, CHAT, "economia", NOW)
    handle_message(db, CHAT, "salario 5000", NOW)
    handle_message(db, CHAT, "fixo aluguel 1500", NOW)
    handle_message(db, CHAT, "parcela celular 200 2x", NOW)
    handle_message(db, CHAT, "mercado 500 pix 01/11", NOW)
    handle_message(db, CHAT, "meta 1000", NOW)
    r = handle_message(db, CHAT, "economia", NOW)
    # dia 25 de 30: dia a dia projetado = 500/25*30 = 600
    assert "R$ 600,00" in r
    assert "Economia prevista: R$ 2.700,00" in r  # 5000-1500-200-600
    assert "dez/2026: R$ 2.700,00" in r
    assert "jan/2027: R$ 2.900,00" in r and "acabou: Celular" in r
    assert "Para bater a meta" in r
    # panorama: 500 (mercado) + 1500 (aluguel fixo) + 200 (parcela) = 2200 de 5000
    r = handle_message(db, CHAT, "resumo", NOW)
    assert "📊 Panorama: novembro/2026" in r
    assert "🏠 Moradia: R$ 1.500,00\n   • Aluguel (fixo): R$ 1.500,00" in r
    assert "🛒 Mercado: R$ 500,00\n   • Mercado: R$ 500,00" in r
    assert "💳 Parcelas no cartão: R$ 200,00" in r and "• Celular: R$ 200,00 (2x restantes)" in r
    assert "💸 Total de gastos: R$ 2.200,00" in r
    assert "💰 Economia: R$ 2.800,00 (56,0% do salário)" in r
    # projeção: dia a dia 500 em 25 dias -> 600 no mês -> gastos 2300, economia 2700
    assert "gastos R$ 2.300,00 · economia R$ 2.700,00 (54,0%)" in r
    assert "🎯 Meta R$ 1.000,00: ✅ no caminho" in r


def test_alterar_gasto(db):
    handle_message(db, CHAT, "mercado 87 crédito nubank", NOW)
    r = handle_message(db, CHAT, "alterar 1 95,90", NOW)
    assert "R$ 87,00 → R$ 95,90" in r and "Pagamento" not in r
    r = handle_message(db, CHAT, "alterar ultimo pix", NOW)
    assert "Crédito · Nubank → ⚡ Pix" in r
    r = handle_message(db, CHAT, "corrigir 1 ontem 20:00", NOW)
    assert "25/11" in r and "24/11 20:00" in r
    r = handle_message(db, CHAT, "alterar 1 #lazer", NOW)
    assert "Lazer" in r
    assert "Não encontrei" in handle_message(db, CHAT, "alterar 99 10", NOW)
    assert "O que quer alterar" in handle_message(db, CHAT, "alterar 1", NOW)
    # 'trocar pneu 300' continua sendo um gasto
    assert "Registrado" in handle_message(db, CHAT, "trocar pneu 300 pix", NOW)


def test_alterar_fixo_e_mesmo_nome_nao_duplica(db):
    handle_message(db, CHAT, "fixo aluguel 1500 dia 5", NOW)
    r = handle_message(db, CHAT, "fixo aluguel 1600", NOW)
    assert "alterado" in r and "R$ 1.500,00 → R$ 1.600,00" in r and "R$ 1.600,00/mês" in r
    r = handle_message(db, CHAT, "alterar fixo 1 dia 10", NOW)
    assert "dia 5 → dia 10" in r
    assert "#2" not in handle_message(db, CHAT, "fixos", NOW)


def test_alterar_parcela_e_mesmo_nome_nao_duplica(db):
    handle_message(db, CHAT, "parcela geladeira 350 8x nubank", NOW)
    r = handle_message(db, CHAT, "parcela geladeira 350 7x", NOW)
    assert "alterada" in r and "8 (até jun/2027) → 7 (até mai/2027)" in r
    r = handle_message(db, CHAT, "alterar parcela 1 380 inter", NOW)
    assert "R$ 350,00 → R$ 380,00" in r and "Nubank → Inter" in r
    assert "#2" not in handle_message(db, CHAT, "parcelas", NOW)


def test_alterar_salario_e_meta(db):
    handle_message(db, CHAT, "salario 5200", NOW)
    assert "R$ 5.200,00 → R$ 5.500,00" in handle_message(db, CHAT, "alterar salário 5500", NOW)
    handle_message(db, CHAT, "meta 1000", NOW)
    assert "R$ 1.000,00 → R$ 1.200,00" in handle_message(db, CHAT, "meta 1200", NOW)
    assert "R$ 900,00" in handle_message(db, CHAT, "alterar limite mercado 900", NOW)


def test_dia_do_salario(db):
    r = handle_message(db, CHAT, "salario 5200", NOW)
    assert "R$ 5.200,00" in r and "Qual dia" in r
    # a frase exata que foi mandada no Telegram
    r = handle_message(db, CHAT, "Alterar, salario dia 1° de todo mês", NOW)
    assert "todo dia 1" in r and "Registrado" not in r
    assert db.setting(CHAT, "salario") == 520000  # valor não mudou
    r = handle_message(db, CHAT, "alterar salário dia 5º", NOW)
    assert "dia 1 → dia 5" in r
    r = handle_message(db, CHAT, "salario 6000 todo dia 10", NOW)
    assert "R$ 5.200,00 → R$ 6.000,00" in r and "dia 5 → dia 10" in r
    handle_message(db, CHAT, "salario dia primeiro", NOW)
    r = handle_message(db, CHAT, "economia", NOW)  # hoje 25/11 -> próximo em 01/12
    assert "todo dia 1" in r and "Próximo salário: 01/12 (em 6 dia(s))" in r
    assert "Nenhum gasto registrado" in handle_message(db, CHAT, "ultimos", NOW)


def test_isolamento_entre_chats(db):
    handle_message(db, 1, "mercado 50 pix", NOW)
    assert "Nenhum gasto" in handle_message(db, 2, "resumo", NOW)
