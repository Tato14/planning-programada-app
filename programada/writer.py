"""Excel de sortida: la proposta que revisa Gestió TD i, un cop validada, l'assignació.

Pestanyes: Resum, Proposta (editable), Per radiòleg, un calendari per centre amb el format del
planning de TD (setmanes, màquina i franja), els volums de la plataforma, el RIS i RM3, Pendents,
Avisos, Paràmetres i regles, i l'Històric que dona continuïtat a la setmana següent.
Les vistes són Taules d'Excel amb nom (tProposta, tRadiolegs, tPendents...), filtrables i llegibles
des de Power Automate."""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from typing import Optional

import openpyxl
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, PatternFill, Side
from openpyxl.styles import Font as _Font
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.table import Table, TableStyleInfo

from . import __version__
from .config_io import _PARAM_LABELS
from .model import Plan, ERROR, AVIS, INFO, CANVIADA
from .normalize import WEEKDAY_LONG, SPEC_LABEL, fold, iso_label, month_name, norm_key
from .proposal import DECISIONS, EDITABLE, HEADERS, HISTORY, PENDENT, TECHNICAL, WAS, changed_blocks, history_rows, proposal_rows



def Font(**kw):
    return _Font(name='Calibri', **{'sz': 11, **kw})


BLUE = '1F4E79'
HEAD, HEAD_FONT = PatternFill('solid', fgColor=BLUE), Font(bold=True, color='FFFFFF')
EDIT_HEAD, EDIT = PatternFill('solid', fgColor='BF8F00'), PatternFill('solid', fgColor='FFF9E5')
TITLE, SUB = Font(bold=True, sz=16, color=BLUE), Font(bold=True, color=BLUE)
NOTE = Font(italic=True, color='595959')
TOP = Alignment(wrap_text=True, vertical='top')
RED, ORANGE = PatternFill('solid', bgColor='F8CBAD', fgColor='F8CBAD'), PatternFill('solid', bgColor='FFE699', fgColor='FFE699')
LEVEL = {ERROR: PatternFill('solid', fgColor='F8CBAD'), AVIS: PatternFill('solid', fgColor='FFF2CC'), INFO: PatternFill('solid', fgColor='EDEDED')}
# Els colors del planning de TD
CAL = {'Matí': 'DBDBDB', 'Tarda': 'E2EFDA', 'Nit': 'BDD7EE', 'Tot el dia': 'FFF2CC', '': 'F2F2F2'}
DATE_FILL = PatternFill('solid', fgColor='FFC000')
_side = Side(style='thin', color='7F7F7F')
BOX = Border(left=_side, right=_side, top=_side, bottom=_side)


