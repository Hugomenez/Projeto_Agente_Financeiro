"""Persistência em SQLite (arquivo local, custo zero). Datas guardadas em UTC."""
import sqlite3
from contextlib import closing
from pathlib import Path

from .textutil import norm

SCHEMA = """
CREATE TABLE IF NOT EXISTS expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    ts_utc TEXT NOT NULL,
    cents INTEGER NOT NULL,
    description TEXT NOT NULL,
    category TEXT NOT NULL,
    pay_type TEXT,
    card TEXT
);
CREATE INDEX IF NOT EXISTS idx_expenses_chat_ts ON expenses(chat_id, ts_utc);
CREATE TABLE IF NOT EXISTS limits (
    chat_id INTEGER NOT NULL,
    category TEXT NOT NULL,
    cents INTEGER NOT NULL,
    PRIMARY KEY (chat_id, category)
);
CREATE TABLE IF NOT EXISTS learned (
    chat_id INTEGER NOT NULL,
    word TEXT NOT NULL,
    category TEXT NOT NULL,
    PRIMARY KEY (chat_id, word)
);
CREATE TABLE IF NOT EXISTS settings (
    chat_id INTEGER NOT NULL,
    key TEXT NOT NULL,
    value INTEGER NOT NULL,
    PRIMARY KEY (chat_id, key)
);
CREATE TABLE IF NOT EXISTS fixed (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    description TEXT NOT NULL,
    cents INTEGER NOT NULL,
    category TEXT NOT NULL,
    due_day INTEGER
);
CREATE TABLE IF NOT EXISTS receipts (
    chat_id INTEGER NOT NULL,
    nfce_key TEXT NOT NULL,          -- chave de acesso do cupom: evita registrar duas vezes
    expense_id INTEGER NOT NULL,
    PRIMARY KEY (chat_id, nfce_key)
);
CREATE TABLE IF NOT EXISTS installments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    description TEXT NOT NULL,
    cents INTEGER NOT NULL,          -- valor de cada parcela
    card TEXT,
    start_ym INTEGER NOT NULL,       -- mês da 1ª parcela restante (ano*12 + mês-1)
    count INTEGER NOT NULL           -- parcelas a partir de start_ym
);
CREATE TABLE IF NOT EXISTS annuals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    description TEXT NOT NULL,
    cents INTEGER NOT NULL,          -- valor total de cada ano
    card TEXT,
    start_ym INTEGER NOT NULL,       -- mês da 1ª cobrança (ano*12 + mês-1); repete a cada 12
    count INTEGER NOT NULL           -- parcelas por ano (1 = à vista)
);
CREATE TABLE IF NOT EXISTS fuel (
    expense_id INTEGER PRIMARY KEY,  -- gasto a que o abastecimento pertence
    chat_id INTEGER NOT NULL,
    ml INTEGER,                      -- litros x 1000
    km INTEGER                       -- odômetro no momento do abastecimento
);
CREATE TABLE IF NOT EXISTS pending (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    payload TEXT NOT NULL,           -- leitura da foto (JSON) esperando o "sim"
    created_utc TEXT NOT NULL
);
"""


