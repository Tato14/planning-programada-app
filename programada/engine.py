"""Motor d'assignació setmanal (OR-Tools CP-SAT).

Es calcula setmana a setmana, en ordre, i cada setmana recorda les anteriors (vegeu memory.py).

Condicions que sempre es compleixen
  - Especialitat i modalitat de l'agenda dins del perfil del radiòleg, tret que una regla o un
    pacte digui el seu nom.
  - Regles: 'Exclusiu' (només aquests), 'Ordre' (opció 1, 2, 3) i 'Fix' (sempre d'algú).
  - Centres amb accés restringit: només la seva roda.
  - Als centres de SAP, agendes senceres; a la plataforma, el RIS i RM3, exploracions en lots de
    mida mínima.
  - L'extra d'una setmana no passa del màxim més el marge. Només se'n pot passar una agenda sola
    (per no partir-la), i dues setmanes seguides mai no sumen més de dos màxims.

Prioritats, de més a menys pes
  1. Cobrir tota la demanda.
  2. L'activitat fixa de cadascú als seus centres. Si no n'hi ha prou, el dèficit es reparteix en
     proporció.
  3. L'opció 1 de les regles d'ordre abans que la 2 i la 3.
  4. Els radiòlegs amb la regla 'Primer', fins a la quantitat de la regla o la seva mitjana.
  5. Completar els estudis fixos que falten amb l'activitat d'altres centres on ja col·labora.
  6. L'extra, en proporció a la mitjana de cadascú i comptant les últimes quatre setmanes. Entre la
     mitjana i el màxim, només si cal.
  7. El centre prioritari de cada radiòleg, i agrupar-li l'activitat en pocs centres.
  8. Als centres amb rotació, no repetir la mateixa agenda més setmanes de les pactades.
  9. Desempat fix: les mateixes dades donen sempre el mateix pla.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import time
from collections import defaultdict
from dataclasses import dataclass, field

from ortools.sat.python import cp_model

from .memory import Memory, Past
from .model import (Assignment, Block, Config, DataWarning, Pending, Plan, INFO, PROPOSTA, CANVIADA)
from .normalize import SPEC_LABEL, fold, iso_label

# Tots els costos són per estudi; el model treballa en centèsimes d'estudi (UNIT), pels pesos de complexitat.
UNIT = 100
UNCOVERED = 3000
FIXED = (500, 400)                 # estudis fixos: del primer tram a l'últim
FIXED_TOP = 60                     # entre el mínim i el màxim dels fixos ('30-50')
FIXED_OVER = 230                   # fixos per sobre del pactat, si no té extra (per no partir una agenda)
PACT_OVER = 250                    # un pacte es respecta encara que la setmana estigui plena
ORDER_STEP = 450
FIRST = 300                        # regla 'Primer'
TIERS = tuple((i / 10, 9 * i) for i in range(1, 11))        # cada 10% de la mitjana acumulada costa una mica més
TOP = (140, 170, 200)              # de la mitjana al màxim setmanal
OVER = 220                         # del màxim al màxim més el marge
SINGLE = 480                       # més enllà del marge: una agenda sola
RANK = {1: 0, 2: 15, 3: 30, 4: 45, 5: 60, 6: 75}           # centre prioritari per a l'extra
RANK_FIXED = {1: 0, 2: 60, 3: 100, 4: 140}                 # i per a la fixa, que ha de ser estable
ROSTER, ROSTER_FIXED = 35, 160     # de la roda del centre, sense prioritat declarada
AWAY = 300                         # completar els fixos fora dels seus centres: després de les regles, abans que l'extra
OUTSIDE = 380                      # de fora de la roda
REPEAT = 220                       # repetir agenda més enllà de la rotació
# Costos per unitat, no per estudi
CENTRE_FIXED, CENTRE_EXTRA = 600, 200    # cada centre de més a la setmana d'un radiòleg
LOT = 100                          # cada lot en què es parteix un volum

RANK_ROSTER, RANK_OUTSIDE = 7, 9
GAP = 0.001                        # el càlcul s'atura quan la millora possible és de menys de l'1 per mil
ENOUGH = 4                         # amb aquests candidats de la roda, no se'n busquen de fora


@dataclass
class Cand:
    rank: int                      # 1..6 prioritat del centre, 7 roda, 9 de fora
    cost: int
    reason: str
    own: bool = False              # és un dels seus centres de fixa
    fixed_ok: bool = False         # compta per als seus estudis fixos
    pact: bool = False             # l'agenda és seva per pacte


@dataclass
class Options:
    cands: dict = field(default_factory=dict)      # radiòleg -> Cand
    why: dict = field(default_factory=dict)        # radiòleg -> per què no
    notes: list = field(default_factory=list)
    outsiders: list = field(default_factory=list)  # noms amb exclusivitat i sense perfil
    need: list = field(default_factory=list)       # òrgans per cobrir, sense la part exclusiva d'algú


def _noise(*parts) -> int:
    return hashlib.sha1('|'.join(map(str, parts)).encode()).digest()[0] % 6


def _de(name: str) -> str:
    return f"d'{name}" if fold(name)[:1] in tuple('aeiouh') else f"de {name}"


def spec_text(specs) -> str:
    return '/'.join(SPEC_LABEL.get(s, s) for s in specs)


def fix_applies(cfg: Config, rule, b: Block, k: str) -> bool:
    """Un 'Fix' per òrgan ('les de neuro, sempre X') no s'emporta les agendes mixtes que X no pot fer senceres."""
    return not rule.organ or b.specs == [rule.organ] or cfg.radiologists[k].covers(b.specs)