def align(v, wrap: bool = False) -> Alignment:
    """Xifres a la dreta amb un petit marge i dates a l'esquerra, perquè no toquin el text de la columna del costat."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return Alignment(vertical='top', horizontal='right', indent=1)
    return Alignment(wrap_text=wrap, vertical='top', horizontal='left' if isinstance(v, dt.date) else None)


def short_name(name: str) -> str:
    return name.split(',')[0].strip()


def table(ws, name: str, headers: list, rows: list, row: int = 1, widths: Optional[dict] = None, wrap: tuple = (),
          formats: Optional[dict] = None) -> int:
    """Escriu una Taula d'Excel i retorna l'última fila."""
    data = rows or [[None] * len(headers)]
    for j, h in enumerate(headers, start=1):
        c = ws.cell(row, j, h)
        number = any(isinstance(r[j - 1], (int, float)) for r in rows)
        c.font, c.fill = HEAD_FONT, HEAD
        c.alignment = Alignment(wrap_text=True, vertical='center', horizontal='right' if number else 'left', indent=1 if number else 0)
    for i, values in enumerate(data, start=row + 1):
        for j, v in enumerate(values, start=1):
            c = ws.cell(i, j, v)
            c.alignment = align(v, headers[j - 1] in wrap)
            c.font = Font()
            if isinstance(v, dt.datetime):
                c.number_format = 'dd/mm/yyyy hh:mm'
            elif isinstance(v, dt.date):
                c.number_format = 'dd/mm/yyyy'
            if formats and headers[j - 1] in formats and v is not None:
                c.number_format = formats[headers[j - 1]]
    end = row + len(data)
    t = Table(displayName=name, ref=f"A{row}:{get_column_letter(len(headers))}{end}")
    t.tableStyleInfo = TableStyleInfo(name='TableStyleLight1', showRowStripes=True)
    ws.add_table(t)
    for j, h in enumerate(headers, start=1):
        longest = max([len(str(h))] + [len(str(r[j - 1])) for r in rows[:400] if r[j - 1] is not None])
        w = (widths or {}).get(h, min(max(9, longest + 2), 40))
        col = ws.column_dimensions[get_column_letter(j)]
        col.width = max(col.width if row > 1 and col.width != 13 else 0, w)
    return end


def period(plan: Plan) -> str:
    a, b = min(plan.weeks), max(plan.weeks) + dt.timedelta(days=6)
    return f"del {a:%d/%m/%Y} al {b:%d/%m/%Y}"


def totals(plan: Plan) -> dict:
    demand = sum(b.n for b in plan.blocks if b.id not in plan.removed)
    done = sum(a.n for a in plan.assignments)
    return {'demand': demand, 'assigned': done, 'pending': sum(p.n for p in plan.pendings), 'extra': sum(a.n_extra for a in plan.assignments),
            'fixed': done - sum(a.n_extra for a in plan.assignments), 'rads': len({a.rad for a in plan.assignments}),
            'coverage': done / demand if demand else None}


def centre_rows(plan: Plan) -> list:
    bm = plan.blocks_by_id()
    d = defaultdict(lambda: [0, 0, 0, 0, set()])
    for b in plan.blocks:
        if b.id not in plan.removed:
            d[b.centre_name][0] += b.n
            d[b.centre_name][3] += 0 if b.divisible else 1
    for a in plan.assignments:
        d[bm[a.block_id].centre_name][1] += a.n
        d[bm[a.block_id].centre_name][4].add(a.rad)
    for p in plan.pendings:
        d[bm[p.block_id].centre_name][2] += p.n
    entry = {b.centre_name: plan.config.centres[b.centre].entry if b.centre in plan.config.centres else '' for b in plan.blocks}
    return [[c, entry[c], v[3] or None, v[0], v[1], v[2], len(v[4])] for c, v in sorted(d.items())]


CENTRE_HEADERS = ['Centre', 'Entrada', 'Agendes', 'Estudis', 'Assignats', 'Pendents', 'Radiòlegs']


def radiologist_rows(plan: Plan) -> tuple:
    """Per radiòleg i setmana: fixa contra el seu quadre i extra contra la seva mitjana i màxim."""
    cfg, bm = plan.config, plan.blocks_by_id()
    fixed, extra, centres = defaultdict(float), defaultdict(float), defaultdict(lambda: defaultdict(int))
    for a in plan.assignments:
        b = bm[a.block_id]
        fixed[a.rad, b.week] += a.load - a.extra
        extra[a.rad, b.week] += a.extra
        centres[a.rad][b.centre_name] += a.n
    many = len(plan.weeks) > 1
    label = lambda kind, w: f"{kind} {w:%d/%m}" if many else kind
    headers = ['Radiòleg', 'Especialitat', 'Modalitat', 'Fixos per setmana', 'Extra: mitjana', 'Extra: màxim']
    headers += [label(kind, w) for w in plan.weeks for kind in ('Fixa', 'Extra')]
    headers += (['Total fixa', 'Total extra'] if many else []) + ['Extra sobre la mitjana', 'Centres']
    rows = []
    known = {k: r for k, r in cfg.radiologists.items() if r.in_fixed or r.extra_max > 0 or k in centres}
    others = [k for k in centres if k not in cfg.radiologists]
    num = lambda x: round(x, 1) if x % 1 else int(x)
    for k in sorted(known, key=lambda k: fold(known[k].name)) + sorted(others):
        r = known.get(k)
        name = r.name if r else k
        quota = '' if not r or not r.in_fixed else f"{r.fixed_min:g}" if r.fixed_min == r.fixed_max else f"{r.fixed_min:g}-{r.fixed_max:g}"
        row = [name, '/'.join(SPEC_LABEL.get(s, s) for s in r.specs) if r else 'fora del quadre', '/'.join(r.mods) if r else '',
               float(quota) if quota.isdigit() else quota or None, r.extra_mean or None if r else None, r.extra_max or None if r else None]
        for w in plan.weeks:
            row += [num(fixed[k, w]) or None, num(extra[k, w]) or None]
        tf, te = sum(fixed[k, w] for w in plan.weeks), sum(extra[k, w] for w in plan.weeks)
        if many:
            row += [num(tf) or None, num(te) or None]
        offered = sum(r.extra_mean * (1 - cfg.absent_fraction(k, w)) for w in plan.weeks) if r else 0
        row += [round(te / offered, 3) if offered else None,
                ', '.join(f"{c} {n}" for c, n in sorted(centres[k].items(), key=lambda t: -t[1]))]
        rows.append(row)
    return headers, rows


def pending_rows(plan: Plan) -> tuple:
    bm = plan.blocks_by_id()
    headers = ['Ref', 'Setmana', 'Centre', 'Dia', 'Franja', 'Sala', 'Modalitat', 'Òrgan o sistema', 'Estudis', 'Per què', 'Candidats']
    rows = []
    for p in plan.pendings:
        b = bm[p.block_id]
        rows.append([b.id, iso_label(b.week), b.centre_name, b.when() if b.date else 'Setmana', b.franja, b.room, b.mod, b.organ_label(), p.n,
                     '; '.join(p.reasons), '; '.join(p.candidates)])
    return headers, rows


# --------------------------------------------------------------------------- Calendari per centre

def calendar(plan: Plan, centre: str) -> tuple:
    """(sales per dia, franges, {(dilluns, dia, sala, franja): [(bloc, assignacions, pendents)]})."""
    by_block, pend = plan.of_block(), defaultdict(int)
    for p in plan.pendings:
        pend[p.block_id] += p.n
    rooms, cells, names = defaultdict(set), defaultdict(list), {}
    for b in plan.blocks:
        if b.centre != centre or b.date is None or b.divisible or b.id in plan.removed:
            continue
        wd = b.date.weekday()
        key = norm_key(b.room)
        names.setdefault(key, b.room or b.mod or 'Sala')
        rooms[wd].add(key)
        cells[b.date - dt.timedelta(days=wd), wd, key, b.franja].append((b, by_block.get(b.id, []), pend[b.id]))
    used = {f for (_, _, _, f) in cells}
    franges = [f for f in ('Matí', 'Tarda', 'Nit') if f in used or f in ('Matí', 'Tarda')]
    franges += [f for f in ('Tot el dia', '') if f in used]
    order = {wd: sorted(rooms[wd], key=lambda k: (names[k].upper()[:2], names[k])) for wd in range(7)}
    return order, names, franges, cells


def _calendar_sheet(wb, plan: Plan, centre: str, title: str, used: set):
    order, names, franges, cells = calendar(plan, centre)
    ws = wb.create_sheet(sheet_name(title, used))
    ws['A1'] = f"PLANNING TD · {title.upper()} · {span_name(plan).upper()}"
    ws['A1'].font = Font(bold=True, sz=16)
    ws.column_dimensions['A'].width = 12
    cols, col = {}, 2
    for wd in range(7):
        cols[wd] = (col, order[wd] or [None])
        col += len(cols[wd][1])
    for wd in range(7):
        c0, rs = cols[wd]
        for j in range(len(rs)):
            ws.column_dimensions[get_column_letter(c0 + j)].width = 19 if rs[0] is not None else 9
    row = 3
    bold, plain = InlineFont(b=True, sz=10, rFont='Calibri'), InlineFont(sz=9, rFont='Calibri')
    alert = InlineFont(b=True, sz=10, rFont='Calibri', color='C00000')
    for w in sorted({k[0] for k in cells} | {x for x in plan.weeks if any(b.centre == centre and b.week == x for b in plan.blocks)}):
        ws.cell(row + 1, 1, 'SETMANA').font = Font(bold=True)
        ws.cell(row + 2, 1, 'MÀQUINA').font = Font()
        for wd in range(7):
            c0, rs = cols[wd]
            for i, v, fill, fmt in ((0, WEEKDAY_LONG[wd].upper(), None, None), (1, w + dt.timedelta(days=wd), DATE_FILL, 'dd/mm')):
                for j in range(len(rs)):
                    x = ws.cell(row + i, c0 + j)
                    x.border = BOX
                    if fill:
                        x.fill = fill
                x = ws.cell(row + i, c0, v)
                x.font, x.alignment = Font(), Alignment(horizontal='center')
                if fmt:
                    x.number_format = fmt
                if len(rs) > 1:
                    ws.merge_cells(start_row=row + i, start_column=c0, end_row=row + i, end_column=c0 + len(rs) - 1)
            for j, room in enumerate(rs):
                x = ws.cell(row + 2, c0 + j, names.get(room, '') if room is not None else '')
                x.font, x.border, x.alignment = Font(), BOX, Alignment(horizontal='center')
        for i in range(3):
            ws.cell(row + i, 1).border = BOX
        for f_i, franja in enumerate(franges):
            r = row + 3 + f_i
            fill = PatternFill('solid', fgColor=CAL[franja])
            x = ws.cell(r, 1, (franja or 'Sense franja').upper())
            x.font, x.fill, x.border, x.alignment = Font(), fill, BOX, Alignment(vertical='center')
            tallest = 1
            for wd in range(7):
                c0, rs = cols[wd]
                for j, room in enumerate(rs):
                    x = ws.cell(r, c0 + j)
                    x.fill, x.border, x.alignment = fill, BOX, Alignment(wrap_text=True, vertical='center', horizontal='center')
                    parts, lines = [], 0
                    for b, asg, miss in cells.get((w, wd, room, franja), []):
                        what = ' '.join(t for t in (b.mod if norm_key(b.mod) not in norm_key(b.room) else '', b.organ_label()) if t)
                        more = f" ({b.when()})" if b.date_end and b.date_end != b.date else ''
                        for a in asg:
                            text = f"{short_name(a.name)}\n"
                            parts += [TextBlock(bold, ('\n' if parts else '') + text), TextBlock(plain, f"{what} · {a.n}{more}")]
                            lines += 2 + (len(text) > 21) + (len(what) + len(more) > 18)
                        if miss:
                            parts += [TextBlock(alert, ('\n' if parts else '') + 'PENDENT\n'), TextBlock(plain, f"{what} · {miss}{more}")]
                            lines += 2 + (len(what) + len(more) > 18)
                    if parts:
                        x.value = CellRichText(*parts)
                        tallest = max(tallest, lines)
            ws.row_dimensions[r].height = max(20, 13.5 * tallest + 5)
        row += 3 + len(franges) + 1
    ws.freeze_panes = 'B3'
    ws.sheet_view.zoomScale = 85
    return ws


def _volume_sheet(wb, plan: Plan, centre: str, title: str, used: set):
    """Plataforma, RIS i RM3: quants estudis porta cadascú cada setmana."""
    bm = plan.blocks_by_id()
    ws = wb.create_sheet(sheet_name(title, used))
    ws['A1'] = f"PLANNING TD · {title.upper()} · {span_name(plan).upper()}"
    ws['A1'].font = Font(bold=True, sz=16)
    ws['A2'] = 'Aquest centre es reparteix per nombre d’estudis i setmana, no per agendes.'
    ws['A2'].font = NOTE
    acc, total = defaultdict(int), defaultdict(int)
    for a in plan.assignments:
        b = bm[a.block_id]
        if b.centre == centre:
            what = ' '.join(x for x in (b.mod, b.organ_label()) if x)
            acc[(0, a.name, what), b.week] += a.n
    for p in plan.pendings:
        b = bm[p.block_id]
        if b.centre == centre:
            acc[(1, 'PENDENT', ' '.join(x for x in (b.mod, b.organ_label()) if x)), b.week] += p.n
    rows = []
    for k in sorted({k for k, _ in acc}, key=lambda k: (k[0], fold(k[1]), k[2])):
        vals = [acc.get((k, w)) for w in plan.weeks]
        rows.append([k[1], k[2]] + vals + [sum(v or 0 for v in vals)])
        for w, v in zip(plan.weeks, vals):
            total[w] += v or 0
    rows.append(['TOTAL', ''] + [total[w] or None for w in plan.weeks] + [sum(total.values())])
    name = 'tVolum' + ''.join(ch for ch in title.title() if ch.isascii() and ch.isalnum())[:20]
    end = table(ws, name, ['Radiòleg', 'Activitat'] + [f"Setmana {iso_label(w)}" for w in plan.weeks] + ['Total'], rows, row=4,
                widths={'Radiòleg': 32, 'Activitat': 18})
    for c in range(1, len(plan.weeks) + 4):
        ws.cell(end, c).font = Font(bold=True)
    for r in range(5, end):
        if ws.cell(r, 1).value == 'PENDENT':
            ws.cell(r, 1).font = Font(bold=True, color='C00000')
    return ws


def span_name(plan: Plan) -> str:
    """'Novembre 2026' si són totes les setmanes d'un mes; si no, el període."""
    from .coverage_io import month_weeks
    first = min(plan.weeks).replace(day=1)
    return month_name(first) if sorted(plan.weeks) == month_weeks(first) else period(plan)


