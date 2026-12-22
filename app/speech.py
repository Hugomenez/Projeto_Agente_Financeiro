"""Áudio -> texto com Whisper rodando no próprio PC (grátis, sem API).

O modelo é baixado uma vez (~460 MB para 'small') e fica em cache.
Troque com WHISPER_MODEL no .env: tiny (rápido, erra mais), base, small (padrão), medium.
"""
import logging
import os
import re
import threading

from .textutil import norm

log = logging.getLogger("agente-gastos")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")  # aviso inofensivo no Windows

# Ajuda o Whisper a escrever números como dígitos e a reconhecer os nomes usados no bot.
PROMPT = ("Mercado 87,50 crédito Nubank. Uber 23,90 débito Inter ontem. Aluguel 1.500 pix. "
          "Farmácia 42 reais. TV 3000 em 10x. Salário, fixo, parcela, resumo, economia.")

_model = None
_lock = threading.Lock()


def model_ready() -> bool:
    return _model is not None


def _get_model():
    global _model
    with _lock:
        if _model is None:
            from faster_whisper import WhisperModel  # import pesado: só quando precisar
            name = os.getenv("WHISPER_MODEL", "small")
            log.info("Carregando modelo de voz '%s' (na 1ª vez ele é baixado)…", name)
            _model = WhisperModel(name, device="cpu", compute_type="int8")
            log.info("Modelo de voz pronto.")
    return _model


def transcribe(path: str) -> str:
    segments, _ = _get_model().transcribe(
        path, language="pt", initial_prompt=PROMPT, vad_filter=True, beam_size=5,
    )
    return " ".join(s.text.strip() for s in segments).strip()


# ---- números falados -> dígitos
UNITS = {"zero": 0, "um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "quatro": 4, "cinco": 5,
         "seis": 6, "sete": 7, "oito": 8, "nove": 9, "dez": 10, "onze": 11, "doze": 12,
         "treze": 13, "quatorze": 14, "catorze": 14, "quinze": 15, "dezesseis": 16,
         "dezessete": 17, "dezoito": 18, "dezenove": 19}
TENS = {"vinte": 20, "trinta": 30, "quarenta": 40, "cinquenta": 50, "sessenta": 60,
        "setenta": 70, "oitenta": 80, "noventa": 90}
HUNDREDS = {"cem": 100, "cento": 100, "duzentos": 200, "duzentas": 200, "trezentos": 300,
            "trezentas": 300, "quatrocentos": 400, "quatrocentas": 400, "quinhentos": 500,
            "quinhentas": 500, "seiscentos": 600, "seiscentas": 600, "setecentos": 700,
            "setecentas": 700, "oitocentos": 800, "oitocentas": 800, "novecentos": 900,
            "novecentas": 900}
NUMBER_WORDS = {**UNITS, **TENS, **HUNDREDS}
# 'um'/'uma' sozinhos são artigo ("uma pizza"), a não ser antes destas palavras
UM_OK_BEFORE = {"real", "reais", "mil", "centavo", "centavos", "x", "vez", "vezes", "parcela"}


def _key(word: str) -> str:
    return norm(word.strip(",.;:!?"))


def words_to_digits(text: str) -> str:
    """'oitenta e sete reais' -> '87 reais'; 'dois mil e quinhentos' -> '2500'."""
    words = text.split()
    out: list[str] = []
    i = 0
    while i < len(words):
        if _key(words[i]) not in NUMBER_WORDS and _key(words[i]) != "mil":
            out.append(words[i])
            i += 1
            continue
        total, current, j, used = 0, 0, i, []
        while j < len(words):
            k = _key(words[j])
            if k in NUMBER_WORDS:
                current += NUMBER_WORDS[k]
            elif k == "mil":
                total += (current or 1) * 1000
                current = 0
            elif k == "e" and used and j + 1 < len(words) and (
                    _key(words[j + 1]) in NUMBER_WORDS):
                pass
            else:
                break
            used.append(k)
            if words[j].rstrip()[-1:] in ",.;:!?":  # pontuação encerra o número
                j += 1
                break
            j += 1
        nxt = _key(words[j]) if j < len(words) else ""
        if used in (["um"], ["uma"]) and nxt not in UM_OK_BEFORE:
            out.append(words[i])  # artigo, não número
            i += 1
            continue
        tail = words[j - 1].rstrip()[-1:]
        out.append(str(total + current) + (tail if tail in ",.;:!?" else ""))
        i = j
    return " ".join(out)


def _digit_thousands(text: str) -> str:
    """O Whisper escreve '3 mil', '2,5 mil', '3 mil e 500': vira 3000, 2500, 3500."""
    def joined(m):
        return str(int(m.group(1)) * 1000 + int(m.group(2)))

    def scaled(m):
        return str(round(float(m.group(1).replace(",", ".")) * 1000))

    t = re.sub(r"(?<![\d,.])(\d{1,3})\s+mil\s+e\s+(\d{1,3})(?![\d,])", joined, text, flags=re.I)
    return re.sub(r"(?<![\d,.])(\d{1,3}(?:,\d{1,3})?)\s+mil\b", scaled, t, flags=re.I)


def normalize_spoken(text: str) -> str:
    """Texto do Whisper -> frase no formato que o bot já entende."""
    t = _digit_thousands(text)
    t = words_to_digits(t)
    t = _digit_thousands(t)
    # "87 reais e 50 centavos" -> "87,50"
    t = re.sub(r"(\d+(?:\.\d{3})*)\s*reais\s*(?:e\s*)?(\d{1,2})\s*centavos?",
               lambda m: f"{m.group(1)},{int(m.group(2)):02d}", t, flags=re.I)
    t = re.sub(r"(?<![\d,])(\d{1,2})\s*centavos?", lambda m: f"0,{int(m.group(1)):02d}", t, flags=re.I)
    t = re.sub(r"(\d)\s*(?:reais|real)\b", r"\1", t, flags=re.I)
    t = re.sub(r",(\s)", r"\1", t)          # vírgula de pausa ("Mercado, 87,50, crédito")
    t = re.sub(r"[.!?;]+(\s|$)", r"\1", t)  # ponto final
    return " ".join(t.split())
