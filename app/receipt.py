"""Foto do cupom fiscal (NFC-e) -> gasto. Grátis: lê o QR code e consulta a página da Sefaz.

O QR code da NFC-e é um link para a Sefaz do estado com a chave de acesso (44 dígitos).
A página traz loja, total, data e forma de pagamento. Em vez de depender do HTML exato
(que muda), tiramos as tags e procuramos os rótulos no texto: funciona em MG e na
maioria dos estados.
"""
import html
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import requests

from .config import TZ
from .money import to_cents

log = logging.getLogger("agente-gastos")

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"
DEBUG_DIR = Path(__file__).resolve().parent.parent / "data" / "cupons"

UF_BY_CODE = {"11": "RO", "12": "AC", "13": "AM", "14": "RR", "15": "PA", "16": "AP", "17": "TO",
              "21": "MA", "22": "PI", "23": "CE", "24": "RN", "25": "PB", "26": "PE", "27": "AL",
              "28": "SE", "29": "BA", "31": "MG", "32": "ES", "33": "RJ", "35": "SP", "41": "PR",
              "42": "SC", "43": "RS", "50": "MS", "51": "MT", "52": "GO", "53": "DF"}


@dataclass
class Receipt:
    key: str                      # chave de acesso (44 dígitos)
    url: str
    cents: int | None = None
    store: str | None = None
    when: datetime | None = None
    pay_type: str | None = None   # credito | debito | pix | dinheiro
    items: list[str] = field(default_factory=list)
    ml: int | None = None         # combustível: litros x 1000

    @property
    def uf(self) -> str:
        return UF_BY_CODE.get(self.key[:2], "?")

    @property
    def cnpj(self) -> str:
        c = self.key[6:20]
        return f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}"


# ---- 1. QR code
def read_qr(image_path: str) -> str | None:
    """Texto do QR code da foto (tenta original, tons de cinza e tamanhos diferentes)."""
    import zxingcpp
    from PIL import Image, ImageOps

    img = ImageOps.exif_transpose(Image.open(image_path))
    gray = ImageOps.grayscale(img)
    attempts = [img, gray, ImageOps.autocontrast(gray)]
    w, h = gray.size
    for scale in (0.5, 1.5):
        attempts.append(gray.resize((int(w * scale), int(h * scale))))
    for candidate in attempts:
        for code in zxingcpp.read_barcodes(candidate):
            if re.search(r"\d{44}", code.text or ""):
                return code.text
    return None


def parse_qr(text: str) -> Receipt | None:
    """Acha a chave de acesso no conteúdo do QR (versões 1 e 2 do padrão)."""
    if not text:
        return None
    url = text.strip()
    q = parse_qs(urlparse(url).query)
    candidates = [unquote(v) for vs in q.values() for v in vs] + [url]
    for c in candidates:
        m = re.search(r"(?<!\d)(\d{44})(?!\d)", c)
        if m:
            r = Receipt(key=m.group(1), url=url)
            _from_offline_qr(r, q)
            return r
    return None


def _from_offline_qr(r: Receipt, q: dict) -> None:
    """QR de emissão em contingência (v2) já traz dia e valor: chave|2|amb|dia|valor|..."""
    p = (q.get("p") or [""])[0].split("|")
    if len(p) >= 5 and p[0] == r.key and re.fullmatch(r"\d{1,2}", p[3] or "") and re.fullmatch(r"\d+\.\d{2}", p[4] or ""):
        r.cents = int(round(float(p[4]) * 100))
    # QR v1 traz vNF e dhEmi como parâmetros
    if "vNF" in q:
        try:
            r.cents = int(round(float(q["vNF"][0]) * 100))
        except ValueError:
            pass


# ---- 2. página da Sefaz
def _page_text(raw_html: str) -> str:
    t = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw_html)
    t = re.sub(r"(?i)<br\s*/?>|</(div|tr|p|li|h\d|td|th|span|label|strong|b)>", "\n", t)
    t = html.unescape(re.sub(r"<[^>]+>", " ", t))
    lines = [" ".join(line.split()) for line in t.splitlines()]
    return "\n".join(line for line in lines if line)


def _money(s: str) -> int | None:
    try:
        return to_cents(s)
    except Exception:
        return None