def sheet_name(title: str, used: set) -> str:
    base = ''.join(ch for ch in title if ch not in '[]:*?/\\').strip()[:31] or 'Centre'
    name, i = base, 2
    while fold(name) in used:
        name = f"{base[:28]} {i}"
        i += 1
    used.add(fold(name))
    return name


# --------------------------------------------------------------------------- Llibre

def write_plan(plan: Plan, path, checks: list = None, files: list = None):
    """checks: resultat de validator.check(plan). files: Coverage.files, per dir què s'ha llegit."""
    wb = openpyxl.Workbook()
    used = {fold(x) for x in ('Resum', 'Proposta', 'Per radiòleg', 'Pendents', 'Avisos', 'Paràmetres i regles', 'Històric', 'Llistes')}
    _summary(wb.active, plan, checks or [], files or [])
    _proposal_sheet(wb, plan)
    _radiologist_sheet(wb, plan)
    names = {}
    for b in plan.blocks:
        names.setdefault(b.centre, (b.divisible, b.centre_name))
    for key, (volume, name) in sorted(names.items(), key=lambda kv: (kv[1][0], fold(kv[1][1]))):
        (_volume_sheet if volume else _calendar_sheet)(wb, plan, key, name, used)
    ws = wb.create_sheet('Pendents')
    headers, rows = pending_rows(plan)
    table(ws, 'tPendents', headers, rows, widths={'Per què': 60, 'Candidats': 60}, wrap=('Per què', 'Candidats'))
    ws.freeze_panes = 'A2'
    _warnings_sheet(wb, plan, checks or [])
    _params_sheet(wb, plan)
    ws = wb.create_sheet('Històric')
    ws['A1'] = "Setmanes anteriors que l'eina té en compte per rotar agendes i compensar l'extra. No s'edita."
    ws['A1'].font = NOTE
    table(ws, 'tHistoric', HISTORY, [[r[h] for h in HISTORY] for r in history_rows(plan)], row=3)
    ws = wb.create_sheet('Llistes')
    ws['A1'] = 'Radiòlegs'
    known = sorted((r.name for r in plan.config.radiologists.values()), key=fold)
    extra = sorted({n for r in plan.config.rules for n in r.names if n not in known}, key=fold)
    for i, n in enumerate(known + extra, start=2):
        ws.cell(i, 1, n)
    ws.sheet_state = 'hidden'
    for ws in wb.worksheets:
        ws.page_setup.orientation = 'landscape'
        ws.page_setup.paperSize = ws.PAPERSIZE_A3 if ws.max_column > 14 else ws.PAPERSIZE_A4
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
    wb.save(path)
    return path