def counts_as_fixed(cfg: Config, r, centre: str) -> tuple:
    """(és un dels seus centres de fixa?, l'activitat d'aquest centre compta per als seus estudis fixos?)."""
    c = cfg.centres.get(centre)
    own = r.in_fixed and (centre in r.fixed_centres or (c is not None and r.key in c.fixed_roster))
    return own, own or (cfg.params.fill_fixed and r.in_fixed)


def options(cfg: Config, b: Block) -> Options:
    """Qui pot fer un bloc, amb quina prioritat, i per què no els altres."""
    o = Options()
    centre = cfg.centres.get(b.centre)

    def rules(kind):
        return [r for r in cfg.rules if r.kind == kind and r.matches(b)]

    need, only, allowed, clash = list(b.specs), None, None, False
    for r in rules('Exclusiu'):
        if r.organ and len(b.specs) > 1:
            # Agenda mixta ('Body/Cardio'): la part exclusiva és de qui toca i la resta es reparteix
            need = [s for s in need if s != r.organ]
            o.notes.append(f"la part de {SPEC_LABEL.get(r.organ, r.organ).lower()} és {_de(' o '.join(r.names))}")
        else:
            allowed = [n for n in r.names if allowed is None or n in allowed]
    if allowed is not None:
        known = {r.name: k for k, r in cfg.radiologists.items()}
        only, clash = {known[n] for n in allowed if n in known}, not allowed
    o.need = need
    position = {}
    for r in rules('Ordre'):
        for i, k in enumerate(r.rads, start=1):
            position[k] = min(position.get(k, i), i)
    by_rule = [k for r in rules('Fix') for k in r.rads if fix_applies(cfg, r, b, k) and (only is None or k in only)]
    named = [k for k in dict.fromkeys(list(b.fixed) or by_rule) if k in cfg.radiologists]     # la cobertura mana

    def away(k):
        return cfg.absent_fraction(k, b.week) >= 1

    def has_capacity(r):
        return (r.in_fixed and r.fixed_max > 0) or r.extra_max > 0

    pact = [k for k in named if not away(k) and k not in b.avoid]
    if only is not None and any(k not in only for k in pact):
        o.notes.append('la cobertura ja porta radiòleg, però una regla exclusiva en diu un altre')
    for k, r in cfg.radiologists.items():
        own, fixed_ok = counts_as_fixed(cfg, r, b.centre)
        if pact:
            if k in pact and b.locked:
                o.cands[k] = Cand(1, 0, 'ja validada', own, fixed_ok, True)
            elif k in pact:
                o.cands[k] = Cand(1, 0, 'agenda fixa pactada', r.in_fixed, r.in_fixed, True)
            else:
                o.why[k] = f"és activitat fixa {_de(', '.join(cfg.radiologists[x].name for x in pact))}"
            continue
        if k in b.avoid:
            o.why[k] = 'ja rebutjada per Gestió TD'
        elif only is not None and k not in only:
            o.why[k] = 'regla exclusiva' if not clash else 'hi ha regles exclusives que es contradiuen'
        elif position and k not in position:
            o.why[k] = "no és a la llista d'opcions de la regla"
        elif away(k):
            o.why[k] = cfg.absence_text(k, b.week) or 'absent'
        elif not has_capacity(r):
            o.why[k] = 'inactiu o sense capacitat al quadre'
        elif not r.does(b.mod):
            o.why[k] = f"no fa {b.mod}"
        elif not r.covers(need) and k not in position:      # una regla amb nom passa per davant del perfil
            o.why[k] = f"no fa {spec_text(s for s in need if not r.covers([s]))}"
        else:
            in_extra = r.extra_max > 0 and b.centre in r.extra_centres
            on_extra = r.extra_max > 0 and centre is not None and k in centre.extra_roster
            ways = []                                       # (cost, prioritat)
            if own and b.centre in r.fixed_centres:
                rank = r.fixed_centres.index(b.centre) + 1
                ways.append((RANK_FIXED.get(rank, ROSTER_FIXED), rank))
            if in_extra:
                rank = r.extra_centres.index(b.centre) + 1
                ways.append((RANK.get(rank, 90), rank))
            if ways:
                price, rank = min(ways)
                c = Cand(rank, price, f"centre de prioritat {rank}")
            elif own or on_extra:
                c = Cand(RANK_ROSTER, ROSTER if on_extra else ROSTER_FIXED, 'de la roda del centre')
            elif k in position:
                c = Cand(RANK_ROSTER, ROSTER, 'de la llista de la regla')
            elif centre is not None and centre.only_roster:
                o.why[k] = 'el centre només admet la seva roda'
                continue
            elif not cfg.params.outside_roster:
                o.why[k] = 'fora de la roda del centre'
                continue
            elif r.extra_max <= 0:
                o.why[k] = 'només fa activitat fixa als seus centres'
                continue
            else:
                c = Cand(RANK_OUTSIDE, OUTSIDE, 'fora de la roda habitual')
            c.own, c.fixed_ok = own, fixed_ok
            if k in position:
                c.cost += ORDER_STEP * (position[k] - 1)
                c.reason = f"opció {position[k]} de la regla"
            o.cands[k] = c
    if sum(1 for c in o.cands.values() if c.rank != RANK_OUTSIDE) >= ENOUGH:
        for k in [k for k, c in o.cands.items() if c.rank == RANK_OUTSIDE]:
            del o.cands[k]
            o.why[k] = 'hi ha prou radiòlegs a la roda del centre'
    if [k for k in named if away(k)] and not pact:
        o.notes.append(f"{', '.join(cfg.radiologists[k].name for k in named)} no hi és "
                       f"({', '.join(filter(None, (cfg.absence_text(k, b.week) for k in named))) or 'absent'}): substitució")
    if only is not None and not only:
        o.outsiders = list(allowed)
    return o