class Database:
    def __init__(self, path: str):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._memory = sqlite3.connect(":memory:") if self.path == ":memory:" else None
        with self._conn() as c:
            c.executescript(SCHEMA)

    def _conn(self):
        if self._memory is not None:
            return self._memory
        c = sqlite3.connect(self.path)
        c.row_factory = sqlite3.Row
        return c

    def _run(self, sql, params=(), fetch=None):
        conn = self._conn()
        conn.row_factory = sqlite3.Row
        try:
            cur = conn.execute(sql, params)
            conn.commit()
            if fetch == "all":
                return cur.fetchall()
            if fetch == "one":
                return cur.fetchone()
            return cur
        finally:
            if self._memory is None:
                conn.close()

    # ---- gastos
    def add_expense(self, chat_id, ts_utc, cents, description, category, pay_type, card) -> int:
        cur = self._run(
            "INSERT INTO expenses (chat_id, ts_utc, cents, description, category, pay_type, card)"
            " VALUES (?,?,?,?,?,?,?)",
            (chat_id, ts_utc, cents, description, category, pay_type, card),
        )
        return cur.lastrowid

    def delete_expense(self, chat_id, expense_id) -> sqlite3.Row | None:
        row = self._run(
            "SELECT * FROM expenses WHERE chat_id=? AND id=?", (chat_id, expense_id), "one"
        )
        if row:
            self._run("DELETE FROM expenses WHERE chat_id=? AND id=?", (chat_id, expense_id))
            self._run("DELETE FROM fuel WHERE chat_id=? AND expense_id=?", (chat_id, expense_id))
        return row

    def last_expense(self, chat_id):
        return self._run(
            "SELECT * FROM expenses WHERE chat_id=? ORDER BY id DESC LIMIT 1", (chat_id,), "one"
        )

    def first_expense_ts(self, chat_id) -> str | None:
        return self._run("SELECT MIN(ts_utc) AS t FROM expenses WHERE chat_id=?", (chat_id,), "one")["t"]

    def recent(self, chat_id, n=10):
        return self._run(
            "SELECT * FROM expenses WHERE chat_id=? ORDER BY ts_utc DESC, id DESC LIMIT ?",
            (chat_id, n),
            "all",
        )

    def between(self, chat_id, start_utc: str, end_utc: str):
        return self._run(
            "SELECT * FROM expenses WHERE chat_id=? AND ts_utc>=? AND ts_utc<? ORDER BY ts_utc",
            (chat_id, start_utc, end_utc),
            "all",
        )

    def total(self, chat_id, start_utc, end_utc, category=None) -> int:
        sql = "SELECT COALESCE(SUM(cents),0) AS s FROM expenses WHERE chat_id=? AND ts_utc>=? AND ts_utc<?"
        params = [chat_id, start_utc, end_utc]
        if category:
            sql += " AND category=?"
            params.append(category)
        return self._run(sql, params, "one")["s"]

    def known_cards(self, chat_id) -> dict[str, str]:
        rows = self._run(
            "SELECT card FROM expenses WHERE chat_id=? AND card IS NOT NULL"
            " UNION SELECT card FROM installments WHERE chat_id=? AND card IS NOT NULL",
            (chat_id, chat_id),
            "all",
        )
        return {norm(r["card"]): r["card"] for r in rows}

    # ---- limites
    def set_limit(self, chat_id, category, cents):
        self._run(
            "INSERT INTO limits (chat_id, category, cents) VALUES (?,?,?)"
            " ON CONFLICT(chat_id, category) DO UPDATE SET cents=excluded.cents",
            (chat_id, category, cents),
        )

    def remove_limit(self, chat_id, category) -> bool:
        cur = self._run("DELETE FROM limits WHERE chat_id=? AND category=?", (chat_id, category))
        return cur.rowcount > 0

    def limits(self, chat_id) -> dict[str, int]:
        rows = self._run("SELECT category, cents FROM limits WHERE chat_id=?", (chat_id,), "all")
        return {r["category"]: r["cents"] for r in rows}

    # ---- aprendizado de categorias
    def learn(self, chat_id, word, category):
        self._run(
            "INSERT INTO learned (chat_id, word, category) VALUES (?,?,?)"
            " ON CONFLICT(chat_id, word) DO UPDATE SET category=excluded.category",
            (chat_id, word, category),
        )

    def learned(self, chat_id) -> dict[str, str]:
        rows = self._run("SELECT word, category FROM learned WHERE chat_id=?", (chat_id,), "all")
        return {r["word"]: r["category"] for r in rows}

    # ---- alteração genérica (gasto, fixo ou parcela)
    _EDITABLE = {
        "expenses": {"ts_utc", "cents", "description", "category", "pay_type", "card"},
        "fixed": {"description", "cents", "category", "due_day"},
        "installments": {"description", "cents", "card", "start_ym", "count"},
        "annuals": {"description", "cents", "card", "start_ym", "count"},
    }

    def get(self, table, chat_id, row_id):
        assert table in self._EDITABLE
        return self._run(f"SELECT * FROM {table} WHERE chat_id=? AND id=?", (chat_id, row_id), "one")

    def update(self, table, chat_id, row_id, **fields):
        allowed = self._EDITABLE[table]
        fields = {k: v for k, v in fields.items() if k in allowed}
        if fields:
            sets = ", ".join(f"{k}=?" for k in fields)
            self._run(f"UPDATE {table} SET {sets} WHERE chat_id=? AND id=?",
                      (*fields.values(), chat_id, row_id))
        return self.get(table, chat_id, row_id)

    def find_by_description(self, table, chat_id, description):
        """Linha com a mesma descrição (sem acento/maiúscula), para não duplicar fixos e parcelas."""
        assert table in self._EDITABLE
        rows = self._run(f"SELECT * FROM {table} WHERE chat_id=? ORDER BY id DESC", (chat_id,), "all")
        key = norm(description)
        return next((r for r in rows if norm(r["description"]) == key), None)

    # ---- cupons fiscais já lidos
    def receipt_expense(self, chat_id, key):
        """Gasto já registrado para esse cupom (None se nunca foi lido ou se o gasto foi apagado)."""
        row = self._run(
            "SELECT e.* FROM receipts r JOIN expenses e ON e.id = r.expense_id AND e.chat_id = r.chat_id"
            " WHERE r.chat_id=? AND r.nfce_key=?", (chat_id, key), "one")
        return row

    def save_receipt(self, chat_id, key, expense_id):
        self._run(
            "INSERT INTO receipts (chat_id, nfce_key, expense_id) VALUES (?,?,?)"
            " ON CONFLICT(chat_id, nfce_key) DO UPDATE SET expense_id=excluded.expense_id",
            (chat_id, key, expense_id),
        )

    # ---- abastecimentos
    def save_fuel(self, chat_id, expense_id, ml, km):
        """Grava litros e km. None mantém o que já estava gravado."""
        self._run(
            "INSERT INTO fuel (expense_id, chat_id, ml, km) VALUES (?,?,?,?)"
            " ON CONFLICT(expense_id) DO UPDATE SET ml=COALESCE(excluded.ml, ml),"
            " km=COALESCE(excluded.km, km)",
            (expense_id, chat_id, ml, km),
        )

    def fuel_of(self, chat_id, expense_id):
        return self._run("SELECT * FROM fuel WHERE chat_id=? AND expense_id=?", (chat_id, expense_id), "one")

    def fuel_rows(self, chat_id):
        """Abastecimentos com os dados do gasto, do mais antigo para o mais novo."""
        return self._run(
            "SELECT e.id, e.ts_utc, e.cents, e.description, f.ml, f.km FROM fuel f"
            " JOIN expenses e ON e.id = f.expense_id AND e.chat_id = f.chat_id"
            " WHERE f.chat_id=? ORDER BY e.ts_utc, e.id", (chat_id,), "all")

    # ---- fotos lidas pela IA esperando confirmação
    def add_pending(self, chat_id, payload: str, created_utc: str):
        self._run("INSERT INTO pending (chat_id, payload, created_utc) VALUES (?,?,?)",
                  (chat_id, payload, created_utc))

    def pending(self, chat_id, since_utc: str):
        """Fila de confirmações, da mais antiga para a mais nova. Apaga as vencidas."""
        self._run("DELETE FROM pending WHERE chat_id=? AND created_utc<?", (chat_id, since_utc))
        return self._run("SELECT * FROM pending WHERE chat_id=? ORDER BY id", (chat_id,), "all")

    def delete_pending(self, chat_id, pending_id):
        self._run("DELETE FROM pending WHERE chat_id=? AND id=?", (chat_id, pending_id))

    # ---- configurações (salário, meta de economia)
    def set_setting(self, chat_id, key, value: int | None):
        if value is None:
            self._run("DELETE FROM settings WHERE chat_id=? AND key=?", (chat_id, key))
            return
        self._run(
            "INSERT INTO settings (chat_id, key, value) VALUES (?,?,?)"
            " ON CONFLICT(chat_id, key) DO UPDATE SET value=excluded.value",
            (chat_id, key, value),
        )

    def setting(self, chat_id, key) -> int | None:
        row = self._run("SELECT value FROM settings WHERE chat_id=? AND key=?", (chat_id, key), "one")
        return row["value"] if row else None

    # ---- gastos fixos
    def add_fixed(self, chat_id, description, cents, category, due_day) -> int:
        cur = self._run(
            "INSERT INTO fixed (chat_id, description, cents, category, due_day) VALUES (?,?,?,?,?)",
            (chat_id, description, cents, category, due_day),
        )
        return cur.lastrowid

    def fixed(self, chat_id):
        return self._run(
            "SELECT * FROM fixed WHERE chat_id=? ORDER BY COALESCE(due_day, 99), id", (chat_id,), "all"
        )

    def delete_fixed(self, chat_id, fixed_id):
        row = self._run("SELECT * FROM fixed WHERE chat_id=? AND id=?", (chat_id, fixed_id), "one")
        if row:
            self._run("DELETE FROM fixed WHERE chat_id=? AND id=?", (chat_id, fixed_id))
        return row

    # ---- gastos anuais
    def add_annual(self, chat_id, description, cents, card, start_ym, count) -> int:
        cur = self._run(
            "INSERT INTO annuals (chat_id, description, cents, card, start_ym, count)"
            " VALUES (?,?,?,?,?,?)",
            (chat_id, description, cents, card, start_ym, count),
        )
        return cur.lastrowid

    def annuals(self, chat_id):
        return self._run("SELECT * FROM annuals WHERE chat_id=? ORDER BY id", (chat_id,), "all")

    def delete_annual(self, chat_id, annual_id):
        row = self.get("annuals", chat_id, annual_id)
        if row:
            self._run("DELETE FROM annuals WHERE chat_id=? AND id=?", (chat_id, annual_id))
        return row

    # ---- parcelas
    def add_installment(self, chat_id, description, cents, card, start_ym, count) -> int:
        cur = self._run(
            "INSERT INTO installments (chat_id, description, cents, card, start_ym, count)"
            " VALUES (?,?,?,?,?,?)",
            (chat_id, description, cents, card, start_ym, count),
        )
        return cur.lastrowid

    def installments(self, chat_id):
        return self._run("SELECT * FROM installments WHERE chat_id=? ORDER BY id", (chat_id,), "all")

    def delete_installment(self, chat_id, inst_id):
        row = self._run(
            "SELECT * FROM installments WHERE chat_id=? AND id=?", (chat_id, inst_id), "one"
        )
        if row:
            self._run("DELETE FROM installments WHERE chat_id=? AND id=?", (chat_id, inst_id))
        return row
