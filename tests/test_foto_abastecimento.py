"""Abastecimento (litros, km, km/l) e leitura de foto por IA. Sem internet: a API é simulada."""
import base64
import io
import json
import logging
from datetime import datetime, timedelta

import pytest
import requests
from PIL import Image

from app import config, fuel, receipt, vision
from app.config import TZ
from app.db import Database
from app.logsafe import RedactingFormatter
from app.receipt import parse_page, parse_qr
from app.service import handle_message, handle_photo, handle_receipt, handle_voice

NOW = datetime(2026, 12, 27, 18, 40, tzinfo=TZ)
CHAT = 42
KEY = "31" + "2512" + "12345678000190" + "65" + "001" + "000012345" + "1" + "00001234" + "5"
QR = f"https://portalsped.fazenda.mg.gov.br/portalnfce/sistema/qrcode.xhtml?p={KEY}|2|1|1|ABC"
CUPOM = {"loja": "AUTO POSTO ESTRELA LTDA", "total": 200.0, "data": "26/12/2026", "hora": "08:15",
         "pagamento": "credito", "banco": None, "litros": 35.0, "odometro": None}


@pytest.fixture
def db(tmp_path):
    return Database(str(tmp_path / "t.db"))


def say(db, text, days=0):
    return handle_message(db, CHAT, text, NOW + timedelta(days=days))


# ---------------- abastecimento por texto
@pytest.mark.parametrize("text, cents, ml, km", [
    ("gasolina 200 35L km 45200", 20000, 35000, 45200),
    ("gasolina 200,50 35,5 litros 45.200 km crédito nubank", 20050, 35500, 45200),
    ("km 45200 etanol 40 litros a 3,99 o litro pix", 15960, 40000, 45200),
    ("gasolina 200 5,79/l", 20000, 34542, None),
    ("45200 km gasolina 200 reais 35 l", 20000, 35000, 45200),
    ("45200 km 200 reais gasolina", 20000, None, 45200),
    ("abasteci 180 no posto km 45.200", 18000, None, 45200),
    ("shell 210 36,2L km 45200", 21000, 36200, 45200),
])
def test_abastecimento(db, text, cents, ml, km):
    r = say(db, text)
    assert "✅ Registrado #1" in r and "⛽" in r and "Transporte" in r
    row = db.fuel_rows(CHAT)[0]
    assert (row["cents"], row["ml"], row["km"]) == (cents, ml, km)


@pytest.mark.parametrize("text, cents", [
    ("leite 2L 12,90", 1290), ("uber 15 km 23,90", 2390), ("gasolina 200", 20000),
    ("Abastecimento à vista 133 crédito santander", 13300), ("álcool gel 1L 12", 1200),
])
def test_gasto_comum_nao_vira_abastecimento(db, text, cents):
    say(db, text)
    assert db.last_expense(CHAT)["cents"] == cents and not db.fuel_rows(CHAT)


def test_descricao_fica_limpa(db):
    say(db, "gasolina 200 35L km 45200 crédito nubank")
    e = db.last_expense(CHAT)
    assert (e["description"], e["card"]) == ("Gasolina", "Nubank")


def test_abastecimento_por_audio(db):
    r = handle_voice(db, CHAT, "Gasolina, duzentos reais, trinta e cinco litros, quilometragem 45.200.", NOW)
    assert "R$ 200,00" in r and "35,00 L" in r and "45.200 km" in r


def test_consumo_e_historico(db):
    assert "informe o km" in say(db, "gasolina 200 35L")
    say(db, "gasolina 200 35L km 45000", 1)
    say(db, "etanol 100 20L", 2)                               # sem km: os litros entram na conta
    r = say(db, "gasolina 200 30L km 45600", 3)
    assert "12,0 km/l (600 km" in r                            # 600 / (20 + 30)
    h = say(db, "abastecimentos", 3)
    assert "12,0 km/l" in h and "Média geral" in h and h.index("#4") < h.index("#1")


def test_km_menor_avisa_e_corrige(db):
    say(db, "gasolina 200 35L km 45000")
    assert "não é maior" in say(db, "gasolina 200 40L km 4540", 1)
    r = say(db, "alterar ultimo km 45400", 1)
    assert "Km: 4.540 km → 45.400 km" in r and "10,0 km/l" in r


def test_alterar_e_apagar_abastecimento(db):
    say(db, "gasolina 200")
    r = say(db, "alterar 1 35L km 45200")
    assert "Litros: — → 35,00 L" in r and db.last_expense(CHAT)["cents"] == 20000
    say(db, "apagar 1")
    assert not db.fuel_rows(CHAT) and db.fuel_of(CHAT, 1) is None
    assert "Nenhum abastecimento" in say(db, "abastecimentos")


def test_litros_impossiveis_sao_ignorados(db):
    r = say(db, "gasolina 35L 5,79 km 45200")
    assert "Ignorei os litros" in r and db.fuel_rows(CHAT)[0]["ml"] is None


