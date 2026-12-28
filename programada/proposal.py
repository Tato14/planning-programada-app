"""La proposta que revisa Gestió TD: una fila per agenda (o part) i radiòleg.

La mateixa taula surt a l'Excel i a la pantalla de l'app, i les decisions s'apliquen igual vinguin
d'on vinguin:
  Decisió           buit = conforme · Rebutja = queda pendent i passa a la setmana següent ·
                    Treu = no la fa TD (no s'arrossega)
  Radiòleg final    només si es canvia el proposat, o per donar una pendent a algú
  Comparteix amb    un segon radiòleg, amb els seus estudis (buit = la meitat)

La proposta validada es torna a carregar la setmana següent i dona la memòria (memory.py), les
pendents que s'arrosseguen i, si es recalcula la mateixa setmana, el que ja està validat.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import replace
from typing import Optional

from .engine import Pick, settle
from .memory import Memory, Past
from .model import (Block, Config, DataWarning, Pending, Plan, AGENDA, ESTUDIS, AVIS, ERROR, INFO, VALIDADA,
                    CANVIADA)
from .normalize import clean, fold, iso_label, norm_key, parse_date, parse_number, parse_bool, monday_of
from .xlsx_tables import Book, read_table

PENDENT, TRETA = 'Pendent', 'Treta'
DECISIONS = ('Conforme', 'Rebutja', 'Treu')
HINT, WAS = ' Candidats: ', "L'eina proposava"
VISIBLE = ['Ref', 'Setmana', 'Centre', 'Dia', 'Franja', 'Sala', 'Modalitat', 'Òrgan o sistema', 'Estudis', 'Radiòleg proposat',
           'Tipus', 'Estat', "L'eina proposava"]
EDITABLE = ['Decisió', 'Radiòleg final', 'Comparteix amb', "Estudis de l'altre", 'Comentari']
EXPLAIN = ['Motiu', 'Avisos']
TECHNICAL = ['Dilluns', 'Data', 'Data final', 'Clau centre', 'Codis òrgan', 'Unitat', 'Estudis del bloc', 'Càrrega del bloc',
             'Complexitat', 'Observacions', 'Origen', 'Estimada', 'Arrossegada de', 'Pacte',
             'Rebutjada a']
HEADERS = VISIBLE + EDITABLE + EXPLAIN + TECHNICAL


# --------------------------------------------------------------------------- Pla -> files

def proposal_rows(plan: Plan) -> list:
    """Files de la proposta, en ordre de setmana, centre i data. Les pendents hi són, sense radiòleg."""
    by_block, rads = plan.of_block(), plan.config.radiologists
    names = lambda keys: '; '.join(rads[k].name for k in keys if k in rads)
    pend = defaultdict(list)
    for p in plan.pendings:
        pend[p.block_id].append(p)
    out = []
    for b in plan.blocks:
        base = {'Ref': b.id, 'Setmana': iso_label(b.week), 'Centre': b.centre_name, 'Dia': b.when() if b.date else 'Setmana',
                'Franja': b.franja, 'Sala': b.room, 'Modalitat': b.mod, 'Òrgan o sistema': b.organ_label(),
                'Dilluns': b.week, 'Data': b.date, 'Data final': b.date_end, 'Clau centre': b.centre, 'Codis òrgan': '/'.join(b.specs),
                'Unitat': b.unit, 'Estudis del bloc': b.n, 'Càrrega del bloc': b.load, 'Complexitat': b.complexity,
                'Observacions': b.notes, 'Origen': b.source, 'Estimada': 'Sí' if b.estimated_week else '',
                'Arrossegada de': b.carried_from,
                'Pacte': '' if b.locked else names(b.fixed), 'Rebutjada a': names(b.avoid)}
        base.update({h: None for h in EDITABLE + [WAS]})
        for a in by_block.get(b.id, []):
            out.append({**base, 'Estudis': a.n, 'Radiòleg proposat': a.name, 'Tipus': a.kind_text, 'Estat': a.status, WAS: a.was,
                        'Comentari': a.comment or None, 'Motiu': a.reason[:1].upper() + a.reason[1:], 'Avisos': ' · '.join(a.flags)})
        for p in pend.get(b.id, []):
            text = '; '.join(p.reasons) or 'sense radiòleg'
            out.append({**base, 'Estudis': p.n, 'Radiòleg proposat': '', 'Tipus': '', 'Estat': PENDENT, 'Comentari': p.comment or None,
                        'Motiu': text[:1].upper() + text[1:] + '.' + (f"{HINT}{'; '.join(p.candidates)}." if p.candidates else ''),
                        'Avisos': '', 'Rebutjada a': names(b.avoid + p.avoid)})
        if b.id in plan.removed:
            out.append({**base, 'Estudis': b.n, 'Radiòleg proposat': '', 'Tipus': '', 'Estat': TRETA, 'Motiu': 'Treta per Gestió TD', 'Avisos': ''})
    return out


# --------------------------------------------------------------------------- Decisions -> pla

def decide(plan: Plan, rows: list) -> Plan:
    """Aplica les decisions de Gestió TD i torna a comptar què és fix i què és extra."""
    cfg, blocks = plan.config, plan.blocks_by_id()
    warnings = list(plan.warnings)
    picks, pendings, removed = defaultdict(list), [], []
    old = {p.block_id: p for p in plan.pendings}

    def who(text, b, row):
        rd, note = cfg.names.find(text, prefer=lambda r: r.covers(b.specs) and r.does(b.mod))
        if rd is None:
            level = AVIS if 'no és al quadre' in note else ERROR
            warnings.append(DataWarning(level, 'Decisions', f"{note}." + (' Es deixa el nom tal com està escrit.' if level == AVIS else ''),
                                        f"Ref {b.id}", 'Tria el nom del desplegable.'))
        return rd.key if rd else clean(text)

    for row in rows:
        b = blocks.get(clean(row.get('Ref')))
        if b is None:
            continue
        n = int(parse_number(row.get('Estudis'), 0) or 0)
        proposed, final = clean(row.get('Radiòleg proposat')), clean(row.get('Radiòleg final'))
        decision, comment = fold(row.get('Decisió')), clean(row.get('Comentari'))
        shared, shared_n = clean(row.get('Comparteix amb')), parse_number(row.get("Estudis de l'altre"))
        state, was = clean(row.get('Estat')), clean(row.get(WAS))
        if decision.startswith('treu') or (state == TRETA and not final):
            removed.append(b.id)
            continue
        if final:
            rad = who(final, b, row)
            status = VALIDADA if proposed and rad == who(proposed, b, row) else CANVIADA
            was = was or (proposed or PENDENT if status == CANVIADA else '')
            if was not in ('', PENDENT) and rad == who(was, b, row):
                status, was = VALIDADA, ''                  # s'ha desfet el canvi
        elif proposed and not decision.startswith('rebutj'):
            rad, status = who(proposed, b, row), CANVIADA if state == CANVIADA else VALIDADA
        elif proposed:
            pendings.append(Pending(b.id, n, [f"rebutjada per Gestió TD ({proposed})"], [], comment, [who(proposed, b, row)]))
            continue
        else:
            text, _, hint = clean(row.get('Motiu')).partition(HINT.strip())
            before = old.get(b.id) or Pending(b.id, n, [text.strip().rstrip('.') or 'sense radiòleg'],
                                              [x.strip().rstrip('.') for x in hint.split(';') if x.strip()])
            pendings.append(replace(before, n=n, comment=comment))
            continue
        if shared:
            m = int(shared_n) if shared_n else n // 2
            m = max(0, min(n, m))
            if m:
                was = was or proposed or PENDENT
                picks[b.week].append(Pick(b, who(shared, b, row), m, CANVIADA, comment, was))
            n, status = n - m, CANVIADA
        if n > 0:
            picks[b.week].append(Pick(b, rad, n, status, comment, was if status == CANVIADA else ''))
    # El que falta o sobra respecte del bloc: files esborrades o el nombre d'estudis canviat a mà
    got = defaultdict(int)
    for w in picks:
        for t in picks[w]:
            got[t.block.id] += t.n
    for p in pendings:
        got[p.block_id] += p.n
    new_blocks = []
    for b in plan.blocks:
        n = got[b.id]
        if n < b.n and b.id not in removed:
            pendings.append(Pending(b.id, b.n - n, ['sense radiòleg: a la proposta hi ha menys estudis que a la cobertura']))
        elif 0 < n != b.n:                                  # més estudis, o una part treta
            if n > b.n:
                warnings.append(DataWarning(AVIS, 'Decisions', f"{b.label()}: {b.n} estudis a la cobertura i {n} a la proposta. Es prenen {n}.", f"Ref {b.id}"))
            nb = replace(b, n=n, load=round(b.load * n / b.n, 2) if b.n else n)
            for w in picks:
                for t in picks[w]:
                    if t.block.id == b.id:
                        t.block = nb
            b = nb
        new_blocks.append(b)
    removed = [x for x in dict.fromkeys(removed) if not got[x]]
    assignments = []
    for w in sorted(picks):
        assignments += settle(cfg, w, picks[w])
    order = {b.id: i for i, b in enumerate(new_blocks)}
    assignments.sort(key=lambda a: (order[a.block_id], a.name))
    pendings.sort(key=lambda p: order[p.block_id])
    return replace(plan, blocks=new_blocks, assignments=assignments, pendings=pendings, warnings=_unique(warnings), validated=True,
                   removed=removed)


def changed_blocks(plan: Plan) -> set:
    """Blocs en què Gestió TD ha canviat, rebutjat o tret la proposta de l'eina."""
    bm = plan.blocks_by_id()                                # un arrossegat ja porta els rebuigs d'altres setmanes
    refused = {p.block_id for p in plan.pendings if p.avoid or (bm[p.block_id].avoid and not bm[p.block_id].carried_from)}
    return {a.block_id for a in plan.assignments if a.status == CANVIADA} | refused | set(plan.removed)


