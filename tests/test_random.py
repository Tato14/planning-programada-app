"""Casos a l'atzar: quadres, regles, absències i demandes que ningú ha triat. En tots s'ha de complir el
mateix: cap regla trencada, tot assignat o pendent amb motiu, i rellegir l'Excel dona el mateix pla."""
import datetime as dt
import io
import random

import pytest
from conftest import MON, WEEK, Coverage, CovRow, Rule, centre, config, rad, weekly_blocks
from programada.emails import messages
from programada.engine import make_plan
from programada.model import AGENDA, ESTUDIS, RULE_KINDS
from programada.proposal import continue_from, decide, proposal_rows, read_proposal
from programada.validator import check, failures
from programada.writer import write_plan

NAMES = 'Alpha Beta Gamma Delta Epsilon Zeta Eta Theta Iota Kappa Lambda Omicron Pi Rho Sigma Tau Ypsilon'.split()
WEEKS = [MON + i * WEEK for i in range(3)]


def world(seed):
    r = random.Random(seed)
    keys = [f'c{i}' for i in range(r.randint(2, 5))]
    some = lambda pool, lo, hi: r.sample(pool, min(len(pool), r.randint(lo, hi)))
    rads = []
    for n in r.sample(NAMES, r.randint(4, 12)):
        fixed = r.random() < .35
        lo, mean = r.choice([15, 25, 30, 50]), r.choice([8, 12.5, 20, 30, 60]) if not fixed or r.random() < .5 else 0
        x = rad(n, '/'.join(some(['N', 'B', 'SMS'], 1, 3)), r.choice(['TC', 'RM', 'TC/RM']), (lo, lo + r.choice([0, 0, 20])) if fixed else None,
                some(keys, 1, 2) if fixed else (), mean, mean * r.choice([1, 1.5, 2]), some(keys, 0, 3))
        if mean and r.random() < .2:
            x.mod_max = {'TC': x.max * .6, 'RM': x.max * .4}
        x.extra_active = r.random() > .1
        rads.append(x)
    ks = [x.key for x in rads]
    centres = [centre(k, r.choice([AGENDA, AGENDA, ESTUDIS]), [x.key for x in rads if x.in_fixed and r.random() < .4],
                      [x.key for x in rads if x.in_extra and r.random() < .4], protocol=r.random() < .3, only_roster=r.random() < .2,
                      rotate_weeks=r.choice([0, 0, 1, 2])) for k in keys]
    rules = []
    for _ in range(r.randint(0, 4)):
        kind = r.choice(RULE_KINDS)
        x = Rule(kind=kind, centre=r.choice([''] + keys), mod=r.choice(['', 'TC', 'RM']), organ=r.choice(['', '', 'N', 'C']), rads=some(ks, 1, 3),
                 value=12 if kind == 'Compta' else 0, weekend=r.random() < .2)
        if kind == 'Exclusiu' and r.random() < .4:
            x.rads, x.names = [], ['Omega']
        rules.append(x)
    away = {k: {r.choice(WEEKS) + dt.timedelta(days=i): r.choice('VVBM') for i in range(r.randint(1, 9))} for k in ks if r.random() < .25}
    cfg = config(rads, centres, rules, away, margin=r.choice([0, .2, .5]), min_chunk=r.choice([1, 5, 8]), weight_high=r.choice([1, 1.5]),
                 weight_low=r.choice([1, .7]), outside_roster=r.random() < .7, fill_fixed=r.random() < .3)
    rows = []
    for i in range(r.randint(5, 40)):
        c, w = r.choice(centres), r.choice(WEEKS)
        d = None if c.unit == ESTUDIS else w + dt.timedelta(days=r.randint(0, 6))
        sp = r.sample(['N', 'B', 'SMS', 'C', 'MA'], 1 if r.random() < .75 else 2) if r.random() < .95 else []
        rows.append(CovRow(c.key, c.name, d, d, w, None, r.choice(['TC', 'RM', 'RM']), r.choice(['Matí', 'Tarda', 'Nit']), r.choice(['S1', 'S2']), sp,
                           '/'.join(sp), r.randint(1, 40), None, r.choice(['', 'Alta', 'Baixa', 'Normal']), '', '', r.choice(ks) if r.random() < .1 else None, f'fila {i}', 'x'))
    return cfg, Coverage(rows=rows), r


def reread(plan, cfg):
    buf = io.BytesIO()
    write_plan(plan, buf, check(plan))
    buf.seek(0)
    return read_proposal(buf, cfg, 'x.xlsx')


key = lambda p: sorted((a.block_id, a.rad, a.n, a.load, a.extra) for a in p.assignments)
broken = lambda p: [(w.message, w.source) for w in failures(check(p))]


@pytest.mark.parametrize('seed', [5, 12, 37, 191, 1078, 2022])
def test_cas_a_l_atzar(seed):
    cfg, cov, r = world(seed)
    plan = make_plan(cfg, WEEKS, weekly_blocks(cov, cfg, WEEKS))
    assert not broken(plan)
    again = reread(plan, cfg)
    assert key(again) == key(plan) and not broken(again)
    rows = proposal_rows(plan)
    for x in rows:                                          # decisions de Gestió TD a l'atzar
        q = r.random()
        if q < .15:
            x['Decisió'] = r.choice(['Rebutja', 'Rebutja', 'Treu'])
        elif q < .3:
            x['Radiòleg final'] = r.choice(list(cfg.radiologists.values())).name
        elif q < .35:
            x['Comparteix amb'], x["Estudis de l'altre"] = r.choice(list(cfg.radiologists.values())).name, r.choice([None, 1, 3])
    d = decide(plan, rows)
    assert not broken(d)
    assert sum(b.n for b in d.blocks if b.id not in d.removed) == sum(a.n for a in d.assignments) + sum(p.n for p in d.pendings)
    assert len(messages(d)) == len({a.rad for a in d.assignments})
    prev = reread(d, cfg)
    assert key(prev) == key(d)
    blocks, mem, _ = continue_from(prev, cfg, weekly_blocks(cov, cfg, WEEKS[2:]), WEEKS[2:])
    assert not broken(make_plan(cfg, WEEKS[2:], blocks, [], mem))