def block_load(cfg: Config, b: Block, k: str) -> float:
    """Càrrega de l'agenda sencera per a un radiòleg (la regla 'Compta' en pot fixar el valor)."""
    for r in cfg.rules:
        if r.kind == 'Compta' and r.value > 0 and (not r.rads or k in r.rads) and r.matches(b):
            return r.value
    return b.load


@dataclass
class Capacity:
    """Capacitat d'un radiòleg en una setmana, en estudis i amb les absències descomptades."""
    fixed_min: float
    fixed_max: float
    mean: float
    max: float
    ceiling: float                 # sostre absolut de l'extra (una agenda sola)
    offered: float                 # mitjana acumulada, amb aquesta setmana
    done: float                    # extra que ja porta
    mod_max: dict


def capacity(cfg: Config, r, week: dt.date, mem: Memory) -> Capacity:
    f = 1 - cfg.absent_fraction(r.key, week)
    before = 1 - cfg.absent_fraction(r.key, week - dt.timedelta(days=7))
    last = mem.last_extra(r.key, week)
    if last is None:
        last = r.extra_mean * before           # sense historial: com si hagués fet la seva mitjana
    offered, done = mem.position(r, week)
    return Capacity(r.fixed_min * f, r.fixed_max * f, r.extra_mean * f, r.extra_max * f,
                    max(0.0, r.extra_max * f + r.extra_max * before - last) if f > 0 else 0.0,
                    offered + r.extra_mean * f, done, {m: v * f for m, v in r.mod_max.items()})


