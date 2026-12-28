"""Configuração lida do .env (nada de segredo no código)."""
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()

TZ = ZoneInfo("America/Sao_Paulo")

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()

ALLOWED_CHAT_IDS = {
    int(x)
    for x in os.getenv("ALLOWED_CHAT_IDS", "").replace(" ", "").split(",")
    if x.lstrip("-").isdigit()
}

# Leitura de foto por IA (opcional). Sem a chave, o bot só usa o QR code do cupom.
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "").strip() or "gemini-3.1-flash-lite"
_max_fotos = os.getenv("GEMINI_MAX_FOTOS_MES", "").strip()
GEMINI_MAX_FOTOS_MES = int(_max_fotos) if _max_fotos.isdigit() else 100

DB_PATH = os.getenv(
    "DB_PATH",
    str(Path(__file__).resolve().parent.parent / "data" / "gastos.db"),
)
