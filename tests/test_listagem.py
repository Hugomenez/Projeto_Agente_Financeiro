"""Lista detalhada de gastos e divisão de mensagens longas."""
from datetime import datetime

import pytest

from app import config, telegram_bot
from app.config import TZ
from app.db import Database
from app.service import handle_message
from app.textutil import split_message

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=TZ)
CHAT = 42


@pytest.fixture
def db(tmp_path):
    db = Database(str(tmp_path / "t.db"))
    for t in ("mercado 100 crédito nubank 5/12", "uber 20 pix 5/12", "farmácia 30 débito inter 9/12",
              "mercado 200 crédito inter 10/11", "ração 50 #cachorro 11/11"):
        handle_message(db, CHAT, t, NOW)
    return db


def say(db, text):
    return handle_message(db, CHAT, text, NOW)


@pytest.mark.parametrize("text, count, total", [
    ("gastos", 3, "150,00"), ("gastos tudo", 5, "400,00"), ("Listar todos os gastos", 5, "400,00"),
    ("meus gastos", 3, "150,00"), ("gastos mes passado", 2, "250,00"), ("gastos de novembro", 2, "250,00"),
    ("gastos nubank", 1, "100,00"), ("gastos tudo inter", 2, "230,00"), ("gastos inter débito", 1, "30,00"),
    ("gastos mercado tudo", 2, "300,00"), ("gastos cachorro novembro", 1, "50,00"), ("gastos pix", 1, "20,00"),
    ("gastos ano", 5, "400,00"),
])
def test_filtros(db, text, count, total):
    r = say(db, text)
    assert f"{count} registro(s) · R$ {total}" in r and f"Total: R$ {total}" in r
    assert sum(line.startswith("#") for line in r.split("\n")) == count


def test_formato(db):
    r = say(db, "gastos")
    assert "📅 05/12\n#1 🛒 Mercado · R$ 100,00 · Crédito · Nubank\n#2 🚗 Uber · R$ 20,00 · Pix" in r
    assert "05/12/2026" in say(db, "gastos tudo")


def test_vazio_desconhecido_e_registro(db, tmp_path):
    assert "Nenhum gasto em" in say(db, "gastos hoje")
    assert "Não reconheci “abobrinha”" in say(db, "gastos abobrinha")
    assert "Registrado" in say(db, "gastos com mercado 50")
    assert "Nenhum gasto registrado" in handle_message(Database(str(tmp_path / "n.db")), CHAT, "gastos", NOW)


def test_segue_a_fatura(db):
    say(db, "fatura dia 1 fecha dia 25")
    assert "fatura de janeiro/2027" in say(db, "gastos")
    assert "2 registro(s)" in say(db, "gastos dezembro")   # fatura de dezembro: 26/10 a 25/11


def test_mensagem_longa_e_dividida(monkeypatch):
    text = "\n".join(f"linha {i}" for i in range(2000))
    parts = split_message(text)
    assert len(parts) > 1 and all(len(p) <= 4000 for p in parts) and "\n".join(parts) == text
    assert [len(p) for p in split_message("x" * 9000)] == [4000, 4000, 1000]
    sent = []

    class Ok:
        ok = True

    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setattr(telegram_bot.requests, "post", lambda url, json, timeout: sent.append(json["text"]) or Ok())
    telegram_bot.send(CHAT, text)
    assert sent == parts