def _unique(ws: list) -> list:
    seen, out = set(), []
    for w in ws:
        k = (w.level, w.category, w.message, w.source)
        if k not in seen:
            seen.add(k)
            out.append(w)
    return out


# --------------------------------------------------------------------------- Excel -> pla

def read_proposal(path, cfg: Config, display_name: str = '') -> Plan:
    """Llegeix una proposta desada per l'eina, amb les decisions que s'hi hagin escrit."""
    book = Book.open(path)
    name = display_name or str(path)
    sheet = book.sheet('Proposta')
    spec = {h: [h] for h in HEADERS}
    rows, hrow, cmap = read_table(book, sheet, spec, required=['Ref', 'Estudis', 'Dilluns'], key_cols=['Ref']) if sheet else ([], None, {})
    if hrow is None:
        raise ValueError("no és una proposta generada per l'eina (falta la pestanya Proposta o les seves columnes)")
    blocks, seen = [], set()
    for r in rows:
        ref, week = clean(r.get('Ref')), parse_date(r.get('Dilluns'))
        if not ref or ref in seen or week is None:
            continue
        seen.add(ref)
        n = int(parse_number(r.get('Estudis del bloc')) or 0)
        load = parse_number(r.get('Càrrega del bloc'))
        ck = clean(r.get('Clau centre')) or norm_key(r.get('Centre'))
        c = cfg.centres.get(ck)
        blocks.append(Block(id=ref, centre=ck, centre_name=clean(r.get('Centre')), week=monday_of(week), date=parse_date(r.get('Data')),
                            date_end=parse_date(r.get('Data final')), mod=clean(r.get('Modalitat')), franja=clean(r.get('Franja')),
                            room=clean(r.get('Sala')), specs=[x for x in clean(r.get('Codis òrgan')).split('/') if x],
                            organ_text=clean(r.get('Òrgan o sistema')), n=n, unit=ESTUDIS if fold(r.get('Unitat')).startswith('expl') else AGENDA,
                            complexity=clean(r.get('Complexitat')), load=load if load is not None else n, notes=clean(r.get('Observacions')),
                            source=clean(r.get('Origen')), protocol=bool(c and c.protocol),
                            estimated_week=parse_bool(r.get('Estimada'), False), carried_from=parse_date(r.get('Arrossegada de')),
                            fixed=_keys(r.get('Pacte'), cfg), avoid=_keys(r.get('Rebutjada a'), cfg)))
    memory = Memory(cfg, _read_history(book, cfg))
    base = Plan(config=cfg, weeks=sorted({b.week for b in blocks}), blocks=blocks, assignments=[], pendings=[], warnings=[], stats=[],
                generated_at=dt.datetime.now().replace(microsecond=0, second=0), memory=memory, source=name)
    return decide(base, rows)


