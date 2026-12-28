"""Lectura de les cobertures que envien els centres (una per centre o diverses al mateix
fitxer) i de les extraccions d'estudis del SAP.

La plantilla comuna és una taula amb Centre, Data, Modalitat, Franja, Sala, Activitat, Òrgan
o sistema, Exploracions, Complexitat, Observacions i Radiòleg fix. Cada centre l'omple una
mica a la seva manera i aquí es llegeix igualment:
  - títols a sobre, columnes canviades d'ordre o que falten, centre només a la primera fila
  - 'NRL/BDY', 'MSQ', 'Osteo', 'SME'; 'TAC 2', 'RM 1,5'; 'MATÍ' i 'Matí'
  - '14 i 15/11/2026', 'Dilluns 2', 'Divendres' amb l'etiqueta 'Setmana 9 al 15 novembre',
    'novembre' o buit (volum del mes, que es reparteix per setmanes)
  - anys mal escrits (2020 per 2026), el número a la columna equivocada, files repetides
Tot el que s'interpreta o no s'entén surt als avisos amb el fitxer i la fila.

De les extraccions del SAP (una fila per estudi) només se'n llegeixen la data, la sala i la
prestació: la columna de pacient no es llegeix mai.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Optional

from .model import (Block, Centre, Config, DataWarning, ESTUDIS, ERROR, AVIS, INFO)
from .names import CentreIndex
from .normalize import (clean, fold, norm_key, parse_date, parse_franja, parse_modalities, parse_organs, parse_complexity,
                        parse_number, parse_week_label, month_in_text, monday_of, fmt_date, SPEC_LABEL,
                        _WEEKDAY_MAP)
from .xlsx_tables import Book, find_header, _is_empty

SPEC_COV = {
    'centre': ['Centre', 'Hospital', 'Centro'], 'date': ['Data', 'Fecha', 'Dia'],
    'mod': ['Modalitat', 'Modalidad'], 'franja': ['Franja', 'Torn', 'Turno'],
    'room': ['Sala', 'Equip', 'Màquina', 'Agenda'], 'act': ['Activitat', 'Actividad'],
    'organ': ['Òrgan o sistema', 'Organ o sistema', 'Òrgan', 'Especialitat'],
    'n': ['Exploracions', 'Nº exploracions', "Nombre d'exploracions", 'Estudis', 'Proves'],
    'cx': ['Complexitat', 'Complejidad'], 'notes': ['Observacions', 'Notes', 'Comentaris'],
    'fixed': ['Radiòleg fix', 'Radiòleg assignat', 'Radiòleg'],
}
SPEC_SAP = {
    'date': ['Data', 'Fecha', 'Data exploració'], 'room': ['Sala tractament (descr)', 'Sala tractament', 'Sala', 'Equip'],
    'prest': ['Denomin.prestació', 'Prestació', 'Denominació prestació', 'Prova', 'Exploració'],
    'rad': ['Radiòleg responsable', 'Radiòleg', 'Metge informador'], 'centre': ['Centre', 'Hospital'],
}


@dataclass
class CovRow:
    """Una fila de cobertura ja interpretada. date=None i week=None -> volum del mes."""
    centre: str
    centre_name: str
    date: Optional[dt.date]
    date_end: Optional[dt.date]
    week: Optional[dt.date]
    month: Optional[dt.date]
    mod: str
    franja: str
    room: str
    specs: list
    organ_text: str
    n: int
    patients: Optional[int]
    complexity: str
    notes: str
    fixed_text: str
    fixed: Optional[str]
    source: str
    file: str = ''


@dataclass
class Coverage:
    rows: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    files: list = field(default_factory=list)          # [(fitxer, full, files llegides, format)]
    actual: dict = field(default_factory=dict)         # {(centre, dilluns, radiòleg): n} de les extraccions del SAP

    def weeks(self) -> list:
        """Setmanes amb demanda (dilluns)."""
        out = set()
        for r in self.rows:
            if r.week:
                out.add(r.week)
            elif r.month:
                out.update(month_weeks(r.month))
        return sorted(out)


def month_weeks(month: dt.date) -> list:
    """Setmanes d'un mes: les que comencen en un dilluns d'aquell mes (4 o 5). Cap setmana és de dos mesos."""
    d = month.replace(day=1)
    d += dt.timedelta(days=(7 - d.weekday()) % 7)
    out = []
    while d.month == month.month:
        out.append(d)
        d += dt.timedelta(days=7)
    return out


_RANGE = re.compile(r'(\d{1,2})(?:[/.](\d{1,2}))?\s*(?:i|y|-|a|al|fins al)\s*(\d{1,2})[/.](\d{1,2})(?:[/.](\d{2,4}))?')
_DM = re.compile(r'(?<!\d)(\d{1,2})[/.\-](\d{1,2})(?:[/.\-](\d{2,4}))?(?!\d)')


def _mk(y, m, d) -> Optional[dt.date]:
    try:
        return dt.date(y, m, d)
    except ValueError:
        return None


class _Dates:
    """Interpreta la columna Data amb el context del fitxer (any, mes i etiqueta de setmana)."""

    def __init__(self, dates: list, month_hint: Optional[int], near: dt.date):
        self.centre = sorted(dates)[len(dates) // 2] if dates else None
        self.year = self.centre.year if self.centre else near.year
        self.near = self.centre or near
        self.month_hint = month_hint
        self.last = None

    def _first(self, month: int) -> dt.date:
        """Primer dia d'un mes escrit sense any: el més proper a la resta de dates (gener, vist des de
        desembre, és el de l'any que ve)."""
        return min((dt.date(self.near.year + i, month, 1) for i in (-1, 0, 1)), key=lambda d: abs((d + dt.timedelta(days=14) - self.near).days))

    def _fix_year(self, d: dt.date) -> tuple:
        """Un any mal escrit (2020 per 2026) es corregeix al que queda més a prop de la resta del fitxer."""
        if self.centre is None or abs((d - self.centre).days) <= 180:
            return d, ''
        near = [x for x in (_mk(self.centre.year + i, d.month, d.day) for i in (-1, 0, 1)) if x]
        best = min(near, key=lambda x: abs((x - self.centre).days), default=d)
        return (best, f"any {d.year} corregit a {best.year}") if best != d else (d, '')

    def read(self, v, week: Optional[dt.date]) -> tuple:
        """(data, data final, dilluns, primer dia del mes, avís o '')."""
        note = ''
        if v is None or (isinstance(v, str) and not v.strip()):
            return None, None, week, None if week else self._month(None), ''
        d = parse_date(v) if not isinstance(v, str) or re.fullmatch(r'\s*\d.*', v) else None
        if d is not None:
            d, note = self._fix_year(d)
            self.last = d
            return d, d, monday_of(d), None, note
        f = fold(v)
        m = _RANGE.search(f)
        if m:
            d1, m1, d2, m2 = int(m.group(1)), m.group(2), int(m.group(3)), int(m.group(4))
            y = int(m.group(5)) if m.group(5) else self.year
            y = y + 2000 if y < 100 else y
            b = _mk(y, m2, d2)
            a = _mk(y if not m1 or int(m1) <= m2 else y - 1, int(m1) if m1 else (m2 if d1 <= d2 else m2 - 1 or 12), d1)
            if a and b and a <= b:
                self.last = b
                return a, b, monday_of(a), None, ''
        m = _DM.search(f)
        if m:
            y = int(m.group(3)) if m.group(3) else self.year
            d = _mk(y + 2000 if y < 100 else y, int(m.group(2)), int(m.group(1)))
            if d:
                self.last = d
                return d, d, monday_of(d), None, ''
        toks = re.findall(r'[a-z]+|\d+', f)
        wd = next((_WEEKDAY_MAP[t] for t in toks if len(t) >= 5 and t in _WEEKDAY_MAP), None)
        day = next((int(t) for t in toks if t.isdigit() and 1 <= int(t) <= 31), None)
        if wd is not None and week is not None:
            d = week + dt.timedelta(days=wd)
            if day is not None and d.day != day:
                note = f"'{clean(v)}' no quadra amb la setmana del {week:%d/%m}: es pren {fmt_date(d)}"
            self.last = d
            return d, d, week, None, note
        if wd is not None and day is not None:
            for mm in self._near_months():
                d = _mk(self._first(mm).year, mm, day)
                if d and d.weekday() == wd:
                    self.last = d
                    return d, d, monday_of(d), None, ''
        wk = parse_week_label(f, self._label_year(f), self.month_hint) if re.search(r'\bsetmana\b|\bsemana\b|\bdel\b', f) else None
        if wk:
            return None, None, wk, None, ''
        mi = month_in_text(f)
        if mi:
            return None, None, None, self._first(mi), ''
        if wd is not None:
            return None, None, None, self._month(None), f"'{clean(v)}' sense número ni setmana: es tracta com a volum del mes"
        return None, None, None, self._month(None), f"data '{clean(v)}' no s'entén: es tracta com a volum del mes"

    def _near_months(self) -> list:
        base = (self.last.month if self.last else self.month_hint) or 1
        order = [base, (self.month_hint or base), base % 12 + 1, (base - 2) % 12 + 1]
        return list(dict.fromkeys(order))

    def _month(self, _) -> Optional[dt.date]:
        m = self.month_hint or (self.last.month if self.last else None)
        return self._first(m) if m else None

    def _label_year(self, text: str) -> int:
        """Any d'una etiqueta de setmana ('Setmana 4 al 10 gener'), que no en porta mai."""
        m = month_in_text(text) or self.month_hint
        return self._first(m).year if m else self.year


