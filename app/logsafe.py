"""Formatação de log que nunca grava o token do bot nem a chave da IA.

Erros de rede do 'requests' trazem a URL da API do Telegram, e essa URL contém o token.
"""
import logging

from . import config


class RedactingFormatter(logging.Formatter):
    def format(self, record):
        text = super().format(record)
        for secret in (config.TELEGRAM_BOT_TOKEN, config.GEMINI_API_KEY):
            if secret:
                text = text.replace(secret, "<token>")
        return text