def test_cupom_de_posto_traz_litros(db):
    page = """<h4>POSTO ESTRELA LTDA</h4><p>CNPJ: 12.345.678/0001-90</p>
    <tr><td>GASOLINA C COMUM</td><td>Qtde total de ítens: 35.0000 UN: L Valor total R$: R$ 200,00</td></tr>
    <div>Valor a pagar R$: <b>200,00</b></div><div>Forma de pagamento:</div><div>Cartão de Débito</div>
    <p>Emissão: 26/12/2026 08:15:00</p>"""
    rec = parse_page(parse_qr(QR), page)
    assert rec.ml == 35000
    r = handle_receipt(db, CHAT, rec, "km 45200 inter", NOW)
    assert "R$ 200,00" in r and "35,00 L" in r and "45.200 km" in r and "Débito · Inter" in r
    assert db.last_expense(CHAT)["description"] == "Posto Estrela"
    leite = page.replace("GASOLINA C COMUM", "LEITE")
    assert parse_page(parse_qr(QR), leite).ml is None


# ---------------- leitura por IA
class Reply:
    def __init__(self, data=None, status=200, body=None):
        self.status_code, self.ok, self.text = status, status < 400, "erro"
        self._body = body or {"candidates": [{"content": {"parts": [{"text": json.dumps(data)}]}}]}

    def json(self):
        return self._body


@pytest.fixture
def photo(tmp_path):
    path = tmp_path / "foto.jpg"          # pequena: os testes também rodam na VM a cada envio
    Image.new("RGB", (120, 160), "white").save(path)
    return str(path)


@pytest.fixture
def ai(monkeypatch):
    """Liga a IA com respostas simuladas. ai.data muda a leitura; ai.calls guarda os pedidos."""
    class Fake:
        data, calls, replies = dict(CUPOM), [], None

    fake = Fake()
    fake.calls = []

    def post(url, json=None, headers=None, timeout=None):
        fake.calls.append((url, json, headers))
        return fake.replies.pop(0) if fake.replies else Reply(fake.data)

    monkeypatch.setattr(config, "GEMINI_API_KEY", "chave-secreta")
    monkeypatch.setattr(config, "GEMINI_MAX_FOTOS_MES", 100)
    monkeypatch.setattr(vision.requests, "post", post)
    monkeypatch.setattr(vision.time, "sleep", lambda s: None)
    return fake