PAY_PATTERNS = [
    (r"cart[aã]o\s+de\s+cr[eé]dito|cr[eé]dito", "credito"),
    (r"cart[aã]o\s+de\s+d[eé]bito|d[eé]bito", "debito"),
    (r"\bpix\b|pagamento\s+instant", "pix"),
    (r"dinheiro", "dinheiro"),
]


def parse_page(r: Receipt, raw_html: str) -> Receipt:
    text = _page_text(raw_html)
    low = text.lower()

    for label in (r"valor\s+a\s+pagar", r"valor\s+total\s+(?:da\s+nota|r\$)", r"valor\s+total", r"total\s+r\$"):
        m = re.search(label + r"[^\d]{0,25}?(\d{1,3}(?:\.\d{3})*,\d{2}|\d+,\d{2}|\d+\.\d{2})", low)
        if m:
            r.cents = _money(m.group(1)) or r.cents
            break

    m = re.search(r"(?:emiss[aã]o|data\s+de\s+emiss[aã]o)[^\d]{0,20}(\d{2}/\d{2}/\d{4})\s+(\d{2}:\d{2})", low) \
        or re.search(r"(\d{2}/\d{2}/\d{4})\s+(\d{2}:\d{2})(?::\d{2})?", low)
    if m:
        try:
            r.when = datetime.strptime(f"{m.group(1)} {m.group(2)}", "%d/%m/%Y %H:%M").replace(tzinfo=TZ)
        except ValueError:
            pass

    # forma de pagamento: procura depois do rótulo, senão no texto todo
    pay_zone = low[low.find("forma de pagamento"):] if "forma de pagamento" in low else low
    for pat, kind in PAY_PATTERNS:
        if re.search(pat, pay_zone[:600]):
            r.pay_type = kind
            break

    r.store = _store_name(text)
    r.ml = _fuel_ml(low)
    return r


def _fuel_ml(low: str) -> int | None:
    """Litros de combustível, se o cupom tiver um único item vendido em litros."""
    if not re.search(r"gasolina|etanol|diesel|[aá]lcool\s+(?:comum|hidratado|combust)", low):
        return None
    found = re.findall(r"qtde?[^:\d]{0,20}:\s*(\d{1,3}[.,]\d{1,4}|\d{1,3})\s*un\s*:\s*(?:lt?|litros?)\b", low)
    return round(float(found[0].replace(",", ".")) * 1000) or None if len(found) == 1 else None


def _store_name(text: str) -> str | None:
    """Razão social: costuma ser a linha antes do 'CNPJ'."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if re.search(r"cnpj", line, re.I):
            for prev in reversed(lines[max(0, i - 3):i]):
                cleaned = prev.strip(" :-")
                if (len(cleaned) >= 3 and not re.search(r"nfc-?e|nota fiscal|consulta|secretaria|fazenda|documento", cleaned, re.I)
                        and re.search(r"[A-Za-z]{3}", cleaned)):
                    return cleaned
            m = re.match(r"(.+?)\s*CNPJ", line, re.I)
            if m and len(m.group(1)) >= 3:
                return m.group(1).strip(" :-")
    return None


def fetch(r: Receipt, timeout: int = 25) -> Receipt:
    resp = requests.get(r.url, timeout=timeout, headers={"User-Agent": UA})
    resp.raise_for_status()
    parse_page(r, resp.text)
    if r.cents is None:  # guarda a página para ajustar o leitor depois
        DEBUG_DIR.mkdir(parents=True, exist_ok=True)
        (DEBUG_DIR / f"{r.key}.html").write_text(resp.text, encoding="utf-8")
        log.warning("Não achei o total no cupom %s. Página salva em %s", r.key, DEBUG_DIR)
    return r


# ---- 3. nome curto da loja
_SUFFIX = re.compile(r"\b(ltda|s\.?/?a\.?|me|epp|eireli|comercio|com[eé]rcio|de alimentos|"
                     r"industria|distribuidora|e cia|cia)\b\.?", re.I)


def short_store(name: str | None) -> str:
    if not name:
        return "Compra"
    n = _SUFFIX.sub(" ", name)
    n = re.sub(r"[^\w\s&'-]", " ", n)
    words = [w for w in n.split() if not w.isdigit()][:4]
    return " ".join(w.capitalize() if len(w) > 3 else w.upper() for w in words) or "Compra"
