"""El que l'eina recorda d'una setmana a l'altra.

Amb les setmanes anteriors (d'aquest mateix càlcul o de la proposta validada que es torna a
carregar) se sap:
  - quanta activitat extra porta cadascú, per compensar-la
  - quanta en va fer la setmana passada, per no encadenar dues setmanes per sobre del màxim
  - qui ha fet cada agenda, per rotar-la
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass
from typing import Optional

WINDOW = 4            # setmanes anteriors que compten per a l'equitat
WEEK = dt.timedelta(days=7)


@dataclass
class Past:
    """Una assignació ja feta."""
    week: dt.date
    rad: str
    load: float
    extra: float                      # la part que compta com a extra
    slot: Optional[tuple] = None      # l'agenda (centre, sala, franja, dia, modalitat); None als volums


class Memory:
    def __init__(self, cfg, rows=()):
        self.cfg = cfg
        self.rows = []
        self.weeks = set()
        self._extra = defaultdict(float)
        self._slots = defaultdict(set)
        for r in rows:
            self.add(r)

    def add(self, r: Past):
        self.rows.append(r)
        self.weeks.add(r.week)
        self._extra[r.rad, r.week] += r.extra
        if r.slot is not None:
            self._slots[r.slot, r.rad].add(r.week)

    def close(self, week: dt.date):
        """La setmana ja està planificada, encara que algú no hi tingui res."""
        self.weeks.add(week)

    def copy(self) -> 'Memory':
        out = Memory(self.cfg, self.rows)
        out.weeks |= self.weeks
        return out

    def last_extra(self, rad: str, week: dt.date) -> Optional[float]:
        """Extra de la setmana anterior; None si no se'n sap res."""
        return self._extra.get((rad, week - WEEK), 0.0) if week - WEEK in self.weeks else None

    def position(self, r, week: dt.date) -> tuple:
        """(el que podia fer segons la mitjana, el que ha fet) les últimes setmanes conegudes."""
        offered = done = 0.0
        for i in range(1, WINDOW + 1):
            w = week - i * WEEK
            if w in self.weeks:
                offered += r.extra_mean * (1 - self.cfg.absent_fraction(r.key, w))
                done += self._extra.get((r.key, w), 0.0)
        return offered, done

    def streak(self, rad: str, slot: tuple, week: dt.date) -> int:
        """Setmanes seguides, just abans d'aquesta, que fa la mateixa agenda."""
        n, w = 0, week - WEEK
        while w in self._slots.get((slot, rad), ()):
            n, w = n + 1, w - WEEK
        return n
