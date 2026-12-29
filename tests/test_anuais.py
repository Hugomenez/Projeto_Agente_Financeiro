"""Gastos anuais: IPVA, seguro, manutenção."""
from datetime import datetime

import pytest

from app import annual, budget
from app.config import TZ
from app.db import Database
from app.service import handle_message

NOW = datetime(2026, 12, 29, 15, 0, tzinfo=TZ)
CHAT = 42


def ym(year, month):
    return year * 12 + month - 1


@pytest.fixture
def db(tmp_path):
    db = Database(str(tmp_path / "t.db"))
    handle_message(db, CHAT, "fatura dia 1", NOW)  # em 29/12 a fatura atual já é a de fevereiro
    return db


def say(db, *texts, now=NOW):
    for t in texts:
        r = handle_message(db, CHAT, t, now)
    return r


def carro(db):
    say(db, "anual IPVA 2980 3x fevereiro", "anual seguro Yaris 3000 10x santander outubro",
        "anual manutenção carro 1000 agosto")


def test_cadastro(db):
    r = say(db, "anual IPVA 2980 3x fevereiro")
    assert "IPVA" in r.upper() and "R$ 2.980,00 em 3x de R$ 993,33" in r and "fev/2027 a abr/2027" in r
    assert "out/2027 a jul/2028" in say(db, "anual seguro Yaris 3000 10x santander outubro")
    r = say(db, "anual manutenção carro 1000 agosto")
    assert "Manutenção carro · R$ 1.000,00 · ago/2027" in r
    assert not db.last_expense(CHAT)


@pytest.mark.parametrize("text, desc, cents, count, start", [
    ("anual ipva 2980 em 3x a partir de fevereiro de todo ano", "Ipva", 298000, 3, ym(2027, 2)),
    ("anual seguro 10x de 300 em outubro", "Seguro", 300000, 10, ym(2027, 10)),
    ("anual revisão em torno de 1000 em agosto", "Revisão", 100000, 1, ym(2027, 8)),
    ("anual iptu 1200 março 2028", "Iptu", 120000, 1, ym(2028, 3)),
    ("anual pneus agosto 2000", "Pneus", 200000, 1, ym(2027, 8)),
    ("anual pneus agosto 2027 1500", "Pneus", 150000, 1, ym(2027, 8)),
    ("anual matrícula 900 jan", "Matrícula", 90000, 1, ym(2028, 1)),
])
def test_formas_de_escrever(db, text, desc, cents, count, start):
    say(db, text)
    r = db.annuals(CHAT)[0]
    assert (r["description"], r["cents"], r["count"], r["start_ym"]) == (desc, cents, count, start)


def test_repete_todo_ano_e_soma_exata(db):
    carro(db)
    for year in (2027, 2030):
        ipva = [i["cents"] for m in (2, 3, 4) for i in annual.due(db, CHAT, ym(year, m))
                if i["description"].upper() == "IPVA"]
        assert ipva == [99334, 99333, 99333]
    assert annual.due(db, CHAT, ym(2027, 1)) == [] and annual.due(db, CHAT, ym(2027, 9)) == []
    seguro = annual.due(db, CHAT, ym(2028, 1))
    assert [(i["cents"], i["pos"], i["card"]) for i in seguro] == [(30000, 4, "Santander")]


def test_lista(db):
    carro(db)
    r = say(db, "anuais")
    assert "R$ 6.980,00 por ano (≈ R$ 581,67 por mês)" in r
    assert "fev/2027: R$ 993,34" in r and "ago/2027: R$ 1.000,00 (Manutenção carro)" in r
    assert "Seguro Yaris 1/10" in r and "mai/2027" not in r
    assert "Nenhum gasto anual" in say(db, "apagar anual 1", "apagar anual 2", "apagar anual 3", "anuais")


def test_entra_nas_contas(db):
    say(db, "salario 5000", "anual ipva 3000 3x fevereiro")
    r = say(db, "economia")
    assert "Anuais (Ipva 1/3): R$ 1.000,00" in r and "Economia prevista: R$ 4.000,00" in r
    assert "abr/2027: R$ 4.000,00  (🗓️ Ipva 3/3: R$ 1.000,00)" in r and "mai/2027: R$ 5.000,00" in r
    r = say(db, "resumo")
    assert "Gastos anuais: R$ 1.000,00" in r and "Total de gastos: R$ 1.000,00" in r
    assert "Anuais: R$ 1.000,00 (20%)" in say(db, "orcamento")
    assert budget.build(db, CHAT, NOW).pool == 250000


def test_alterar(db):
    carro(db)
    assert "R$ 2.980,00 → R$ 3.100,00" in say(db, "alterar anual 1 3100")
    assert "3x → 5x" in say(db, "alterar anual 1 5x")
    assert "R$ 3.100,00 → R$ 3.000,00" in say(db, "alterar anual 1 600 por mês")
    assert "fev/2027 → mar/2027" in say(db, "alterar anual 1 março")
    assert "sem cartão → Nubank" in say(db, "alterar anual 1 nubank")
    assert "R$ 1.200,00" in say(db, "anual manutenção carro 1200")        # mesmo nome atualiza
    assert len(db.annuals(CHAT)) == 3
    assert "O que quer mudar" in say(db, "alterar anual 1")


def test_mesmo_mes_nao_pula_a_vez_em_andamento(db):
    carro(db)
    later = datetime(2027, 2, 27, 12, 0, tzinfo=TZ)                        # fatura de abril: 3/3 do IPVA
    say(db, "anual ipva 3300 3x fevereiro", now=later)
    assert db.annuals(CHAT)[0]["start_ym"] == ym(2027, 2)
    assert "abr/2027: R$ 1.100,00" in say(db, "anuais", now=later)


def test_pede_o_que_falta(db):
    assert "Em que mês" in say(db, "anual ipva 2980 3x")
    assert "Qual o valor" in say(db, "anual ipva fevereiro")
    assert "1 a 12" in say(db, "anual ipva 2980 15x fevereiro")
    assert not db.annuals(CHAT)