def _summary(ws, plan: Plan, checks: list, files: list):
    ws.title = 'Resum'
    t = totals(plan)
    ws['A1'] = "Activitat programada TD · " + ('assignació validada' if plan.validated else 'proposta per revisar')
    ws['A1'].font = TITLE
    n = len(plan.weeks)
    ws['A2'] = f"{n} setman{'a' if n == 1 else 'es'}, {period(plan)}. Quadre: {plan.config.source}. Generat el {plan.generated_at:%d/%m/%Y %H:%M} amb la versió {__version__}."
    ws['A2'].font = NOTE
    errors = [w for w in checks if w.level == ERROR]
    warned = [w for w in checks if w.level == AVIS]
    status = f"{len(errors)} incompliments: vegeu Avisos" if errors else f"cap incompliment; {len(warned)} canvis de TD per revisar" if warned else 'cap incompliment'
    kpis = [('Estudis demanats', t['demand'], None), ('Assignats', t['assigned'], None), ('Pendents', t['pending'], None),
            ('Cobertura', t['coverage'], '0.0%'), ("D'activitat fixa", t['fixed'], None), ("D'activitat extra", t['extra'], None),
            ('Radiòlegs amb activitat', t['rads'], None), ('Comprovació de regles', status, None)]
    if plan.validated:
        kpis.append(('Canvis de Gestió TD', f"{len(changed_blocks(plan))} de {len(plan.blocks)} agendes o volums", None))
    for i, (k, v, fmt) in enumerate(kpis, start=4):
        ws.cell(i, 1, k).font = SUB
        c = ws.cell(i, 2, v)
        c.font, c.alignment = Font(), Alignment(horizontal='left')
        if fmt:
            c.number_format = fmt
    r = 5 + len(kpis)
    if not plan.validated:
        ws.cell(r, 1, 'Com es revisa').font = SUB
        for i, line in enumerate((
                "1. A la pestanya Proposta, les columnes grogues són vostres. Una fila sense res escrit vol dir conforme.",
                "2. Per canviar algú, tria'l a Radiòleg final. Per repartir una agenda, posa el segon a Comparteix amb i quants estudis fa.",
                "3. Rebutja: queda pendent i passa a la setmana següent, sense tornar-la a proposar a la mateixa persona. Treu: no la fa TD.",
                "4. Desa el fitxer i torna'l a carregar a l'eina: comprova els canvis i prepara els correus. És també el punt de partida de la setmana següent."), start=1):
            ws.cell(r + i, 1, line).font = Font()
        r += 6
    ws.cell(r, 1, 'Per centre').font = SUB
    r = table(ws, 'tCentres', CENTRE_HEADERS, centre_rows(plan), row=r + 1) + 2
    ws.cell(r, 1, 'Per setmana').font = SUB
    bm, weeks = plan.blocks_by_id(), []
    for w in plan.weeks:
        asg = [a for a in plan.assignments if bm[a.block_id].week == w]
        weeks.append([iso_label(w), sum(b.n for b in plan.blocks if b.week == w and b.id not in plan.removed), sum(a.n for a in asg),
                      sum(p.n for p in plan.pendings if bm[p.block_id].week == w), sum(a.n - a.n_extra for a in asg), sum(a.n_extra for a in asg),
                      len({a.rad for a in asg})])
    r = table(ws, 'tSetmanes', ['Setmana', 'Estudis', 'Assignats', 'Pendents', 'Fixa', 'Extra', 'Radiòlegs'], weeks, row=r + 1) + 2
    if files:
        ws.cell(r, 1, "Fitxers llegits").font = SUB
        table(ws, 'tFitxers', ['Fitxer', 'Full', 'Files', 'Format'], [[f, s, n_, k] for f, s, n_, k in files], row=r + 1)
    ws.column_dimensions['A'].width = 34
    for c in 'BCDEFG':
        ws.column_dimensions[c].width = 14
    ws.sheet_view.showGridLines = False


