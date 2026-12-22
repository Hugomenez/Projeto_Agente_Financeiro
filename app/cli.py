"""Simulador no terminal: testa o agente sem Telegram."""
from pathlib import Path

from .db import Database
from .service import handle_message


def run() -> None:
    db_path = Path(__file__).resolve().parent.parent / "data" / "simulador.db"
    db = Database(str(db_path))
    print("Simulador do agente de gastos. Digite 'ajuda'. Ctrl+C para sair.\n")
    while True:
        try:
            text = input("você> ")
        except (EOFError, KeyboardInterrupt):
            print()
            return
        print("\nbot>", handle_message(db, 1, text), "\n")
