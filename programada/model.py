"""Estructures de dades.

Vocabulari:
  Agenda       una fila de la cobertura d'un centre: data, sala, franja, modalitat, òrgan
               o sistema i nombre d'exploracions.
  Unitat       als centres que treballen a SAP s'assignen agendes senceres; a la
               plataforma, el RIS i RM3 virtual s'assignen exploracions (es poden repartir).
  Fixa         activitat programada fixa: el quadre setmanal pactat amb cada radiòleg.
  Extra        activitat addicional: mitjana i màxim setmanals que cadascú pot assumir.
  Roda         els radiòlegs que habitualment informen un centre, per ordre de prioritat.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import ClassVar, Optional

from .normalize import WEEKDAY_SHORT, SPEC_LABEL, fold, iso_label, norm_key

ERROR, AVIS, INFO = 'Error', 'Avís', 'Info'
FIXA, EXTRA = 'Fixa', 'Extra'
AGENDA, ESTUDIS = 'Agendes', 'Exploracions'
PROPOSTA, VALIDADA, CANVIADA = 'Proposta', 'Validada', 'Canviada'


@dataclass
class DataWarning:
    level: str
    category: str
    message: str
    source: str = ''
    suggestion: str = ''

    def as_row(self) -> dict:
        return {'Nivell': self.level, 'Categoria': self.category, 'Missatge': self.message,
                'Origen': self.source, 'Suggeriment': self.suggestion}


@dataclass
class Params:
    margin: float = 0.20              # marge sobre el màxim setmanal per no partir una agenda
    min_chunk: int = 5                # lot mínim quan es reparteixen exploracions
    weight_low: float = 1.0           # multiplicadors de complexitat
    weight_normal: float = 1.0
    weight_high: float = 1.0
    outside_roster: bool = True       # si ningú de la roda pot, proposar algú de fora (marcat)
    fill_fixed: bool = True           # l'activitat d'altres centres també completa els estudis fixos
    time_limit_s: float = 15.0
    reply_to: str = ''                # bústia de Gestió TD per a les respostes
    signature: str = 'Gestió de Telediagnòstic · IDI'

    LIMITS: ClassVar[dict] = {'margin': (0.0, 1.0), 'min_chunk': (1, 50), 'weight_low': (0.1, 5.0),
                              'weight_normal': (0.1, 5.0), 'weight_high': (0.1, 5.0), 'time_limit_s': (1.0, 120.0)}

    def clamp(self) -> 'Params':
        for name, (lo, hi) in self.LIMITS.items():
            v = min(hi, max(lo, getattr(self, name)))
            setattr(self, name, int(round(v)) if isinstance(lo, int) else float(v))
        return self

    def weight(self, complexity: str) -> float:
        return {'Alta': self.weight_high, 'Baixa': self.weight_low}.get(complexity, self.weight_normal)


@dataclass
class Radiologist:
    name: str
    key: str
    email: str = ''
    specs: list = field(default_factory=list)          # 'N', 'B', 'SMS', 'C', 'MA', 'PR'
    mods: list = field(default_factory=list)           # 'TC', 'RM'
    fixed_min: float = 0.0                             # estudis fixos setmanals
    fixed_max: float = 0.0
    fixed_centres: list = field(default_factory=list)  # claus de centre en ordre de prioritat
    mean: float = 0.0                                  # extra: mitjana setmanal que pot assumir
    max: float = 0.0                                   # extra: màxim setmanal
    mod_mean: dict = field(default_factory=dict)       # {'TC': 20} si ho dona per modalitat
    mod_max: dict = field(default_factory=dict)
    extra_centres: list = field(default_factory=list)
    extra_active: bool = True
    in_fixed: bool = False
    in_extra: bool = False
    guard: str = ''
    notes: str = ''
    sources: list = field(default_factory=list)

    @property
    def extra_mean(self) -> float:
        return self.mean if self.extra_active else 0.0

    @property
    def extra_max(self) -> float:
        return self.max if self.extra_active else 0.0

    def covers(self, need: list) -> bool:
        """'COL' (columna) la fan neuro i múscul; pròstata, qui fa body."""
        for s in need:
            if s == 'COL':
                if not ({'N', 'SMS'} & set(self.specs)):
                    return False
            elif s == 'PR':
                if not ({'PR', 'B'} & set(self.specs)):
                    return False
            elif s not in self.specs:
                return False
        return True

    def does(self, mod: str) -> bool:
        return not mod or mod in self.mods


@dataclass
class Centre:
    key: str
    name: str
    aliases: list = field(default_factory=list)
    entry: str = ''                   # SAP, RIS, Plataforma
    unit: str = AGENDA
    protocol: bool = False            # cal protocol·litzar abans: avisar amb dies
    notice_days: int = 0
    only_roster: bool = False         # accés restringit (p. ex. RIS): només la roda
    rotate_weeks: int = 0             # màxim de setmanes seguides amb la mateixa agenda (0 = sense límit)
    count_patients: bool = False      # comptar pacients quan la cobertura els diu ('18 PACIENTS')
    fixed_roster: list = field(default_factory=list)    # hi fan activitat fixa (claus, per ordre)
    extra_roster: list = field(default_factory=list)    # hi fan activitat extra
    default_mods: list = field(default_factory=list)
    default_specs: list = field(default_factory=list)
    notes: str = ''
    row: int = 0

    @property
    def roster(self) -> list:
        return list(dict.fromkeys(self.fixed_roster + self.extra_roster))


RULE_KINDS = ('Exclusiu', 'Ordre', 'Fix', 'Primer', 'Compta')


@dataclass
class Rule:
    """Exclusiu: només aquests · Ordre: opció 1, 2, 3 · Fix: sempre d'aquest radiòleg ·
    Primer: rep l'extra abans que els altres, fins a N estudis (o la seva mitjana) · Compta:
    l'agenda val N estudis per a ell/a."""
    kind: str
    centre: str = ''
    mod: str = ''
    organ: str = ''
    room: str = ''
    franja: str = ''
    weekday: Optional[int] = None
    weekend: bool = False
    rads: list = field(default_factory=list)      # claus
    names: list = field(default_factory=list)     # noms (també dels que no tenen perfil)
    value: float = 0.0
    notes: str = ''
    row: int = 0

    def matches(self, b: 'Block') -> bool:
        if self.centre and self.centre != b.centre:
            return False
        if self.mod and b.mod and self.mod != b.mod:
            return False
        if self.organ and self.organ not in b.specs:
            return False
        if self.room and self.room not in b.room_key:
            return False
        if self.franja and b.franja and self.franja != b.franja:
            return False
        if self.weekday is not None and (b.date is None or b.date.weekday() != self.weekday):
            return False
        if self.weekend and (b.date is None or b.date.weekday() < 5):
            return False
        return True


