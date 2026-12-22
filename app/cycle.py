"""Mês de referência de cada gasto, parcela e salário.

Sem fatura cadastrada: mês do calendário (comportamento original).
Com 'fatura dia 1' (vencimento) e, opcional, 'fecha dia 25': o mês de referência é a
FATURA em que a data cai. Ex.: vence dia 1 e fecha 7 dias antes -> o que acontece de
25/11 a 25/12 vai para a fatura de janeiro, paga com o salário de janeiro.

Meses são inteiros (ano*12 + mês-1) para somar e subtrair fácil.
"""
import calendar
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from .config import TZ

MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
         "agosto", "setembro", "outubro", "novembro", "dezembro"]
DEFAULT_CLOSE_BEFORE = 7  # dias entre o fechamento e o vencimento, se não informado


def _on(ym: int, day: int) -> date:
    y, m = divmod(ym, 12)
    return date(y, m + 1, min(day, calendar.monthrange(y, m + 1)[1]))


def ym_label(ym: int) -> str:
    y, m = divmod(ym, 12)
    return f"{MESES[m][:3]}/{y}"


@dataclass(frozen=True)
class Cycle:
    due_day: int | None = None    # dia do vencimento da fatura (None = mês do calendário)
    close_day: int | None = None  # dia do fechamento (None = 7 dias antes do vencimento)

    @property
    def is_invoice(self) -> bool:
        return bool(self.due_day)

    def due_date(self, ym: int) -> date:
        return _on(ym, self.due_day)

    def closing(self, ym: int) -> date:
        """Último dia de compras que entram na fatura que vence em ym."""
        if not self.close_day:
            return self.due_date(ym) - timedelta(days=DEFAULT_CLOSE_BEFORE)
        # fecha no mesmo mês se o dia do fechamento vem antes do vencimento; senão, no mês anterior
        return _on(ym if self.close_day < self.due_day else ym - 1, self.close_day)

    def ym_of(self, dt) -> int:
        d = dt.date() if isinstance(dt, datetime) else dt
        ym = d.year * 12 + d.month - 1
        if not self.is_invoice:
            return ym
        while d > self.closing(ym):
            ym += 1
        return ym

    def bounds(self, ym: int) -> tuple[datetime, datetime]:
        """[início, fim) do período de referência, no fuso do Brasil."""
        if not self.is_invoice:
            y, m = divmod(ym, 12)
            start = datetime(y, m + 1, 1, tzinfo=TZ)
            y2, m2 = divmod(ym + 1, 12)
            return start, datetime(y2, m2 + 1, 1, tzinfo=TZ)
        start = self.closing(ym - 1) + timedelta(days=1)
        end = self.closing(ym) + timedelta(days=1)
        return datetime.combine(start, time(0), tzinfo=TZ), datetime.combine(end, time(0), tzinfo=TZ)

    def label(self, ym: int) -> str:
        """'novembro/2026' ou 'fatura de janeiro/2027 (25/11 a 25/12)'."""
        y, m = divmod(ym, 12)
        if not self.is_invoice:
            return f"{MESES[m]}/{y}"
        s, e = self.bounds(ym)
        return f"fatura de {MESES[m]}/{y} ({s:%d/%m} a {(e - timedelta(days=1)):%d/%m})"

    def short(self, ym: int) -> str:
        """'no mês' ou 'na fatura jan/2027' — para frases curtas."""
        return f"na fatura {ym_label(ym)}" if self.is_invoice else "no mês"

    def payday(self, ym: int, pay_day: int) -> date:
        """Salário que paga o período ym: o que cai no próprio mês ym."""
        return _on(ym, pay_day)


def get_cycle(db, chat_id) -> Cycle:
    return Cycle(db.setting(chat_id, "fatura_dia"), db.setting(chat_id, "fatura_fecha"))
