"""Sugestão de orçamento: guardar 30% ou mais e dividir o resto."""
from datetime import datetime

import pytest

from app import budget
from app.config import TZ
from app.db import Database
from app.service import handle_message

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=TZ)
CHAT = 42


@pytest.fixture
def db(tmp_path):
    return Database(str(tmp_path / "t.db"))


def say(db, *texts):
    for t in texts:
        r = handle_message(db, CHAT, t, NOW)
    return r


def test_sem_salario_pede(db):
    assert "salario 5200" in say(db, "orçamento")


def test_salario_ja_traz_sugestao(db):
    r = say(db, "salario 5000 dia 5")
    assert "Salário líquido definido" in r and "Guardar: R$ 1.500,00 (30%)" in r
    assert "Dia a dia: R$ 3.500,00 (70%)" in r and "divisão padrão" in r
    assert "Nenhum fixo cadastrado" in r and db.limits(CHAT) == {} and not db.setting(CHAT, "meta")
    assert "Sugestão" not in say(db, "salario dia 6") and "Sugestão" not in say(db, "salario")


def test_desconta_fixos_e_parcelas(db):
    r = say(db, "salario 5000", "fixo aluguel 1500 dia 5", "parcela tv 300 5x nubank", "orcamento")
    assert "Fixos: R$ 1.500,00 (30%)" in r and "Parcelas: R$ 300,00 (6%)" in r
    assert "Dia a dia: R$ 1.700,00" in r and "Nenhum fixo" not in r
    b = budget.build(db, CHAT, NOW)
    assert b.save + b.fixed + b.installments + sum(b.split.values()) + b.slack == b.salary


def test_percentual(db):
    say(db, "salario 5000")
    r = say(db, "orçamento 40%")
    assert "Guardar: R$ 2.000,00 (40%)" in r and "orcamento 40 aplicar" in r
    assert "de 30% a 90%" in say(db, "orcamento 20")
    say(db, "meta 2500")                                   # meta maior que 30% é respeitada
    assert "R$ 2.500,00 (50%)" in say(db, "orcamento")
    say(db, "meta 500")                                    # menor que 30%: sobe para o mínimo
    assert "R$ 1.500,00 (30%)" in say(db, "orcamento")


def test_historico_que_cabe_mantem_habitos(db):
    r = say(db, "mercado 800 10/11", "uber 200 11/11", "salario 5000")
    assert "Mercado: R$ 800,00" in r and "Transporte: R$ 200,00" in r
    assert "Folga para imprevistos: R$ 2.500,00" in r and "Lazer" not in r and "✂️" not in r


def test_corte_comeca_pelo_nao_essencial(db):
    r = say(db, "mercado 1000 10/11", "cinema 1000 11/11", "fixo aluguel 2000", "salario 5000")
    assert "Mercado: R$ 1.000,00" in r and "Lazer: R$ 500,00  (hoje R$ 1.000,00)" in r
    assert "corte R$ 500,00 por mês" in r


@pytest.mark.parametrize("pool, average", [
    (150000, {}), (12345, {}), (99, {}), (100000, {"mercado": 300000}), (100000, {"lazer": 300000}),
    (100000, {"mercado": 150000, "lazer": 90000, "pet": 1}), (100000, {"mercado": 90000, "lazer": 90000}),
    (0, {"mercado": 1}), (-5, {}),
])
def test_divisao_nunca_passa_da_sobra(pool, average):
    split = budget.split_pool(pool, average)
    assert sum(split.values()) <= max(pool, 0) and all(v > 0 for v in split.values())
    if average:
        assert all(v <= average[c] for c, v in split.items())


def test_nao_cabe(db):
    r = say(db, "salario 3000", "fixo aluguel 2200", "orcamento aplicar")
    assert "não sobra nada" in r and "sobrariam R$ 800,00" in r and not db.limits(CHAT)
    assert "passam do salário" in say(db, "fixo escola 900", "orcamento")


def test_aplicar(db):
    say(db, "salario 5000", "limite mercado 300", "limite pet 100")
    r = say(db, "orçamento aplicar")
    assert db.setting(CHAT, "meta") == 150000
    limits = db.limits(CHAT)
    assert limits["total"] == 350000 and limits["mercado"] == 122000
    assert "R$ 300,00 → R$ 1.220,00" in r and "mantidos: 🐶 Pet" in r
    say(db, "aplicar orcamento 40")
    assert db.setting(CHAT, "meta") == 200000
    assert "86% do limite" in say(db, "mercado 900")       # 900 de 1050: os alertas passam a valer


def test_fixo_nao_estoura_limite_no_resumo(db):
    say(db, "fixo aluguel 1500", "limite moradia 200", "luz 100")
    r = say(db, "resumo")
    assert "Moradia: R$ 1.600,00 · dia a dia R$ 100,00 / R$ 200,00" in r and "50%" in r and "🚨" not in r