@dataclass
class Block:
    """Un bloc per assignar en una setmana: una agenda (SAP) o un volum d'exploracions."""
    id: str
    centre: str                       # clau de centre
    centre_name: str
    week: dt.date                     # dilluns
    date: Optional[dt.date]
    date_end: Optional[dt.date]
    mod: str
    franja: str
    room: str
    specs: list
    organ_text: str
    n: int                            # exploracions
    unit: str = AGENDA
    complexity: str = ''
    patients: Optional[int] = None
    load: float = 0.0                 # càrrega que compta per a la capacitat
    fixed: list = field(default_factory=list)       # radiòlegs ja assignats a la cobertura (claus)
    fixed_text: str = ''
    notes: str = ''
    source: str = ''
    protocol: bool = False
    estimated_week: bool = False      # volum mensual repartit per setmanes
    locked: bool = False              # ja validada en una proposta anterior de la mateixa setmana
    carried_from: Optional[dt.date] = None    # pendent d'una setmana anterior
    avoid: list = field(default_factory=list)       # radiòlegs que Gestió TD ja ha rebutjat per a aquest bloc

    @property
    def room_key(self) -> str:
        return norm_key(self.room)

    @property
    def divisible(self) -> bool:
        return self.unit == ESTUDIS

    def when(self) -> str:
        if self.date is None:
            return f"setmana {iso_label(self.week)}"
        s = f"{WEEKDAY_SHORT[self.date.weekday()]} {self.date:%d/%m}"
        if self.date_end and self.date_end != self.date:
            s += f" i {WEEKDAY_SHORT[self.date_end.weekday()]} {self.date_end:%d/%m}"
        return s

    def organ_label(self) -> str:
        return '/'.join(SPEC_LABEL.get(s, s) for s in self.specs) or self.organ_text

    def slot(self) -> tuple:
        """La mateixa agenda d'una setmana a l'altra (per a la rotació)."""
        return (self.centre, self.room_key, self.franja, self.date.weekday() if self.date else None, self.mod)

    def label(self) -> str:
        parts = [self.centre_name, self.when(), self.franja, self.room, self.mod, self.organ_label()]
        return ' · '.join(p for p in parts if p and fold(p) != '')