def _steps(cuts, top: int) -> list:
    """[(límit, cost)] -> [(amplada, cost)], sense passar de top."""
    out, prev = [], 0
    for limit, cost in cuts:
        limit = min(int(limit), top)
        if limit > prev:
            out.append((limit - prev, cost))
            prev = limit
    return out


def plan_week(cfg: Config, week: dt.date, blocks: list, mem: Memory) -> tuple:
    """Retorna (assignacions, pendents, estat del càlcul, segons). Afegeix la setmana a la memòria."""
    t0 = time.time()
    p = cfg.params
    M = cp_model.CpModel()
    cost = []
    opts = {b.id: options(cfg, b) for b in blocks}
    take, amount, left = {}, {}, {}           # (bloc, radiòleg) -> sí/no · quantitat · sense cobrir
    for b in blocks:
        size = b.n if b.divisible else 1
        left[b.id] = M.NewIntVar(0, size, f"left_{b.id}")
        cost.append(UNCOVERED * UNIT * (1 if b.divisible else b.n) * left[b.id])
        parts = []
        for k, c in opts[b.id].cands.items():
            yes = M.NewBoolVar(f"take_{b.id}_{k}")
            take[b.id, k] = yes
            per_study = c.cost + _noise(b.slot(), k, week)          # els empats no van sempre al mateix
            if b.divisible:
                x = M.NewIntVar(0, b.n, f"x_{b.id}_{k}")
                M.Add(x <= b.n * yes)
                M.Add(x >= min(p.min_chunk, b.n) * yes)
                amount[b.id, k] = (x, round(b.load / b.n * UNIT))
                cost.append(per_study * UNIT * x)
                cost.append(LOT * UNIT * yes)
                parts.append(x)
            else:
                amount[b.id, k] = (yes, round(block_load(cfg, b, k) * UNIT))
                cost.append(per_study * UNIT * b.n * yes)
                parts.append(yes)
        M.Add(sum(parts) + left[b.id] == size)

    by_id = {b.id: b for b in blocks}
    mine = defaultdict(list)
    for bid, k in take:
        mine[k].append(by_id[bid])
    split = {}                                # radiòleg -> (càrrega fixa, càrrega extra, capacitat)
    for k in sorted(mine):
        r, bs = cfg.radiologists[k], mine[k]
        cap = capacity(cfg, r, week, mem)
        load = {b.id: amount[b.id, k][0] * amount[b.id, k][1] for b in bs}
        total = lambda sel: sum((load[b.id] for b in sel), 0)
        fmin, fmax = int(cap.fixed_min * UNIT), int(cap.fixed_max * UNIT)
        # Un pacte es respecta encara que passi del quadre; però llavors, aquella setmana, res més que pactes
        pacts = [b for b in bs if opts[b.id].cands[k].pact]
        free = [b for b in bs if not opts[b.id].cands[k].pact]
        agreed = sum(amount[b.id, k][1] * (b.n if b.divisible else 1) for b in pacts)
        only_pacts = M.NewBoolVar(f"pacts_{k}") if pacts else 0
        if pacts and free:
            M.Add(sum(take[b.id, k] for b in free) <= len(free) * (1 - only_pacts))
        # Fixos: recompensa per trams, com menys en porta més compta
        room = fmax + (int(cap.fixed_max * p.margin * UNIT) if r.extra_max <= 0 else 0)
        top_f = max(room, agreed) if r.extra_max <= 0 else room
        n_steps = 5
        cuts = [(fmin * (i + 1) / n_steps, -(FIXED[0] - (FIXED[0] - FIXED[1]) * i // (n_steps - 1))) for i in range(n_steps)]
        F = M.NewIntVar(0, top_f, f"F_{k}")
        _piecewise(M, cost, F, _steps(cuts + [(fmax, -FIXED_TOP), (room, FIXED_OVER), (top_f, PACT_OVER)], top_f), f"F_{k}")
        M.Add(F <= room + (top_f - room) * only_pacts)
        M.Add(F <= total([b for b in bs if opts[b.id].cands[k].fixed_ok or r.extra_max <= 0]))
        if fmax > 0 and not all(opts[b.id].cands[k].own for b in bs):
            away = M.NewIntVar(0, top_f, f"away_{k}")         # fixos que omple fora dels seus centres
            M.Add(away >= F - total([b for b in bs if opts[b.id].cands[k].own]))
            cost.append(AWAY * away)
        # Extra: qui va més enrere respecte de la seva mitjana, primer
        mx = int(cap.max * UNIT)
        ceiling = int(cap.ceiling * UNIT) if r.extra_max > 0 else 0
        lim = min(int(cap.max * (1 + p.margin) * UNIT), ceiling)
        top_e = max(ceiling, agreed) if r.extra_max > 0 else 0
        E = M.NewIntVar(0, top_e, f"E_{k}")
        cuts = [((cap.offered * f - cap.done) * UNIT, c) for f, c in TIERS]
        base = max(0.0, cuts[-1][0])
        cuts += [(base + (mx - base) * (i + 1) / len(TOP), c) for i, c in enumerate(TOP)] if mx > base else []
        cuts = [(min(x, mx, lim), c) for x, c in cuts] + [(min(mx, lim), TOP[-1]), (lim, OVER), (top_e, SINGLE)]
        _piecewise(M, cost, E, _steps(cuts, top_e), f"E_{k}")
        M.Add(total(bs) == F + E)
        alone = M.NewBoolVar(f"alone_{k}")                  # més enllà del marge, una agenda i prou
        M.Add(sum((2 if b.divisible else 1) * take[b.id, k] for b in bs) <= 1 + 2 * len(bs) * (1 - alone))
        M.Add(E <= lim + (ceiling - lim) * alone + (top_e - lim) * only_pacts)
        for mod, v in cap.mod_max.items():                  # màxim d'extra per modalitat ('TC 40; RM 10')
            sel, top_m = [b for b in free if b.mod == mod], int(v * (1 + p.margin) * UNIT)
            if sel:
                M.Add(total(sel) <= top_m + fmax + ceiling * alone)
                M.Add(total([b for b in sel if not opts[b.id].cands[k].fixed_ok]) <= top_m + ceiling * alone)
        # 'Primer': l'extra que rep cada setmana abans que els altres (la quantitat de la regla o la seva mitjana)
        for i, rule in enumerate(cfg.rules):
            sel = [b for b in bs if rule.matches(b)] if rule.kind == 'Primer' and k in rule.rads else []
            top_q = int((rule.value * (1 - cfg.absent_fraction(k, week)) or cap.mean) * UNIT) if sel else 0
            if top_q > 0:
                q = M.NewIntVar(0, top_q, f"first_{k}_{i}")
                M.Add(q <= total(sel))
                cost.append(-FIRST * q)
        split[k] = (F, E, cap)
        # Pocs centres per radiòleg
        centres = sorted({b.centre for b in bs})
        if len(centres) > 1:
            at = []
            for c in centres:
                z = M.NewBoolVar(f"at_{k}_{c}")
                for b in bs:
                    if b.centre == c:
                        M.AddImplication(take[b.id, k], z)
                at.append(z)
            extra_c = M.NewIntVar(0, len(at), f"more_{k}")
            M.Add(extra_c >= sum(at) - 1)
            cost.append((CENTRE_FIXED if r.in_fixed else CENTRE_EXTRA) * UNIT * extra_c)
        # Rotació de les agendes
        for b in bs:
            ce = cfg.centres.get(b.centre)
            if ce and ce.rotate_weeks and not b.divisible and not opts[b.id].cands[k].pact \
                    and mem.streak(k, b.slot(), week) >= ce.rotate_weeks:
                cost.append(REPEAT * UNIT * b.n * take[b.id, k])
    M.Minimize(sum(cost) if cost else 0)
    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 8
    solver.parameters.interleave_search = True              # mateix resultat a qualsevol ordinador
    solver.parameters.max_deterministic_time = float(p.time_limit_s)
    solver.parameters.max_time_in_seconds = max(60.0, 10 * float(p.time_limit_s))
    solver.parameters.relative_gap_limit = GAP
    solver.parameters.random_seed = 7
    status = solver.StatusName(solver.Solve(M))
    if status not in ('OPTIMAL', 'FEASIBLE'):
        mem.close(week)
        return [], [Pending(b.id, b.n, [f"el càlcul no ha trobat solució ({status})"]) for b in blocks], status, time.time() - t0

    picks = []
    for (bid, k), (var, unit) in amount.items():
        v = solver.Value(var)
        if v:
            picks.append(Pick(by_id[bid], k, v if by_id[bid].divisible else by_id[bid].n))
    out = settle(cfg, week, picks, opts)
    covered = defaultdict(int)
    for a in out:
        covered[a.block_id] += a.n
    pendings = []
    for b in blocks:
        miss = b.n - covered[b.id]
        if miss <= 0:
            continue
        o = opts[b.id]
        if o.outsiders:
            name = o.outsiders[0]
            out += settle(cfg, week, [Pick(b, name, miss)], opts)
            continue
        free = {k: (max(0.0, c.max - solver.Value(E) / UNIT) if c.max else max(0.0, c.fixed_max - solver.Value(F) / UNIT))
                for k, (F, E, c) in split.items()}
        pendings.append(_why_pending(cfg, b, miss, o, free))
    for a in out:
        b = by_id[a.block_id]
        mem.add(Past(week, a.rad, a.load, a.extra, None if b.divisible else b.slot()))
    mem.close(week)
    order = {b.id: i for i, b in enumerate(blocks)}
    out.sort(key=lambda a: (order[a.block_id], a.name))
    return out, pendings, status, time.time() - t0


def _piecewise(M, cost, var, segs, name):
    vs = []
    for i, (width, c) in enumerate(segs):
        v = M.NewIntVar(0, width, f"{name}_{i}")
        vs.append(v)
        cost.append(c * v)
    M.Add(sum(vs) == var)


@dataclass
class Pick:
    """Un bloc (o una part) per a un radiòleg: del càlcul o decidit per Gestió TD."""
    block: Block
    rad: str                       # clau del radiòleg, o el nom si no és al quadre
    n: int
    status: str = PROPOSTA
    comment: str = ''
    was: str = ''


def settle(cfg: Config, week: dt.date, picks: list, opts: dict = None) -> list:
    """Passa les tries d'una setmana a assignacions: què és fix i què extra, per què, i els avisos.

    Els estudis fixos s'omplen primer (els pactes i els centres fixos de cadascú) i el que en passa
    és extra; una agenda pot ser part i part."""
    opts = opts or {}
    merged = {}
    for t in picks:
        same = merged.get((t.block.id, t.rad))
        if same:
            same.n += t.n
            same.status = CANVIADA if CANVIADA in (same.status, t.status) else same.status
            same.comment = '; '.join(dict.fromkeys(x for x in (same.comment, t.comment) if x))
            same.was = same.was or t.was
        else:
            merged[t.block.id, t.rad] = Pick(t.block, t.rad, t.n, t.status, t.comment, t.was)
    by_rad = defaultdict(list)
    for t in merged.values():
        by_rad[t.rad].append(t)
    out = []
    for k in sorted(by_rad):
        r = cfg.radiologists.get(k)
        items = []
        for t in by_rad[k]:
            o = opts.get(t.block.id) or options(cfg, t.block)
            c, flags = o.cands.get(k), list(o.notes)
            if c is None and r is not None:
                flags.append(f"canvi de Gestió TD: {o.why.get(k, 'fora de les opcions')}")
                c = Cand(RANK_ROSTER, 0, 'decisió de Gestió TD', *counts_as_fixed(cfg, r, t.block.centre))
            items.append((t, c, flags + _flags(cfg, r, t.block, c)))
        if r is None:                                       # fora del quadre (p. ex. regla exclusiva): sense fixos, tot és extra
            for t, _, flags in items:
                reason, load = 'decisió de Gestió TD' if t.status != PROPOSTA else 'regla exclusiva', round(t.block.load * t.n / t.block.n, 2)
                out.append(Assignment(t.block.id, k, k, t.n, load, load, reason, 0,
                                      flags + ['no és al quadre: no es compta la seva capacitat'], t.status, t.comment, t.was))
            continue
        items.sort(key=lambda i: (not i[1].own, not i[1].fixed_ok, not i[1].pact, i[1].rank, i[0].block.date or dt.date.max, i[0].block.id))
        present = 1 - cfg.absent_fraction(k, week)
        fixed, mine = r.fixed_max * present, []
        for t, c, flags in items:
            whole = t.block.load if t.block.divisible else block_load(cfg, t.block, k)
            load = round(whole * t.n / t.block.n, 2)
            of_fixed = load if r.extra_max <= 0 else min(load, fixed) if c.fixed_ok else 0.0
            fixed -= of_fixed
            mine.append(Assignment(t.block.id, k, r.name, t.n, load, round(max(0.0, load - of_fixed), 2), c.reason, c.rank,
                                   flags, t.status, t.comment, t.was))
        extra = sum(a.extra for a in mine)
        if r.extra_max > 0 and extra > r.extra_max * present + 0.5:
            big = max(mine, key=lambda a: a.extra)
            big.flags.append(f"passa del màxim setmanal d'extra ({extra:g} de {r.extra_max * present:g})")
        total = sum(a.load for a in mine)
        if r.extra_max <= 0 and total > r.fixed_max * present * (1 + cfg.params.margin) + 0.5:
            big = max(mine, key=lambda a: a.load)
            big.flags.append(f"passa dels estudis fixos de la setmana ({total:g} de {r.fixed_max * present:g})")
        out += mine
    return out


def _flags(cfg: Config, r, b: Block, c) -> list:
    out = []
    if r is not None and c is not None and (c.pact or c.reason.startswith('opció')):
        falta = [s for s in b.specs if not r.covers([s])]
        if falta:
            out.append(f"per pacte o regla, encara que el quadre no diu que faci {spec_text(falta)}")
        if not r.does(b.mod):
            out.append(f"per pacte o regla, encara que el quadre no diu que faci {b.mod}")
    if b.protocol:
        days = cfg.centres[b.centre].notice_days if b.centre in cfg.centres else 0
        out.append(f"cal protocol·litzar: avisar {days} dies abans" if days else 'cal protocol·litzar abans')
    if c is not None and c.rank == RANK_OUTSIDE:
        out.append('fora de la roda habitual del centre')
    if b.carried_from:
        out.append(f"pendent de la setmana {iso_label(b.carried_from)}")
    return out


def _why_pending(cfg: Config, b: Block, miss: int, o: Options, free: dict) -> Pending:
    can = {k: r for k, r in cfg.radiologists.items() if r.does(b.mod) and r.covers(o.need)}
    if o.cands:
        rows = sorted(((free.get(k, 0.0), cfg.radiologists[k].name) for k in o.cands), reverse=True)
        size = 'cap' if b.divisible else f"cap agenda de {b.n}"
        return Pending(b.id, miss, [f"els que la poden fer no tenen lloc per a {size} més: "
                                    + ', '.join(f"{n} ({f:g} lliures)" for f, n in rows[:4])], [n for _, n in rows[:3]])
    if can:
        why = defaultdict(int)
        for k in can:
            why[o.why.get(k, 'no disponible')] += 1
        return Pending(b.id, miss, [f"{w} ({n})" for w, n in sorted(why.items(), key=lambda t: -t[1])[:3]],
                       [r.name for k, r in can.items() if o.why.get(k) in ('fora de la roda del centre', 'el centre només admet la seva roda')][:3])
    reasons = [f"cap radiòleg del quadre fa {spec_text(o.need) or 'aquest òrgan'} de {b.mod or 'aquesta modalitat'}"]
    suggest = []
    if len(o.need) > 1:
        reasons.append("cal compartir l'agenda per òrgans")
        centre = cfg.centres.get(b.centre)
        for s in o.need:
            who = [r for r in cfg.radiologists.values() if r.does(b.mod) and r.covers([s]) and (r.in_fixed or r.extra_max > 0)]
            who.sort(key=lambda r: (not (centre and r.key in centre.roster), r.name))
            suggest.append(f"{spec_text([s])}: {', '.join(r.name for r in who[:3]) or 'ningú'}")
    return Pending(b.id, miss, reasons, suggest)


def _idle(cfg: Config, blocks: list, assigns: list) -> list:
    """Qui té capacitat declarada i no rep res perquè no pot, no perquè d'altres vagin primer."""
    busy, sizes, out = {a.rad for a in assigns}, defaultdict(list), []
    for b in blocks:
        for k, c in options(cfg, b).cands.items():
            if c.rank != RANK_OUTSIDE:
                sizes[k].append(cfg.params.min_chunk if b.divisible else b.load)
    for k, r in cfg.radiologists.items():
        if k in busy or r.extra_max <= 0 or not r.specs or not r.mods:
            continue
        if not sizes[k]:
            out.append(f"{r.name}: cap activitat d'aquestes setmanes encaixa amb el seu perfil i els seus centres.")
        elif min(sizes[k]) > r.extra_max * (1 + cfg.params.margin):
            out.append(f"{r.name}: el seu màxim ({r.extra_max:g}) és més petit que l'agenda més petita que podria fer ({min(sizes[k]):g} estudis).")
    return [DataWarning(INFO, 'Sense activitat', m, suggestion='Revisa-ho si esperaves proposar-li activitat.') for m in out]


def make_plan(cfg: Config, weeks: list, blocks: list, warnings: list = (), memory: Memory = None, now=None,
              progress=None) -> Plan:
    """Planifica les setmanes demanades, en ordre. progress(i, n) avisa quan acaba cada setmana."""
    past = memory or Memory(cfg)
    mem = past.copy()
    by_week = defaultdict(list)
    for b in blocks:
        by_week[b.week].append(b)
    assigns, pendings, stats = [], [], []
    weeks = sorted(weeks)
    for i, w in enumerate(weeks, start=1):
        a, pe, status, secs = plan_week(cfg, w, by_week.get(w, []), mem)
        assigns += a
        pendings += pe
        stats.append((w, status, secs))
        if progress:
            progress(i, len(weeks))
    warns = list(cfg.warnings) + list(warnings) + _idle(cfg, blocks, assigns)
    if any(s != 'OPTIMAL' for _, s, _ in stats):
        warns.append(DataWarning(INFO, 'Càlcul', "En alguna setmana el càlcul ha acabat pel temps: el pla compleix totes les regles, però pot no ser el millor possible.",
                                 suggestion='Si cal, augmenta el temps màxim de càlcul als paràmetres.'))
    return Plan(config=cfg, weeks=weeks, blocks=list(blocks), assignments=assigns, pendings=pendings, warnings=warns,
                stats=stats, generated_at=now or dt.datetime.now().replace(microsecond=0, second=0), memory=past)
