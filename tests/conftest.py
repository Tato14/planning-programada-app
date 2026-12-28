"""Eines per als tests: un quadre petit fet a mà i la demo sencera. Tot és fictici."""
from __future__ import annotations

import datetime as dt
import io
import sys
from pathlib import Path

import openpyxl
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from programada.config_io import load_config  # noqa: E402
from programada.coverage_io import Coverage, CovRow, load_coverage, weekly_blocks  # noqa: E402
from programada.demo import WEEKS, demo_config, demo_coverages  # noqa: E402
from programada.engine import make_plan  # noqa: E402
from programada.model import AGENDA, Centre, Config, ESTUDIS, Params, Radiologist, Rule  # noqa: E402
from programada.names import NameIndex  # noqa: E402

MON = dt.date(2027, 1, 4)
WEEK = dt.timedelta(days=7)


def rad(name, specs='N', mods='RM', fixed=None, fixed_centres=(), mean=0, top=0, centres=(), **kw):
    """rad('Alpha', 'N/B', 'TC/RM', fixed=30, fixed_centres=['nord'], mean=20, top=40, centres=['sud'])"""
    lo, hi = fixed if isinstance(fixed, tuple) else (fixed or 0, fixed or 0)
    return Radiologist(name=f"{name}, {name[0]}na", key=name.lower(), email=f"{name.lower()}@exemple.org", specs=specs.split('/'), mods=mods.split('/'),
                       fixed_min=lo, fixed_max=hi, fixed_centres=list(fixed_centres), in_fixed=bool(fixed), mean=mean, max=top or mean,
                       extra_centres=list(centres), in_extra=bool(mean), **kw)


def centre(key, unit=AGENDA, fixed=(), extra=(), **kw):
    return Centre(key=key, name=key.title(), unit=unit, fixed_roster=list(fixed), extra_roster=list(extra), **kw)


def config(rads, centres, rules=(), absences=None, **params):
    rs = {r.key: r for r in rads}
    for r in rules:
        r.names = r.names or [rs[k].name for k in r.rads]
    cfg = Config('prova', rs, {c.key: c for c in centres}, list(rules), Params(**{'time_limit_s': 5, **params}), absences or {})
    cfg.names = NameIndex(rs)
    return cfg


def rule(kind, *rads, **kw):
    return Rule(kind=kind, rads=list(rads), **kw)


def agenda(centre, day, n, specs='N', mod='RM', franja='Tarda', room='RM1', week=MON, fixed=None, **kw):
    """Una fila de cobertura: agenda('nord', 0, 20) és el dilluns."""
    d = week + dt.timedelta(days=day)
    return CovRow(centre=centre, centre_name=centre.title(), date=d, date_end=d, week=week, month=None, mod=mod, franja=franja, room=room,
                  specs=specs.split('/') if specs else [], organ_text=specs, n=n, patients=None, complexity=kw.get('complexity', ''), notes='',
                  fixed_text='', fixed=fixed, source=f"{centre} {day} {franja} {room}", file='prova.xlsx')


def volume(centre, n, specs='B', mod='TC', week=MON):
    return CovRow(centre=centre, centre_name=centre.title(), date=None, date_end=None, week=week, month=None, mod=mod, franja='', room='',
                  specs=specs.split('/'), organ_text=specs, n=n, patients=None, complexity='', notes='', fixed_text='', fixed=None,
                  source=f"{centre} volum", file='prova.xlsx')


def plan_of(cfg, rows, weeks=(MON,), memory=None, respect=True):
    return make_plan(cfg, list(weeks), weekly_blocks(Coverage(rows=list(rows)), cfg, list(weeks), respect), [], memory)


def who(plan, **where):
    """Radiòlegs assignats als blocs que compleixen where (centre=, room=, mod=, week=)."""
    bm = plan.blocks_by_id()
    return [a.rad for a in plan.assignments if all(getattr(bm[a.block_id], k) == v for k, v in where.items())]


def loads(plan) -> dict:
    out = {}
    for a in plan.assignments:
        f, e = out.get(a.rad, (0, 0))
        out[a.rad] = (f + a.load - a.extra, e + a.extra)
    return out


def book(sheets: dict) -> io.BytesIO:
    """{'Full': [files]} -> Excel en memòria."""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(list(r))
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


@pytest.fixture(scope='session')
def demo_cfg():
    name, data = demo_config()
    return load_config(io.BytesIO(data), name)


@pytest.fixture(scope='session')
def demo_cov(demo_cfg):
    return load_coverage(demo_coverages(), demo_cfg)


@pytest.fixture(scope='session')
def demo_plan(demo_cfg, demo_cov):
    return make_plan(demo_cfg, WEEKS, weekly_blocks(demo_cov, demo_cfg, WEEKS), demo_cov.warnings)


__all__ = [n for n in dir() if not n.startswith('_')] + ['ESTUDIS']