@dataclass
class Assignment:
    block_id: str
    rad: str                          # clau de radiòleg (o nom si no té perfil)
    name: str
    n: int
    load: float
    extra: float = 0.0                # part de la càrrega que passa dels fixos i compta com a extra
    reason: str = ''
    rank: int = 0                     # prioritat del centre per a aquest radiòleg (1 = principal)
    flags: list = field(default_factory=list)
    status: str = PROPOSTA            # Proposta | Validada | Canviada (per Gestió TD)
    comment: str = ''
    was: str = ''                     # a qui ho havia proposat l'eina, si Gestió TD ho ha canviat

    @property
    def kind(self) -> str:
        """Fixa o Extra; si una agenda és part i part, el que pesa més."""
        return EXTRA if self.extra > self.load / 2 else FIXA

    @property
    def n_extra(self) -> int:
        """Estudis que compten com a extra."""
        return min(self.n, int(self.n * self.extra / self.load + 0.5)) if self.load else 0

    @property
    def kind_text(self) -> str:
        e = self.n_extra
        return FIXA if e == 0 else EXTRA if e == self.n else f"{self.n - e} fixa + {e} extra"


@dataclass
class Pending:
    block_id: str
    n: int
    reasons: list = field(default_factory=list)
    candidates: list = field(default_factory=list)
    comment: str = ''
    avoid: list = field(default_factory=list)       # a qui no s'ha de tornar a proposar


@dataclass
class Config:
    source: str
    radiologists: dict
    centres: dict
    rules: list
    params: Params
    absences: dict = field(default_factory=dict)      # clau -> {data: codi}
    warnings: list = field(default_factory=list)
    names: object = None

    def absent_fraction(self, key: str, monday: dt.date) -> float:
        """Part de la setmana laboral que el radiòleg no hi és (dl-dv)."""
        ab = self.absences.get(key, {})
        days = [monday + dt.timedelta(days=i) for i in range(5)]
        return sum(1.0 if ab.get(d) in ('V', 'B', 'C', 'A') else 0.5 if ab.get(d) == 'M' else 0.0 for d in days) / 5

    def absence_text(self, key: str, monday: dt.date) -> str:
        ab = self.absences.get(key, {})
        names = {'V': 'vacances', 'B': 'baixa', 'C': 'congrés/formació', 'A': 'absència', 'M': 'mig dia'}
        days = sorted(d for d in ab if monday <= d <= monday + dt.timedelta(days=6) and ab[d] in names)
        if not days:
            return ''
        kinds = {names[ab[d]] for d in days}
        return f"{'/'.join(sorted(kinds))} {days[0]:%d/%m}" + (f"-{days[-1]:%d/%m}" if len(days) > 1 else '')


@dataclass
class Plan:
    config: Config
    weeks: list                       # dilluns
    blocks: list
    assignments: list
    pendings: list
    warnings: list
    stats: list                       # [(dilluns, estat, segons)]
    generated_at: dt.datetime
    memory: object = None             # el que se sabia abans de la primera setmana
    validated: bool = False           # revisat per Gestió TD
    removed: list = field(default_factory=list)       # refs que Gestió TD ha tret (no les fa TD)
    source: str = ''

    def block(self, bid: str) -> Optional[Block]:
        return next((b for b in self.blocks if b.id == bid), None)

    def blocks_by_id(self) -> dict:
        return {b.id: b for b in self.blocks}

    def of_block(self) -> dict:
        out = {}
        for a in self.assignments:
            out.setdefault(a.block_id, []).append(a)
        return out

    def week_load(self) -> dict:
        """{(radiòleg, dilluns): càrrega}."""
        bm = self.blocks_by_id()
        out = {}
        for a in self.assignments:
            k = (a.rad, bm[a.block_id].week)
            out[k] = out.get(k, 0.0) + a.load
        return out


__all__ = [n for n in dir() if not n.startswith('_')]