def test_foto_sem_chave_nao_envia_nada(db, photo, monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    monkeypatch.setattr(vision.requests, "post", lambda *a, **k: pytest.fail("não deveria enviar"))
    assert "Não achei o QR code" in handle_photo(db, CHAT, photo, "", NOW)


def test_foto_so_registra_depois_do_sim(db, photo, ai):
    r = handle_photo(db, CHAT, photo, "nubank km 45200", NOW)
    assert "Confira" in r and "R$ 200,00" in r and "Nubank" in r and "26/12/2026 08:15" in r
    assert "35,00 L" in r and "45.200 km" in r
    assert db.last_expense(CHAT) is None
    r = say(db, "Sim.")
    assert "✅ Registrado #1" in r and "Auto Posto Estrela" in r and "Transporte" in r
    row = db.fuel_rows(CHAT)[0]
    assert (row["ml"], row["km"]) == (35000, 45200)
    assert "nenhuma foto esperando" in say(db, "sim")


def test_pedido_protege_chave_e_metadados(tmp_path, ai):
    exif = Image.Exif()
    exif[0x010F] = "FABRICANTE-SECRETO"
    big = tmp_path / "grande.jpg"
    Image.new("RGB", (3000, 400), "white").save(big, exif=exif)
    assert b"FABRICANTE-SECRETO" in big.read_bytes()
    vision.read_photo(str(big), NOW)
    url, body, headers = ai.calls[0]
    assert "chave-secreta" not in url and headers["x-goog-api-key"] == "chave-secreta"
    sent = base64.b64decode(body["contents"][0]["parts"][0]["inlineData"]["data"])
    assert b"FABRICANTE-SECRETO" not in sent
    assert max(Image.open(io.BytesIO(sent)).size) == vision.MAX_SIDE
    rec = logging.LogRecord("x", logging.INFO, "", 0, "falha chave-secreta", None, None)
    assert "chave-secreta" not in RedactingFormatter("%(message)s").format(rec)


@pytest.mark.parametrize("answer, cents, pay, card", [
    ("sim 45,90", 4590, "credito", None),
    ("sim crédito nubank", 20000, "credito", "Nubank"),
    ("sim, pix", 20000, "pix", None),
    ("ok débito inter 50", 5000, "debito", "Inter"),
])
def test_corrige_na_confirmacao(db, photo, ai, answer, cents, pay, card):
    ai.data["litros"] = None
    handle_photo(db, CHAT, photo, "", NOW)
    say(db, answer)
    e = db.last_expense(CHAT)
    assert (e["cents"], e["pay_type"], e["card"]) == (cents, pay, card)


def test_nao_descarta_e_gasto_normal_nao_atrapalha(db, photo, ai):
    handle_photo(db, CHAT, photo, "", NOW)
    assert "Registrado #1" in say(db, "mercado 10 pix")         # a foto continua esperando
    assert "descartada" in say(db, "não")
    assert db.last_expense(CHAT)["cents"] == 1000


def test_varias_fotos_confirmadas_na_ordem(db, photo, ai):
    handle_photo(db, CHAT, photo, "", NOW)
    ai.data = {**CUPOM, "loja": "Farmacia Sol", "total": 30, "litros": None}
    r = handle_photo(db, CHAT, photo, "", NOW)
    assert "Há 2 esperando" in r and "Auto Posto Estrela" in r   # mostra sempre a que será confirmada
    r = say(db, "sim")
    assert "R$ 200,00" in r and "Próxima foto" in r and "Farmacia SOL" in r
    assert "Saúde" in say(db, "sim")


def test_foto_vence_em_um_dia(db, photo, ai):
    handle_photo(db, CHAT, photo, "", NOW)
    assert "nenhuma foto" in say(db, "sim", 2) and db.last_expense(CHAT) is None


def test_legenda_e_parcelado(db, photo, ai):
    ai.data = {**CUPOM, "loja": "Loja Centro", "litros": None}
    r = handle_photo(db, CHAT, photo, "sofá 10x de 30 nubank", NOW)
    assert "Sofá · R$ 300,00 em 10x" in r
    assert "10x de R$ 30,00" in say(db, "sim") and db.last_expense(CHAT) is None


def test_foto_do_painel_sem_valor(db, photo, ai):
    say(db, "gasolina 200 35L")
    ai.data = dict.fromkeys(CUPOM) | {"odometro": 45200}
    assert "alterar ultimo km 45200" in handle_photo(db, CHAT, photo, "", NOW)
    assert "45.200 km" in say(db, "alterar ultimo km 45200")
    ai.data = dict.fromkeys(CUPOM)
    assert "Não consegui ler o valor" in handle_photo(db, CHAT, photo, "", NOW)


def test_limite_mensal(db, photo, ai, monkeypatch):
    monkeypatch.setattr(config, "GEMINI_MAX_FOTOS_MES", 1)
    handle_photo(db, CHAT, photo, "", NOW)
    assert "limite de 1 fotos" in handle_photo(db, 99, photo, "", NOW)   # vale para todos os chats
    assert len(ai.calls) == 1
    assert "Confira" in handle_photo(db, 99, photo, "", NOW + timedelta(days=10))  # mês novo


def test_falha_da_ia(db, photo, ai):
    ai.replies = [Reply(status=503, body={"error": {"message": "x"}}), Reply(CUPOM)]
    assert "Confira" in handle_photo(db, CHAT, photo, "", NOW)          # 2ª tentativa funciona
    for bad in (Reply(status=400, body={"error": {"message": "API key not valid"}}),
                Reply(body={"candidates": []}), Reply(body={"candidates": [{"content": {"parts": [{"text": "{"}]}}]})):
        ai.replies = [bad]
        r = handle_photo(db, CHAT, photo, "", NOW)
        assert "IA também falhou" in r and "Não achei o QR code" in r


def test_sefaz_fora_usa_ia_e_nao_duplica(db, photo, ai, monkeypatch):
    def fora(rec):
        raise requests.ConnectionError("bloqueado")

    monkeypatch.setattr(receipt, "read_qr", lambda path: QR)
    monkeypatch.setattr(receipt, "fetch", fora)
    assert "Confira" in handle_photo(db, CHAT, photo, "", NOW)
    say(db, "sim")
    assert "já foi registrado: #1" in handle_photo(db, CHAT, photo, "", NOW) and len(ai.calls) == 1


def test_sefaz_resolveu_nao_chama_ia(db, photo, ai, monkeypatch):
    monkeypatch.setattr(receipt, "read_qr", lambda path: QR)
    monkeypatch.setattr(receipt, "fetch", lambda rec: setattr(rec, "cents", 5250))
    assert "R$ 52,50" in handle_photo(db, CHAT, photo, "", NOW) and not ai.calls


def test_valores_estranhos_da_ia_sao_descartados():
    def read(**kw):
        body = {"candidates": [{"content": {"parts": [{"text": json.dumps(CUPOM | kw)}]}}]}
        return vision.parse_reply(body, NOW)

    assert read(total=19.99).cents == 1999
    assert read(total=-5).cents is None and read(total="abc").cents is None and read(total=1e12).cents is None
    assert read(data="26/12/2030").day is None and read(data="26/12/2030").hm is None
    assert read(data="99/99/2026").day is None and read(pagamento="cheque").pay_type is None
    assert read(odometro=45200.0).km == 45200


def test_formatos():
    assert fuel.describe(35000, 45200, 20000) == "⛽ 35,00 L · R$ 5,71/L · 45.200 km"
