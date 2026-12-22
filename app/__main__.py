"""python -m app        -> liga o bot do Telegram
python -m app sim    -> simulador no terminal

Também roda escondido (pythonw, pelo início automático do Windows): aí não existe
terminal, então tudo vai para data/bot.log.
"""
import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

# pythonw não tem terminal: sys.stdout/stderr são None e qualquer print/barra de
# progresso (ex.: download do modelo de voz) derrubaria o programa.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

from .logsafe import RedactingFormatter  # noqa: E402  (nunca grava o token)

LOG_FILE = Path(__file__).resolve().parent.parent / "data" / "bot.log"
LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
fmt = "%(asctime)s %(levelname)s %(message)s"

file_handler = RotatingFileHandler(LOG_FILE, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
console_handler = logging.StreamHandler()
for h in (file_handler, console_handler):
    h.setFormatter(RedactingFormatter(fmt))
logging.basicConfig(level=logging.INFO, handlers=[console_handler, file_handler])
for noisy in ("httpx", "httpx2", "huggingface_hub", "urllib3"):
    logging.getLogger(noisy).setLevel(logging.WARNING)

def watchdog() -> None:
    """python -m app vigia: mantém o bot no ar e o religa se ele cair (início automático)."""
    import subprocess
    import time

    from .telegram_bot import ALREADY_RUNNING

    log = logging.getLogger("agente-gastos")
    wait = 10
    while True:
        started = time.monotonic()
        code = subprocess.call([sys.executable, "-m", "app"], cwd=str(LOG_FILE.parent.parent))
        if code == ALREADY_RUNNING:
            log.info("Vigia: o bot já está rodando em outra cópia; o vigia vai encerrar.")
            return
        if time.monotonic() - started > 300:
            wait = 10  # rodou bem por um tempo: volta a religar rápido
        log.warning("Vigia: o bot parou (código %s). Religando em %ss.", code, wait)
        time.sleep(wait)
        wait = min(wait * 2, 300)  # erro repetido (ex.: sem token): espera mais a cada vez


mode = sys.argv[1] if len(sys.argv) > 1 else ""
if mode == "sim":
    from .cli import run
elif mode == "vigia":
    run = watchdog
else:
    from .telegram_bot import run

try:
    run()
except SystemExit as exc:  # ex.: token ausente -> fica registrado no log
    if isinstance(exc.code, str):
        logging.getLogger("agente-gastos").error("%s", exc.code)
    raise
except Exception:
    logging.getLogger("agente-gastos").exception("O bot parou por um erro inesperado")
    raise
