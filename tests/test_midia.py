"""Áudio (texto já transcrito) e foto de cupom fiscal (QR + página da Sefaz). Sem internet."""
from datetime import datetime

import numpy as np
import pytest
import zxingcpp
from PIL import Image

from app.config import TZ
from app.db import Database
from app.receipt import parse_page, parse_qr, read_qr, short_store
from app.service import handle_message, handle_receipt, handle_voice
from app.speech import normalize_spoken

NOW = datetime(2026, 11, 25, 18, 40, tzinfo=TZ)
CHAT = 42
KEY = "31" + "2511" + "12345678000190" + "65" + "001" + "000012345" + "1" + "00001234" + "5"
QR_MG = ("https://portalsped.fazenda.mg.gov.br/portalnfce/sistema/qrcode.xhtml?p="
         f"{KEY}|2|1|1|3F2A9C0D1E2B3A4C5D6E7F8091A2B3C4D5E6F708")

# Página no formato de MG (tags simplificadas): nome, CNPJ, itens, totais, pagamento, emissão
PAGE_MG = """
<html><body><div class="container">
<h4><b>SUPERMERCADOS BH COMERCIO DE ALIMENTOS S/A</b></h4>
<table><tr><td>CNPJ: 04.641.376/0001-36, Inscrição Estadual: 0623076810096</td></tr>
<tr><td>AV CRISTIANO MACHADO, 1000, BELO HORIZONTE, MG</td></tr></table>
<table id="myTable"><tr><td>ARROZ TIO JOAO 5KG</td><td>Qtde total de ítens: 1.0000</td><td>Valor total R$: R$ 32,90</td></tr>
<tr><td>CAFE 3 CORACOES 500G</td><td>Valor total R$: R$ 19,60</td></tr></table>
<div>Qtde total de ítens: 2</div>
<div>Valor total R$: <strong>52,50</strong></div>
<div>Descontos R$: <strong>0,00</strong></div>
<div>Valor a pagar R$: <strong>52,50</strong></div>
<div>Forma de pagamento: Valor pago R$:</div><div>Cartão de Crédito 52,50</div>
<table><tr><td>Número: 12345 Série: 1 Emissão: 25/11/2026 18:32:10 - Via Consumidor</td></tr></table>
</div></body></html>
"""

# Página no formato nacional (SP e outros)
PAGE_SP = """
<div class="txtTopo">PADARIA PAO DOURADO LTDA</div>
<div class="text">CNPJ: 12.345.678/0001-90</div>
<div id="totalNota"><div id="linhaTotal"><label>Qtd. total de itens:</label><span class="totalNumb">3</span></div>
<div id="linhaTotal"><label>Valor a pagar R$:</label><span class="totalNumb txtMax">1.234,56</span></div>
<div id="linhaForma"><label>Forma de pagamento:</label><span class="totalNumb txtTitR">Valor pago R$:</span></div>
<div id="linhaTotal"><label class="tx">Pix</label><span class="totalNumb">1.234,56</span></div></div>
<li><strong>Emissão: </strong>20/11/2026 09:15:01 - Via Consumidor</li>
"""


@pytest.fixture
def db(tmp_path):
    return Database(str(tmp_path / "t.db"))


# ---------------- áudio
@pytest.mark.parametrize("spoken, expected", [
    ("Mercado, oitenta e sete reais e cinquenta centavos, crédito Nubank.", "Mercado 87,50 crédito Nubank"),
    ("Uber 23,90 débito Inter ontem.", "Uber 23,90 débito Inter ontem"),
    ("Uma pizza de cinquenta reais no pix", "Uma pizza de 50 no pix"),
    ("aluguel mil e quinhentos reais pix", "aluguel 1500 pix"),
    ("TV três mil em dez vezes no crédito Nubank", "TV 3000 em 10 vezes no crédito Nubank"),
    ("farmácia 42 reais", "farmácia 42"),
    ("café cento e vinte e cinco reais", "café 125"),
    ("Resumo.", "Resumo"),
    # formatos que o Whisper produziu de verdade no teste com áudio
    ("Mercado 87,50 crédito Nubank.", "Mercado 87,50 crédito Nubank"),
    ("Televisão, 3 mil reais em 10x no crédito Nubank.", "Televisão 3000 em 10x no crédito Nubank"),
    ("notebook 2,5 mil no pix", "notebook 2500 no pix"),
    ("geladeira 3 mil e 500 em 10x", "geladeira 3500 em 10x"),
])
def test_numeros_falados(spoken, expected):
    assert normalize_spoken(spoken) == expected


