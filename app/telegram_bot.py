"""Canal Telegram por long polling: não precisa de servidor público nem de webhook."""
import logging
import os
import socket
import tempfile
import time

import requests

from . import config
from .db import Database
from .service import handle_message, handle_receipt, handle_voice

log = logging.getLogger("agente-gastos")


def _api(method: str) -> str:
    return f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/{method}"


def send(chat_id: int, text: str) -> None:
    r = requests.post(_api("sendMessage"), json={"chat_id": chat_id, "text": text}, timeout=20)
    if not r.ok:
        log.warning("Falha ao enviar mensagem: %s %s", r.status_code, r.text[:200])


def typing(chat_id: int) -> None:
    try:
        requests.post(_api("sendChatAction"), json={"chat_id": chat_id, "action": "typing"}, timeout=10)
    except requests.RequestException:
        pass


def download(file_id: str, dest_dir: str) -> str:
    """Baixa um arquivo do Telegram (limite da API de bots: 20 MB) e devolve o caminho local."""
    info = requests.get(_api("getFile"), params={"file_id": file_id}, timeout=20).json()
    if not info.get("ok"):
        raise RuntimeError(info.get("description", "getFile falhou"))
    file_path = info["result"]["file_path"]
    url = f"https://api.telegram.org/file/bot{config.TELEGRAM_BOT_TOKEN}/{file_path}"
    local = os.path.join(dest_dir, os.path.basename(file_path))
    with requests.get(url, timeout=60, stream=True) as r:
        r.raise_for_status()
        with open(local, "wb") as f:
            for chunk in r.iter_content(64 * 1024):
                f.write(chunk)
    return local


def _media_reply(db: Database, chat_id: int, msg: dict) -> str | None:
    """Áudio ou foto -> resposta. None se a mensagem não for mídia que o bot entende."""
    audio = msg.get("voice") or msg.get("audio")
    doc = msg.get("document") or {}
    image_id = (msg["photo"][-1]["file_id"] if msg.get("photo")
                else doc.get("file_id") if (doc.get("mime_type") or "").startswith("image/") else None)
    if not audio and not image_id:
        return None

    typing(chat_id)
    with tempfile.TemporaryDirectory() as tmp:
        if audio:
            from . import speech
            if not speech.model_ready():
                send(chat_id, "⏳ Preparando o reconhecimento de voz. Na primeira vez ele baixa o "
                              "modelo e pode levar alguns minutos…")
            path = download(audio["file_id"], tmp)
            transcript = speech.transcribe(path)
            log.info("Áudio transcrito: %r", transcript)
            return handle_voice(db, chat_id, transcript)

        from . import receipt
        path = download(image_id, tmp)
        rec = receipt.parse_qr(receipt.read_qr(path) or "")
        if rec:  # a página da Sefaz traz loja, data e pagamento (e o valor, no QR comum)
            try:
                receipt.fetch(rec)
            except requests.RequestException as exc:
                log.warning("Sefaz indisponível: %s", exc)
        return handle_receipt(db, chat_id, rec, msg.get("caption") or "")


_LOCK_PORT = 47231  # porta local usada só como trava: duas cópias não conseguem abrir a mesma
ALREADY_RUNNING = 3  # código de saída quando outra cópia já está no ar (o vigia não insiste)


def _single_instance_lock() -> socket.socket:
    """Impede duas cópias do bot no mesmo PC (cada uma responderia às mesmas mensagens)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", _LOCK_PORT))
    except OSError:
        s.close()
        msg = "O bot já está rodando em outra janela/terminal. Feche aquela cópia antes de abrir outra."
        log.error(msg)
        raise SystemExit(ALREADY_RUNNING)
    return s


def run() -> None:
    if not config.TELEGRAM_BOT_TOKEN:
        raise SystemExit("Defina TELEGRAM_BOT_TOKEN no arquivo .env (veja o README).")

    lock = _single_instance_lock()  # noqa: F841  (mantém a porta ocupada enquanto roda)
    db = Database(config.DB_PATH)
    offset = None
    log.info("Bot no ar. Aguardando mensagens… (Ctrl+C para parar)")

    while True:
        try:
            params = {"timeout": 50, "allowed_updates": '["message"]'}
            if offset is not None:
                params["offset"] = offset
            resp = requests.get(_api("getUpdates"), params=params, timeout=60)
            if resp.status_code == 409:
                log.error("Outra cópia do bot está rodando (talvez em outro PC). "
                          "Deixe só uma ligada. Tentando de novo em 30s.")
                time.sleep(30)
                continue
            resp.raise_for_status()
            for update in resp.json().get("result", []):
                offset = update["update_id"] + 1
                msg = update.get("message") or {}
                text = msg.get("text")
                chat_id = (msg.get("chat") or {}).get("id")
                if chat_id is None:
                    continue
                if chat_id not in config.ALLOWED_CHAT_IDS:
                    send(chat_id, f"Seu chat id é {chat_id}.\nColoque em ALLOWED_CHAT_IDS no .env "
                                  "e reinicie o bot para liberar o acesso.")
                    continue
                try:
                    reply = handle_message(db, chat_id, text) if text else _media_reply(db, chat_id, msg)
                except Exception:  # um erro numa mensagem não derruba o bot
                    log.exception("Erro ao processar: %r", text or list(msg))
                    reply = "Ops, deu erro ao processar essa mensagem. Tente de outro jeito."
                if reply is None:
                    reply = ("Ainda não entendo esse tipo de mensagem. Mande texto, áudio "
                             "ou foto do cupom fiscal (com o QR code).")
                send(chat_id, reply)
        except KeyboardInterrupt:
            log.info("Encerrado.")
            return
        except requests.RequestException as exc:
            log.warning("Rede indisponível (%s). Tentando de novo em 5s.", exc)
            time.sleep(5)