def _proposal_sheet(wb, plan: Plan):
    ws = wb.create_sheet('Proposta')
    data = proposal_rows(plan)
    end = table(ws, 'tProposta', HEADERS, [[r[h] for h in HEADERS] for r in data],
                widths={'Ref': 7, 'Setmana': 12, 'Centre': 17, 'Dia': 11, 'Franja': 10, 'Sala': 12, 'Modalitat': 10, 'Òrgan o sistema': 17,
                        'Estudis': 8, 'Radiòleg proposat': 28, 'Tipus': 15, 'Estat': 10, WAS: 24, 'Decisió': 11, 'Radiòleg final': 26,
                        'Comparteix amb': 24, "Estudis de l'altre": 10, 'Comentari': 24, 'Motiu': 40, 'Avisos': 48},
                wrap=('Motiu', 'Avisos', 'Comentari', 'Tipus', 'Òrgan o sistema', 'Radiòleg proposat', 'Radiòleg final', 'Comparteix amb'))
    ws.row_dimensions[1].height = 32
    col = {h: get_column_letter(i) for i, h in enumerate(HEADERS, start=1)}
    for h in EDITABLE:
        ws[f"{col[h]}1"].fill = EDIT_HEAD
        for r in range(2, end + 1):
            ws[f"{col[h]}{r}"].fill = EDIT
    known = len(plan.config.radiologists) + len({n for r in plan.config.rules for n in r.names})
    dv = DataValidation(type='list', formula1='"' + ','.join(DECISIONS) + '"', allow_blank=True)
    dn = DataValidation(type='list', formula1=f"Llistes!$A$2:$A${known + 2}", allow_blank=True, showErrorMessage=False)
    dq = DataValidation(type='whole', operator='between', formula1='1', formula2='500', allow_blank=True, errorTitle='Estudis',
                        error="Quants estudis fa el segon radiòleg (en blanc, la meitat).")
    dv.add(f"{col['Decisió']}2:{col['Decisió']}{end}")
    for h in ('Radiòleg final', 'Comparteix amb'):
        dn.add(f"{col[h]}2:{col[h]}{end}")
    dq.add(f"{col[EDITABLE[3]]}2:{col[EDITABLE[3]]}{end}")
    for v in (dv, dn, dq):
        ws.add_data_validation(v)
    est, fin, dec = (f"${col[h]}2" for h in ('Estat', 'Radiòleg final', 'Decisió'))
    area = f"A2:{col[WAS]}{end}"
    ws.conditional_formatting.add(area, FormulaRule(formula=[f'AND({est}="{PENDENT}",{fin}="",{dec}<>"Treu")'], fill=RED, stopIfTrue=True))
    ws.conditional_formatting.add(area, FormulaRule(formula=[f'OR({fin}<>"",{dec}="Rebutja",{dec}="Treu",{est}="{CANVIADA}")'], fill=ORANGE))
    for h in TECHNICAL + ([] if any(r[WAS] for r in data) else [WAS]):
        ws.column_dimensions[col[h]].hidden = True
    ws.freeze_panes = ws[f"{col['Dia']}2"]
    return ws