def test_audio_registra_gasto(db):
    r = handle_voice(db, CHAT, "Mercado, oitenta e sete reais e cinquenta centavos, crédito Nubank.", NOW)
    assert "🎤 Entendi" in r and "✅ Registrado #1" in r and "R$ 87,50" in r and "Nubank" in r


def test_audio_comando_e_parcelado(db):
    assert "Nenhum gasto" in handle_voice(db, CHAT, "Resumo.", NOW)
    r = handle_voice(db, CHAT, "TV três mil em dez vezes no crédito Nubank", NOW)
    assert "10x de R$ 300,00" in r
    assert "Não consegui entender" in handle_voice(db, CHAT, "  ", NOW)


# ---------------- QR code
def test_le_qr_da_foto(tmp_path):
    a = np.array(zxingcpp.create_barcode(QR_MG, zxingcpp.BarcodeFormat.QRCode).to_image(scale=6))
    photo = Image.new("L", (900, 1200), 235)          # "papel" com o QR no meio
    photo.paste(Image.fromarray(a), (250, 600))
    path = tmp_path / "cupom.jpg"
    photo.convert("RGB").save(path, quality=85)
    assert read_qr(str(path)) == QR_MG


def test_chave_do_qr():
    rec = parse_qr(QR_MG)
    assert rec.key == KEY and rec.uf == "MG" and rec.cnpj == "12.345.678/0001-90"
    assert parse_qr("https://exemplo.com/sem-chave") is None
    # QR v1 já traz o valor
    v1 = parse_qr(f"https://nfce.fazenda.sp.gov.br/qrcode?chNFe={KEY}&nVersao=100&tpAmb=1&vNF=45.90")
    assert v1.cents == 4590


def test_pagina_mg():
    rec = parse_page(parse_qr(QR_MG), PAGE_MG)
    assert rec.cents == 5250
    assert rec.store == "SUPERMERCADOS BH COMERCIO DE ALIMENTOS S/A"
    assert rec.when == datetime(2026, 11, 25, 18, 32, tzinfo=TZ)
    assert rec.pay_type == "credito"
    assert short_store(rec.store) == "Supermercados BH"


def test_pagina_sp():
    rec = parse_page(parse_qr(QR_MG), PAGE_SP)
    assert rec.cents == 123456 and rec.pay_type == "pix"
    assert rec.store == "PADARIA PAO DOURADO LTDA" and short_store(rec.store) == "Padaria PAO Dourado"
    assert rec.when.day == 20


# ---------------- cupom -> gasto
def test_cupom_registra_e_nao_duplica(db):
    rec = parse_page(parse_qr(QR_MG), PAGE_MG)
    r = handle_receipt(db, CHAT, rec, "nubank", NOW)
    assert "🧾 Cupom fiscal lido (MG)" in r and "✅ Registrado #1" in r
    assert "R$ 52,50" in r and "Mercado" in r and "Crédito · Nubank" in r and "25/11 18:32" in r
    r2 = handle_receipt(db, CHAT, parse_page(parse_qr(QR_MG), PAGE_MG), "", NOW)
    assert "já foi registrado: #1" in r2
    # apagou o gasto? pode registrar o cupom de novo
    handle_message(db, CHAT, "apagar 1", NOW)
    assert "Registrado" in handle_receipt(db, CHAT, parse_page(parse_qr(QR_MG), PAGE_MG), "", NOW)


def test_cupom_legenda_manda(db):
    rec = parse_page(parse_qr(QR_MG), PAGE_MG)
    r = handle_receipt(db, CHAT, rec, "débito inter #casa", NOW)
    assert "Débito · Inter" in r and "Moradia" in r  # 'casa' é sinônimo de Moradia
    assert "Supermercados BH · R$ 52,50" in r          # 'crédito' do cupom não vaza na descrição


def test_cupom_sem_qr_ou_sem_valor(db):
    assert "Não achei o QR code" in handle_receipt(db, CHAT, None, "", NOW)
    rec = parse_qr(QR_MG)  # Sefaz fora do ar: sem valor
    r = handle_receipt(db, CHAT, rec, "", NOW)
    assert "não mostrou o valor" in r and "12.345.678/0001-90" in r