def _keys(text, cfg: Config) -> list:
    found = [cfg.names.find(x)[0] for x in clean(text).split(';') if x.strip()]
    return [r.key for r in found if r]


HISTORY = ['Dilluns', 'Radiòleg', 'Estudis', 'Extra', 'Agenda']


def history_rows(plan: Plan, weeks: int = 4) -> list:
    """Setmanes anteriors a la proposta que cal recordar (la pròpia proposta ja és a la seva pestanya)."""
    if plan.memory is None or not plan.weeks:
        return []
    first = min(plan.weeks)
    keep = first - dt.timedelta(days=7 * weeks)
    names = plan.config.radiologists
    rows = [{'Dilluns': r.week, 'Radiòleg': names[r.rad].name if r.rad in names else r.rad, 'Estudis': r.load, 'Extra': r.extra,
             'Agenda': '|'.join('' if x is None else str(x) for x in r.slot) if r.slot else ''}
            for r in plan.memory.rows if keep <= r.week < first]
    return sorted(rows, key=lambda r: (r['Dilluns'], r['Radiòleg'], r['Agenda']))


def _read_history(book: Book, cfg: Config) -> list:
    sheet = book.sheet('Històric')
    if not sheet:
        return []
    rows, _, _ = read_table(book, sheet, {h: [h] for h in HISTORY}, required=['Dilluns', 'Radiòleg'], key_cols=['Dilluns'])
    out = []
    for r in rows:
        w = parse_date(r.get('Dilluns'))
        if w is None:
            continue
        rd, _ = cfg.names.find(r.get('Radiòleg'))
        slot = None
        if clean(r.get('Agenda')):
            p = clean(r.get('Agenda')).split('|')
            if len(p) == 5:
                slot = (p[0], p[1], p[2], int(p[3]) if p[3].isdigit() else None, p[4])
        out.append(Past(monday_of(w), rd.key if rd else clean(r.get('Radiòleg')), parse_number(r.get('Estudis'), 0) or 0,
                        parse_number(r.get('Extra'), 0) or 0, slot))
    return out