def _radiologist_sheet(wb, plan: Plan):
    ws = wb.create_sheet('Per radiòleg')
    headers, rows = radiologist_rows(plan)
    end = table(ws, 'tRadiolegs', headers, rows, widths={'Radiòleg': 32, 'Centres': 60, 'Especialitat': 18, **{h: 10 for h in headers[2:-1]}},
                wrap=('Centres', 'Especialitat'), formats={'Extra sobre la mitjana': '0%'})
    ws.row_dimensions[1].height = 45
    mx = get_column_letter(headers.index('Extra: màxim') + 1)
    for j, h in enumerate(headers, start=1):
        if h.startswith('Extra') and not h.startswith(('Extra:', 'Extra sobre')):
            c = get_column_letter(j)
            ws.conditional_formatting.add(f"{c}2:{c}{end}", FormulaRule(formula=[f'AND(ISNUMBER({c}2),ISNUMBER(${mx}2),{c}2>${mx}2)'], fill=ORANGE))
    ws.freeze_panes = 'B2'


def all_warnings(plan: Plan, checks: list) -> list:
    order = {ERROR: 0, AVIS: 1, INFO: 2}
    return sorted(list(checks) + list(plan.warnings), key=lambda w: order.get(w.level, 3))


def _warnings_sheet(wb, plan: Plan, checks: list):
    ws = wb.create_sheet('Avisos')
    ws_ = all_warnings(plan, checks)
    table(ws, 'tAvisos', ['Nivell', 'Categoria', 'Missatge', 'Origen', 'Suggeriment'],
          [[w.level, w.category, w.message, w.source, w.suggestion] for w in ws_],
          widths={'Nivell': 9, 'Categoria': 15, 'Missatge': 80, 'Origen': 50, 'Suggeriment': 45}, wrap=('Missatge', 'Origen', 'Suggeriment'))
    for i, w in enumerate(ws_, start=2):
        ws.cell(i, 1).fill = LEVEL.get(w.level, LEVEL[INFO])
    ws.freeze_panes = 'A2'