def _load_book(src):
    if isinstance(src, (bytes, bytearray)):
        import io
        return Book.open(io.BytesIO(src))
    return Book.open(src)


def load_coverage(files: list, cfg: Config, near: Optional[dt.date] = None) -> Coverage:
    """files: [(ruta o bytes, nom a mostrar)]. Els mesos sense any es prenen a prop de les dates dels
    altres fitxers o, si no n'hi ha, de near (avui)."""
    cov, books, dates = Coverage(), [], []
    for src, name in files:
        try:
            books.append((_load_book(src), name))
        except Exception as e:
            cov.warnings.append(DataWarning(ERROR, 'Cobertures', f"No es pot llegir '{name}' com a Excel ({type(e).__name__}).", name))
    for book, _ in books:
        for ws in book.data.worksheets:
            dates += [d for row in ws.iter_rows(max_row=min(ws.max_row, 400), max_col=min(ws.max_column, 12), values_only=True)
                      for d in (v.date() if isinstance(v, dt.datetime) else v for v in row) if isinstance(d, dt.date)]
    near = sorted(dates)[len(dates) // 2] if dates else near or dt.date.today()
    for book, name in books:
        n0 = len(cov.rows)
        found = False
        old_layout = 0
        for sheet in book.data.sheetnames:
            ws = book.data[sheet]
            if fold(sheet).startswith(('exempl', 'ejempl', 'instruc')) or (ws.max_row < 2 and ws.max_column < 3):
                continue
            hrow, cmap = find_header(book, sheet, SPEC_COV, max_scan=12, required=['n', 'date'])
            if hrow is not None and len(cmap) >= 5:
                _read_table(book, sheet, hrow, cmap, cfg, name, near, cov)
                found = True
                continue
            hrow, cmap = find_header(book, sheet, SPEC_SAP, max_scan=5, required=['date', 'prest'])
            if hrow is not None:
                _read_sap(book, sheet, hrow, cmap, cfg, name, cov)
                found = True
                continue
            if any(isinstance(ws.cell(r, c).value, str) and fold(ws.cell(r, c).value) in ('equip', 'maquina', 'setmana')
                   for r in range(1, min(ws.max_row, 12) + 1) for c in range(1, min(ws.max_column, 6) + 1)):
                old_layout += 1
        if not found:
            cov.warnings.append(DataWarning(ERROR, 'Cobertures', f"'{name}' no té cap full amb el format de cobertura (Centre, Data, Modalitat, Franja, Sala, Exploracions...).", name,
                                            'Fes servir la plantilla comuna.'))
        elif old_layout:
            cov.warnings.append(DataWarning(INFO, 'Cobertures', f"'{name}': {old_layout} fulls en format calendari antic no s'han llegit (només els que tenen la taula comuna).", name))
        if found and len(cov.rows) == n0:
            cov.warnings.append(DataWarning(AVIS, 'Cobertures', f"'{name}' no té cap fila amb exploracions.", name))
    _find_duplicates(cov)
    return cov


def _centre_from(text: str, cidx: CentreIndex, cfg: Config) -> Optional[Centre]:
    k = cidx.find(text)
    return cfg.centres.get(k) if k else None


def _new_centre(text: str, cfg: Config) -> Centre:
    key = norm_key(text)
    if key not in cfg.centres:
        cfg.centres[key] = Centre(key=key, name=clean(text))
    return cfg.centres[key]


def _read_table(book: Book, sheet: str, hrow: int, cmap: dict, cfg: Config, name: str, near: dt.date, cov: Coverage):
    ws = book.data[sheet]
    cidx = CentreIndex(cfg.centres)
    fdates = [parse_date(ws.cell(r, cmap['date']).value) for r in range(hrow + 1, ws.max_row + 1)
              if not isinstance(ws.cell(r, cmap['date']).value, str)]
    fdates = [d for d in fdates if d]
    ck = cidx.find(name)
    skip = {w for a in ([cfg.centres[ck].name] + cfg.centres[ck].aliases if ck else []) for w in re.findall(r'[a-z]+', fold(a))}
    month = month_in_text(name, skip) or (Counter(d.month for d in fdates).most_common(1)[0][0] if fdates else month_in_text(sheet))
    dates = _Dates(fdates, month, near)
    # Etiquetes de setmana en columnes fora de la taula, per blocs separats per files buides
    label_cols = [c for c in range(1, min(ws.max_column, 40) + 1) if c not in cmap.values() and c < max(cmap.values())]
    groups, cur = {}, []
    for r in range(hrow + 1, ws.max_row + 1):
        filled = any(not _is_empty(ws.cell(r, c).value) for c in cmap.values())
        if filled:
            cur.append(r)
        if not filled or r == ws.max_row:
            if cur:
                label = None
                for rr in cur:
                    for c in label_cols:
                        v = ws.cell(rr, c).value
                        if isinstance(v, str):
                            label = label or parse_week_label(v, dates._label_year(fold(v)), dates.month_hint)
                for rr in cur:
                    groups[rr] = label
                cur = []
    agg = defaultdict(list)

    def add(level, msg, row, sugg=''):
        agg[(level, msg, sugg)].append(row)

    centre = None
    n_read = 0
    for r in range(hrow + 1, ws.max_row + 1):
        get = lambda k: book.value(sheet, r, cmap[k]) if k in cmap else None
        ctext = clean(get('centre'))
        if ctext and _is_empty(get('n')) and _is_empty(get('act')):
            ctext = ''                       # una nota o un títol sota la taula, no una agenda
        if ctext:
            c = _centre_from(ctext, cidx, cfg)
            if c is None:
                c = _new_centre(ctext, cfg)
                add(AVIS, f"Centre '{ctext}' no és a la pestanya Centres del quadre de TD: es tracta per agendes i sense roda.", r,
                    "Afegeix-lo a Centres (o com a 'Altres noms' d'un que ja hi sigui).")
                cidx = CentreIndex(cfg.centres)
            centre = c
        n_raw, act = get('n'), clean(get('act'))
        n = parse_number(n_raw)
        note_extra = ''
        if n is None and isinstance(n_raw, str):
            m = re.match(r'\s*(\d+)', n_raw)
            n = float(m.group(1)) if m else None
        if n is None and act and re.fullmatch(r'\d+([.,]\d+)?', act):
            n = parse_number(act)
            note_extra = clean(n_raw)
            act = ''
            add(INFO, "El nombre d'exploracions és a la columna Activitat: es llegeix d'allà.", r)
        if n is None or n <= 0:
            continue
        if centre is None:
            centre = _centre_from(name, cidx, cfg) or _new_centre(re.sub(r'\.(xlsx|xls)$', '', name, flags=re.I), cfg)
            add(INFO, f"Sense centre a la primera fila: es pren del nom del fitxer ({centre.name}).", r)
        d, d_end, week, month, dnote = dates.read(get('date'), groups.get(r))
        if dnote:
            add(AVIS, dnote[0].upper() + dnote[1:] + '.', r)
        if month is not None:
            add(INFO, f"{centre.name} només dona el total del mes: es reparteix a parts iguals entre les {len(month_weeks(month))} setmanes.", r,
                'Si el centre pot donar la xifra de cada setmana, el repartiment serà més ajustat.')
        elif d is None and week is None:
            add(AVIS, 'Fila sense data i sense cap mes al fitxer: no es pot planificar.', r, 'Omple la columna Data.')
        mods = parse_modalities(get('mod'))
        mod = mods[0] if mods else (centre.default_mods[0] if len(centre.default_mods) == 1 else '')
        if not mod:
            add(AVIS, 'Fila sense modalitat (TC o RM).', r, "Omple la columna Modalitat.")
        organ_text = clean(get('organ'))
        specs, unk = parse_organs(organ_text)
        aspecs, aunk = parse_organs(act) if act else ([], [])
        amods = parse_modalities(act)
        if aspecs and specs and set(aspecs) != set(specs):
            if amods and mod and amods[0] != mod:
                add(INFO, f"L'activitat '{act}' no quadra amb la modalitat {mod}: es fa servir l'òrgan ('{organ_text}').", r)
            else:
                add(AVIS, f"Activitat '{act}' i òrgan '{organ_text}' no coincideixen: es fa servir l'activitat.", r, 'Confirma-ho amb el centre.')
                specs, organ_text = aspecs, act
        elif aspecs and not specs:
            specs, organ_text = aspecs, act
        if unk and not specs:
            add(AVIS, f"Òrgan o sistema '{organ_text}' no s'entén: es buscarà qualsevol radiòleg de la modalitat.", r, 'Neuro, Body, Múscul (SMS), Cardio, Mama...')
        if not specs:
            specs = list(centre.default_specs) if len(centre.default_specs) == 1 else []
            if not organ_text and not specs:
                add(INFO if clean(get('fixed')) else AVIS, "Fila sense òrgan o sistema.", r, "Omple la columna Òrgan o sistema.")
        notes = clean(get('notes'))
        for extra_c in range(max(cmap.values()) + 1, max(cmap.values()) + 3):
            v = clean(ws.cell(r, extra_c).value)
            if len(v) > 2 and fold(v) not in ('x', 'ok'):
                notes = '; '.join(x for x in (notes, v) if x)
        if note_extra:
            notes = '; '.join(x for x in (notes, note_extra) if x)
        mp = re.search(r'(\d+)\s*pacien', fold(notes))
        ftext = clean(get('fixed'))
        fkey = None
        if ftext:
            rd, fnote = cfg.names.find(ftext, prefer=lambda x: x.covers(specs) and x.does(mod))
            if rd is None:
                add(AVIS, f"Radiòleg {fnote}.", r)
            else:
                fkey = rd.key
        cov.rows.append(CovRow(centre=centre.key, centre_name=centre.name, date=d, date_end=d_end, week=week, month=month,
                               mod=mod, franja=parse_franja(get('franja')), room=clean(get('room')), specs=specs,
                               organ_text=organ_text, n=int(round(n)), patients=int(mp.group(1)) if mp else None,
                               complexity=parse_complexity(get('cx')), notes=notes, fixed_text=ftext, fixed=fkey,
                               source=f"{sheet}, fila {r}" if len(book.data.sheetnames) > 1 else f"fila {r}", file=name))
        n_read += 1
    cov.files.append((name, sheet, n_read, 'cobertura'))
    for (level, msg, sugg), rows in agg.items():
        where = f"{name} · {sheet} · fila " + ', '.join(map(str, rows[:10])) + ('…' if len(rows) > 10 else '')
        cov.warnings.append(DataWarning(level, 'Cobertures', msg, where, sugg))


def _read_sap(book: Book, sheet: str, hrow: int, cmap: dict, cfg: Config, name: str, cov: Coverage):
    ws = book.data[sheet]
    cidx = CentreIndex(cfg.centres)
    if any(fold(ws.cell(hrow, c).value).startswith(('pacient', 'nhc', 'cip', 'historia')) for c in range(1, ws.max_column + 1)):
        cov.warnings.append(DataWarning(INFO, 'Cobertures', "El fitxer té una columna amb identificadors de pacient: l'eina no la llegeix ni la desa.",
                                        name, "Esborra-la abans de pujar el fitxer a un servidor que no sigui de l'IDI."))
    groups, unknown, n = Counter(), Counter(), 0
    meta = {}
    for r in range(hrow + 1, ws.max_row + 1):
        d = parse_date(ws.cell(r, cmap['date']).value)
        if d is None:
            continue
        room = clean(ws.cell(r, cmap['room']).value) if 'room' in cmap else ''
        ctext = clean(ws.cell(r, cmap['centre']).value) if 'centre' in cmap else ''
        c = _centre_from(ctext, cidx, cfg) or _centre_from(room, cidx, cfg) or _centre_from(name, cidx, cfg)
        if c is None:
            c = _new_centre(room or name, cfg)
            c.unit = ESTUDIS
        prest = clean(ws.cell(r, cmap['prest']).value)
        specs, unk = parse_organs(prest)
        if not specs:
            unknown[prest] += 1
        mod = (parse_modalities(prest) or [''])[0]
        k = (c.key, monday_of(d), mod, tuple(specs[:1]))
        groups[k] += 1
        meta.setdefault(k, c.name)
        n += 1
        rad = clean(ws.cell(r, cmap['rad']).value) if 'rad' in cmap else ''
        if rad:
            rd, _ = cfg.names.find(rad)
            key = (c.key, monday_of(d), rd.key if rd else rad)
            cov.actual[key] = cov.actual.get(key, 0) + 1
    for (ck, mon, mod, specs), cnt in sorted(groups.items()):
        cname = meta[(ck, mon, mod, specs)]
        cov.rows.append(CovRow(centre=ck, centre_name=cname, date=None, date_end=None, week=mon, month=None, mod=mod,
                               franja='', room='', specs=list(specs), organ_text='/'.join(SPEC_LABEL.get(s, s) for s in specs),
                               n=cnt, patients=None, complexity='', notes=f"{cnt} estudis de l'agenda", fixed_text='', fixed=None,
                               source=f"{cnt} files", file=name))
    if unknown:
        cov.warnings.append(DataWarning(AVIS, 'Cobertures', f"Prestacions sense òrgan reconegut: {', '.join(f'{k} ({v})' for k, v in unknown.most_common(5))}.", name))
    cov.files.append((name, sheet, n, "extracció d'estudis"))


def _find_duplicates(cov: Coverage):
    seen, keep = {}, []
    for r in cov.rows:
        if r.date is None:
            keep.append(r)
            continue
        k = (r.centre, r.date, r.date_end, r.franja, norm_key(r.room), r.mod, tuple(sorted(r.specs)), r.n)
        if k in seen:
            first = seen[k]
            cov.warnings.append(DataWarning(AVIS, 'Cobertures', f"Fila repetida ({r.centre_name}, {fmt_date(r.date)}, {r.franja}, {r.room}, {r.n} exploracions): es compta un sol cop.",
                                            f"{r.file} · {r.source} (igual que {first.source})", "Si eren dues agendes, canvia'n la sala o la franja."))
            if r.fixed and not first.fixed:
                first.fixed, first.fixed_text = r.fixed, r.fixed_text
            continue
        seen[k] = r
        keep.append(r)
    cov.rows = keep


# ---------------------------------------------------------------------------
# Blocs per assignar cada setmana
# ---------------------------------------------------------------------------

def weekly_blocks(cov: Coverage, cfg: Config, weeks: list, respect_fixed: bool = True) -> list:
    """Agendes i volums de les setmanes demanades. Els volums del mes es reparteixen per setmanes."""
    p = cfg.params
    out = []
    volumes, vol_load, vol_meta = defaultdict(int), defaultdict(float), {}
    for i, r in enumerate(cov.rows):
        c = cfg.centres[r.centre]
        w = p.weight(r.complexity)
        if r.week is None and r.month is None:
            continue
        if r.week is not None and r.week not in weeks:
            continue
        if r.date is not None or not c.unit == ESTUDIS:
            if r.week is None:
                mw = month_weeks(r.month)
                for mon, n in zip(mw, _split_even(r.n, len(mw))):
                    if mon in weeks and n > 0:
                        out.append(_block(r, c, mon, n, w, cfg, f"{r.file}·{i}·{mon}", respect_fixed, est=True))
                continue
            out.append(_block(r, c, r.week, r.n, w, cfg, f"{r.file}·{i}", respect_fixed))
            continue
        # Volum d'exploracions (plataforma, RIS, RM3): es junta per setmana, modalitat i òrgan
        fk = r.fixed if respect_fixed and r.fixed else ''
        if r.week is not None:
            key = (r.centre, r.week, r.mod, tuple(r.specs), fk)
            volumes[key] += r.n
            vol_load[key] += r.n * w
            vol_meta.setdefault(key, r)
        else:
            mw = month_weeks(r.month)
            for mon, n in zip(mw, _split_even(r.n, len(mw))):
                if mon in weeks and n > 0:
                    key = (r.centre, mon, r.mod, tuple(r.specs), fk)
                    volumes[key] += n
                    vol_load[key] += n * w
                    vol_meta.setdefault(key, r)
    for j, (key, n) in enumerate(sorted(volumes.items())):
        r = vol_meta[key]
        c = cfg.centres[r.centre]
        out.append(_block(r, c, key[1], n, vol_load[key] / n, cfg, f"vol{j}", respect_fixed, est=r.week is None))
    out.sort(key=lambda b: (b.week, b.centre_name, b.date or dt.date.max, b.franja, b.room))
    for i, b in enumerate(out, start=1):
        b.id = f"B{i:03d}"
    return out


def _split_even(n: int, k: int) -> list:
    base, rest = divmod(n, k)
    return [base + (1 if i < rest else 0) for i in range(k)]


def _block(r: CovRow, c: Centre, mon: dt.date, n: int, weight: float, cfg: Config, bid: str, respect_fixed: bool,
           est: bool = False) -> Block:
    load = r.patients if (c.count_patients and r.patients) else n
    return Block(id=bid, centre=c.key, centre_name=c.name, week=mon, date=r.date, date_end=r.date_end, mod=r.mod,
                 franja=r.franja, room=r.room, specs=list(r.specs), organ_text=r.organ_text, n=n, unit=c.unit,
                 complexity=r.complexity, patients=r.patients, load=round(load * weight, 2),
                 fixed=[r.fixed] if respect_fixed and r.fixed else [], fixed_text=r.fixed_text, notes=r.notes,
                 source=f"{r.file} · {r.source}", protocol=c.protocol, estimated_week=est)