# --------------------------------------------------------------------------- Continuïtat

def continue_from(prev: Optional[Plan], cfg: Config, blocks: list, weeks: list) -> tuple:
    """(blocs, memòria, avisos) per planificar weeks a partir d'una proposta anterior validada."""
    if prev is None or not weeks:
        return blocks, Memory(cfg), []
    first, notes = min(weeks), []
    pb = prev.blocks_by_id()
    mem = Memory(cfg, [r for r in (prev.memory.rows if prev.memory else []) if r.week < first])
    for w in prev.weeks:
        if w < first:
            mem.close(w)
    for a in prev.assignments:
        b = pb[a.block_id]
        if b.week < first:
            mem.add(Past(b.week, a.rad, a.load, a.extra, None if b.divisible else b.slot()))
    # Pendents de setmanes anteriors: entren a la primera setmana
    carried = []
    for i, p in enumerate((p for p in prev.pendings if pb[p.block_id].week < first), start=1):
        b = pb[p.block_id]
        carried.append(replace(b, id=f"P{i:02d}", week=first, n=p.n, load=round(b.load * p.n / b.n, 2) if b.n else p.n, fixed=[],
                               locked=False, estimated_week=False, carried_from=b.carried_from or b.week, avoid=b.avoid + p.avoid))
    if carried:
        notes.append(DataWarning(INFO, 'Continuïtat', f"{len(carried)} blocs pendents ({sum(b.n for b in carried)} estudis) passen de setmanes anteriors a la del {iso_label(first)}.",
                                 prev.source))
    # Mateixa setmana ja validada: es manté i només es reparteix el que és nou
    done = defaultdict(list)
    for a in prev.assignments:
        b = pb[a.block_id]
        if b.week in weeks and a.rad in cfg.radiologists:
            done[_key(b)].append([a.rad, a.n])
    refused = defaultdict(list)
    for p in prev.pendings:
        refused[_key(pb[p.block_id])] += pb[p.block_id].avoid + p.avoid
    out, kept = [], 0
    for b in blocks:
        if refused.get(_key(b)):
            b = replace(b, avoid=refused[_key(b)])
        old = done.pop(_key(b), None)
        if not old:
            out.append(b)
            continue
        kept += 1
        if not b.divisible and len(old) == 1:
            out.append(replace(b, fixed=[old[0][0]], locked=True))
            continue
        left, parts = b.n, []
        for rad, n in old:
            m = min(n, left)
            if m > 0:
                parts.append((rad, m))
                left -= m
        if left and parts and not b.divisible:              # agenda compartida que ha crescut: la resta, a l'últim
            parts[-1] = (parts[-1][0], parts[-1][1] + left)
            left = 0
        for j, (rad, n) in enumerate(parts):
            out.append(replace(b, id=f"{b.id}{chr(97 + j)}", n=n, load=round(b.load * n / b.n, 2), fixed=[rad], locked=True))
        if left:
            out.append(replace(b, id=f"{b.id}{chr(97 + len(parts))}", n=left, load=round(b.load * left / b.n, 2), fixed=[], locked=False))
    if kept:
        notes.append(DataWarning(INFO, 'Continuïtat', f"{kept} blocs ja validats es mantenen amb el mateix radiòleg; només es reparteix el que és nou.", prev.source))
    if done:
        gone = sum(n for v in done.values() for _, n in v)
        notes.append(DataWarning(AVIS, 'Continuïtat', f"{len(done)} blocs validats ({gone} estudis) ja no són a les cobertures.", prev.source,
                                 "Si el centre els ha anul·lat, avisa el radiòleg."))
    return carried + out, mem, notes


def _key(b: Block) -> tuple:
    if b.divisible:
        return (b.centre, b.week, b.mod, tuple(sorted(b.specs)))
    return (b.centre, b.date, b.franja, b.room_key, b.mod, b.week)