def _params_sheet(wb, plan: Plan):
    ws = wb.create_sheet('Paràmetres i regles')
    cfg, p = plan.config, plan.config.params
    ws['A1'] = 'Paràmetres amb què s’ha calculat'
    ws['A1'].font = SUB
    shown = {k: getattr(p, k) for k in _PARAM_LABELS if k not in ('reply_to', 'signature')}
    shown = {k: ('Sí' if v else 'No') if isinstance(v, bool) else round(v * 100, 1) if k == 'margin' else v for k, v in shown.items()}
    r = table(ws, 'tParametres', ['Paràmetre', 'Valor'], [[_PARAM_LABELS[k], v] for k, v in shown.items()], row=2, widths={'Paràmetre': 46}) + 2
    ws.cell(r, 1, 'Regles del quadre de Gestió TD').font = SUB
    rows = [[x.kind, cfg.centres[x.centre].name if x.centre in cfg.centres else 'Tots', x.mod, SPEC_LABEL.get(x.organ, x.organ),
             '; '.join(x.names), x.value or None, x.notes] for x in cfg.rules]
    r = table(ws, 'tRegles', ['Regla', 'Centre', 'Modalitat', 'Òrgan', 'Radiòlegs (en ordre)', 'Valor', 'Observacions'], rows, row=r + 1,
              widths={'Regla': 46, 'Radiòlegs (en ordre)': 60, 'Observacions': 70}, wrap=('Observacions', 'Radiòlegs (en ordre)')) + 2
    if plan.stats:
        ws.cell(r, 1, 'Càlcul').font = SUB
        label = {'OPTIMAL': 'Òptim', 'FEASIBLE': 'Vàlid (aturat pel temps)'}
        table(ws, 'tCalcul', ['Setmana', 'Resultat', 'Segons'], [[iso_label(w), label.get(s, s), round(x, 1)] for w, s, x in plan.stats], row=r + 1)
