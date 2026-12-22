"""Formatação de log que nunca grava o token do bot.

Erros de rede do 'requests' trazem a URL da API do Telegram, e essa URL contém o token.
"""
import logging

from . import config


class RedactingFormatter(logging.Formatter):
    def format(self, record):
        text = super().format(record)
        token = config.TELEGRAM_BOT_TOKEN
        return text.replace(token, "<token>") if token else text
