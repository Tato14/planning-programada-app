"""Comprovació independent d'un pla: torna a mirar totes les regles sense fer servir el motor.

Sobre una proposta de l'eina, qualsevol incompliment és un error. Sobre un canvi fet per Gestió TD
és un avís: qui valida pot decidir saltar-se una regla, però ho ha de saber.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict

from .model import DataWarning, Plan, ERROR, AVIS, CANVIADA, INFO
from .normalize import SPEC_LABEL, iso_label

EPS = 0.6            # arrodoniments de càrrega


def check(plan: Plan) -> list:
    cfg, blocks, out = plan.config, plan.blocks_by_id(), []

    def agreed(b, k):
        """L'agenda és seva per pacte: escrita a la cobertura (o ja validada) o per una regla Fix."""
        if b.fixed:
            return k in b.fixed
        return any(r.kind == 'Fix' and k in r.rads and r.matches(b)
                   and (not r.organ or b.specs == [r.organ] or cfg.radiologists[k].covers(b.specs)) for r in cfg.rules)

    def add(level, msg, where):
        out.append(DataWarning(level, 'Comprovació', msg, where, 'Canvi de Gestió TD: revisa que sigui volgut.' if level == AVIS else ''))

    per_block, per_week, per_lot = defaultdict(list), defaultdict(list), defaultdict(int)
    for a in plan.assignments:
        b = blocks[a.block_id]
        per_block[b.id].append(a)
        per_week[a.rad, b.week].append((a, b))
        per_lot[b.id, a.rad] += a.n
        level, where = (AVIS if a.status == CANVIADA else ERROR), f"{b.label()} · {a.name}"
        rules = {kind: [r for r in cfg.rules if r.kind == kind and r.matches(b)] for kind in ('Exclusiu', 'Ordre', 'Fix')}
        parts = {r.organ for r in rules['Exclusiu'] if r.organ and len(b.specs) > 1}
        whole = [r for r in rules['Exclusiu'] if not (r.organ and len(b.specs) > 1)]
        for r in whole:
            if a.rad not in r.rads and a.name not in r.names:
                add(AVIS if a.rad in b.fixed else level, f"{a.name} no és qui diu la regla exclusiva ({', '.join(r.names)}).", where)
        rad = cfg.radiologists.get(a.rad)
        if rad is None:
            if not any(a.name in r.names for r in whole):
                add(level, f"{a.name} no és al quadre de radiòlegs.", where)
            continue
        by_name = agreed(b, a.rad) or any(a.rad in r.rads for r in rules['Ordre'])
        if rules['Ordre'] and not by_name:
            add(level, f"{a.name} no és a la llista de la regla d'ordre.", where)
        if cfg.absent_fraction(a.rad, b.week) >= 1:
            add(level, f"{a.name} no hi és en tota la setmana ({cfg.absence_text(a.rad, b.week)}).", where)
        if b.mod and b.mod not in rad.mods and not by_name:
            add(level, f"{a.name} no fa {b.mod}.", where)
        missing = [s for s in b.specs if s not in parts and not rad.covers([s])]
        if missing and not by_name:
            add(level, f"{a.name} no fa {'/'.join(SPEC_LABEL.get(s, s) for s in missing)}.", where)
        c = cfg.centres.get(b.centre)
        if c and c.only_roster and not by_name and a.rad not in c.roster and b.centre not in rad.fixed_centres + rad.extra_centres:
            add(level, f"{a.name} no té accés a {c.name}.", where)
        if not b.divisible and a.n != b.n and a.status != CANVIADA:
            add(level, "Agenda partida sense que ho hagi decidit Gestió TD.", where)

    pending = defaultdict(int)
    for p in plan.pendings:
        pending[p.block_id] += p.n
    for b in plan.blocks:
        got = sum(a.n for a in per_block[b.id]) + pending[b.id]
        if b.id not in plan.removed and got != b.n:
            add(ERROR, f"El bloc té {b.n} estudis i n'hi ha {got} entre assignats i pendents.", b.label())
        for (bid, k), n in per_lot.items():
            if bid == b.id and b.divisible and not agreed(b, k) and n < min(cfg.params.min_chunk, b.n) \
                    and not any(a.status == CANVIADA for a in per_block[b.id]):
                add(ERROR, f"Lot de {n} estudis, per sota del mínim ({cfg.params.min_chunk}).", b.label())

    margin = 1 + cfg.params.margin
    extra = {}
    for (k, w), items in per_week.items():
        rad = cfg.radiologists.get(k)
        if rad is None:
            continue
        level = AVIS if any(a.status == CANVIADA for a, _ in items) else ERROR
        present = 1 - cfg.absent_fraction(k, w)
        where = f"{rad.name} · setmana {iso_label(w)}"
        fixed = sum(a.load - a.extra for a, _ in items)
        extra[k, w] = e = sum(a.extra for a, _ in items)
        pact = sum(a.load for a, b in items if agreed(b, k))
        if fixed > rad.fixed_max * present * margin + EPS and fixed > pact + EPS:
            add(level, f"{fixed:g} estudis fixos per a un quadre de {rad.fixed_max * present:g}.", where)
        alone = len(items) == 1 and not items[0][1].divisible
        if rad.extra_max > 0 and e > rad.extra_max * present * margin + EPS and e > pact + EPS and not alone:
            add(level, f"{e:g} estudis d'extra per a un màxim de {rad.extra_max * present:g}.", where)
        for mod, top in (rad.mod_max.items() if rad.extra_max > 0 and not alone else ()):
            mine = [(a, b) for a, b in items if b.mod == mod and not agreed(b, k)]
            counts = lambda b: rad.in_fixed and (cfg.params.fill_fixed or b.centre in rad.fixed_centres
                                                 or (b.centre in cfg.centres and k in cfg.centres[b.centre].fixed_roster))
            out_of = sum(a.load for a, b in mine if not counts(b))
            if out_of > top * present * margin + EPS or sum(a.load for a, _ in mine) > (top * margin + rad.fixed_max) * present + EPS:
                add(level, f"{out_of:g} estudis d'extra de {mod} per a un màxim de {top * present:g}.", where)
    for (k, w), e in extra.items():
        rad, prev = cfg.radiologists[k], w - dt.timedelta(days=7)
        before = extra.get((k, prev))
        if before is None and plan.memory is not None:
            before = plan.memory.last_extra(k, w)
        if rad.extra_max <= 0 or before is None or e <= 0:
            continue
        top = rad.extra_max * (2 - cfg.absent_fraction(k, w) - cfg.absent_fraction(k, prev))
        items = per_week[k, w]
        if e + before > top + EPS and e > sum(a.load for a, b in items if agreed(b, k)) + EPS:
            manual = any(a.status == CANVIADA for a, _ in items + per_week.get((k, prev), []))
            add(AVIS if manual else ERROR, f"{e + before:g} estudis d'extra en dues setmanes, amb un màxim de {top:g}.",
                f"{rad.name} · setmanes {iso_label(prev)} i {iso_label(w)}")
    if not out:
        out.append(DataWarning(INFO, 'Comprovació', "Superada: cap regla incomplerta.", 'Totes les assignacions'))
    return out


def failures(checks: list) -> list:
    return [w for w in checks if w.level == ERROR]
