"""Lectura del quadre de Gestió TD: activitat fixa, activitat extra, centres, regles,
absències i paràmetres.

Les dues primeres pestanyes accepten el quadre tal com el manté Gestió TD (capçaleres en
català o castellà: 'Estudios fijos semanales', 'Centro prioritario', '2ª Prioridad'...).
Les premisses que no caben en una columna són files de la pestanya Regles."""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

from .model import (Config, Radiologist, Centre, Rule, Params, DataWarning, RULE_KINDS, AGENDA, ESTUDIS,
                    ERROR, AVIS, INFO)
from .normalize import (clean, fold, norm_key, parse_number, parse_date, parse_specs, parse_modalities, parse_capacity,
                        parse_franja, parse_weekday, parse_bool, split_list)
from .names import NameIndex, CentreIndex
from .xlsx_tables import Book, read_table

_CENTRE_COLS = {f'c{i}': [f'{i}a prioritat', f'{i}ª prioritat', f'{i}ª Prioridad', f'{i}a prioridad'] for i in range(2, 9)}
SPEC_FIXED = {
    'name': ['Radiòleg', 'Radiólogo', 'Radiòleg/oga'], 'guard': ['Guàrdies', 'Guardias'],
    'spec': ['Sistema/òrgan', 'Sistem Organ', 'Sistema Organ', 'Especialitat'],
    'mod': ['Modalitat', 'Modalidad'],
    'fixed': ['Estudis fixos setmanals', 'Estudios fijos semanales', 'Fixos setmanals'],
    'c1': ['Centre prioritari', 'Centro prioritario'], **_CENTRE_COLS,
    'notes': ['Particularitat', 'Particularidad', 'Observacions'], 'email': ['Correu', 'Correu (IA)', 'Email', 'Correo'],
}
SPEC_EXTRA = {
    'active': ['Actiu', 'Activo'], 'name': ['Radiòleg', 'Radiólogo'],
    'spec': ['Sistema/òrgan', 'B-N', 'Especialitat'], 'mod': ['Modalitat', 'Modalidad'],
    'mean': ['Estudis mitjana setmanal', 'Estudios media semanal', 'Mitjana setmanal', 'Mitjana'],
    'max': ['Estudis màxims setmanals', 'Estudios máximos semanal', 'Màxim setmanal', 'Màxim'],
    'c1': ['Centre prioritari', 'Centro prioritario'], **_CENTRE_COLS,
    'notes': ['Observacions', 'Particularitat'], 'email': ['Correu', 'Email', 'Correo'],
}
SPEC_CENTRES = {
    'name': ['Centre', 'Centros', 'Centro'], 'aliases': ['Altres noms', 'Àlies'],
    'entry': ['Entrada', 'Per on entren', 'Por dónde entran petis'],
    'unit': ["S'assigna per", 'Unitat', "Unitat d'assignació"],
    'protocol': ['Protocol·lització prèvia', 'Protocolización previa'],
    'notice': ["Dies d'avís", 'Avís (dies)'], 'only': ['Només la roda', 'Accés restringit'],
    'rotate': ['Rotació (setmanes)', 'Rotació'], 'count': ['Compta per', 'Compta'],
    'fixed_roster': ['Hi fan activitat fixa', 'Roda fixa'], 'extra_roster': ['Hi fan activitat extra', 'Roda extra'],
    'roster': ['Radiòlegs de la roda', 'Radiólogos prioridad'], 'kind': ['Tipus de programació', 'Tipo de programación'],
    'spec': ['Especialitat', 'Especialidad'], 'mod': ['Modalitat', 'Modalidad'],
    'notes': ['Observacions', 'Particularidades'],
}
SPEC_RULES = {
    'kind': ['Tipus', 'Regla'], 'centre': ['Centre'], 'mod': ['Modalitat'], 'organ': ['Òrgan', 'Sistema/òrgan'],
    'room': ['Sala'], 'franja': ['Franja'], 'day': ['Dia'], 'rads': ['Radiòlegs (en ordre)', 'Radiòlegs', 'Radiòleg'],
    'value': ['Valor'], 'notes': ['Observacions'],
}
SPEC_ABS = {'name': ['Radiòleg', 'Radiólogo'], 'code': ['Codi', 'Tipus', 'Motiu'],
            'from': ['Des de', 'Inici', 'Desde'], 'to': ['Fins a', 'Final', 'Hasta'], 'notes': ['Observacions']}
_PARAM_LABELS = {
    'margin': 'Marge sobre el màxim setmanal (%)', 'min_chunk': 'Lot mínim (exploracions)',
    'weight_low': 'Pes complexitat baixa', 'weight_normal': 'Pes complexitat normal',
    'weight_high': 'Pes complexitat alta', 'outside_roster': 'Proposar radiòlegs de fora de la roda',
    'fill_fixed': "Completar els fixos amb altres centres",
    'time_limit_s': 'Temps màxim de càlcul per setmana (s)', 'reply_to': 'Bústia de resposta',
    'signature': 'Signatura dels correus',
}
_ABS = {'v': 'V', 'vacances': 'V', 'vacaciones': 'V', 'b': 'B', 'baixa': 'B', 'c': 'C', 'congres': 'C',
        'formacio': 'C', 'a': 'A', 'absencia': 'A', 'm': 'M', 'mig dia': 'M'}


def _centre_list(rec: dict, idx: CentreIndex, warn, who: str) -> list:
    out = []
    for i in range(1, 9):
        v = clean(rec.get(f'c{i}'))
        if not v:
            continue
        k = idx.find(v)
        if k is None:
            warn(AVIS, f"{who}: el centre '{v}' no és a la pestanya Centres.", 'Afegeix-lo a Centres (o com a "Altres noms").')
            continue
        if k not in out:
            out.append(k)
    return out


def _split_roster(text: str, kind: str) -> list:
    """'FIJA Alpha, Beta _ ACI Gamma' -> [('FIJA Alpha, Beta', True), ('ACI Gamma', False)]. Un tros sense
    etiqueta és extra si va darrere dels fixos; si no, del tipus de programació del centre."""
    out, default = [], bool(re.match(r'\w*\s*fi[jx]', kind) or re.search(r'fi[jx]\w*$', kind.split('/')[0]))
    for part in re.split(r'_|(?=\bACI\b)|(?=\bFIJA\b)|(?<=fija\.)|(?<=fixa\.)', text):
        f = fold(part)
        if not re.search(r'[a-z]{3}', f):
            continue
        is_fixed = True if re.search(r'\bfi[jx]', f) else False if re.search(r'\b(aci|extra)\b', f) else default
        out.append((part, is_fixed))
        default = False if is_fixed else default
    return out


def load_config(path, display_name: str = '') -> Config:
    book = Book.open(path)
    src = display_name or Path(str(path)).name
    warnings = []

    def warn_at(sheet, row, category):
        def w(level, msg, sugg=''):
            warnings.append(DataWarning(level, category, msg, f"{sheet}, fila {row}" if row else sheet, sugg))
        return w

    # ----------------------------------------------------------------- Centres
    centres, raw_centres = {}, []
    sh = book.sheet('Centres', 'Centros y premisas', 'Centres i premisses')
    if sh:
        rows, hrow, cmap = read_table(book, sh, SPEC_CENTRES, required=['name'], key_cols=['name'])
        for rec in rows:
            name = clean(rec.get('name'))
            if not name or fold(name).startswith(('premis', 'asignar', 'hacer', 'caracter', 'confirm', 'una vez', 'de platafo', 'adjunt', 'rm cardio', 'dr')):
                if name and fold(name).startswith('premis'):
                    break
                continue
            key = norm_key(name)
            entry = clean(rec.get('entry'))
            unit_t = fold(rec.get('unit'))
            unit = (ESTUDIS if unit_t.startswith(('explor', 'estud')) else AGENDA if unit_t.startswith('agend')
                    else ESTUDIS if fold(entry).startswith(('plataf', 'ris')) or fold(name).startswith('rm3') else AGENDA)
            notice = parse_number(rec.get('notice'), 0) or 0
            protocol = parse_bool(rec.get('protocol'), False)
            c = Centre(key=key, name=name, aliases=split_list(rec.get('aliases')), entry=entry, unit=unit,
                       protocol=protocol, notice_days=int(notice) or (2 if protocol else 0),
                       only_roster=parse_bool(rec.get('only'), False) or fold(entry) == 'ris',
                       rotate_weeks=int(parse_number(rec.get('rotate'), 0) or 0),
                       count_patients=fold(rec.get('count')).startswith('pacient'),
                       default_mods=parse_modalities(rec.get('mod')), default_specs=parse_specs(rec.get('spec')),
                       notes=clean(rec.get('notes')), row=rec['_row'])
            centres[key] = c
            raw_centres.append((c, clean(rec.get('fixed_roster')), clean(rec.get('extra_roster')), clean(rec.get('roster')), fold(rec.get('kind'))))
    cidx = CentreIndex(centres)

    # --------------------------------------------------------------- Radiòlegs
    rads, by_mail = {}, {}

    def get_rad(name: str, email: str) -> Radiologist:
        m = fold(email).replace(' ', '')
        if m and m in by_mail:
            r = by_mail[m]
            if len(norm_key(name)) > len(norm_key(r.name)):
                r.name = name                     # el nom més complet dels dos quadres
            return r
        c = NameIndex(rads).candidates(name)
        r = c[0] if len(c) == 1 and (not m or not c[0].email) else None
        if r is None:
            k = norm_key(name)
            r = Radiologist(name=name, key=k, email=clean(email))
            rads[k] = r
        if m:
            by_mail[m] = r
        return r

    sh_fix = book.sheet('Activitat fixa', 'Actividad fija IA', 'Actividad fija', 'Fixa')
    if sh_fix:
        rows, hrow, cmap = read_table(book, sh_fix, SPEC_FIXED, required=['name', 'fixed'], key_cols=['name'])
        for rec in rows:
            name = clean(rec.get('name'))
            w = warn_at(sh_fix, rec['_row'], 'Activitat fixa')
            r = get_rad(name, clean(rec.get('email')))
            r.in_fixed = True
            r.guard = clean(rec.get('guard'))
            for s in parse_specs(rec.get('spec')):
                if s not in r.specs:
                    r.specs.append(s)
            for m in parse_modalities(rec.get('mod')):
                if m not in r.mods:
                    r.mods.append(m)
            cap = parse_capacity(rec.get('fixed'))
            if not cap:
                w(AVIS, f"{name}: sense estudis fixos setmanals.")
            else:
                r.fixed_min = sum(c[2] for c in cap)
                r.fixed_max = sum(c[3] for c in cap)
            r.fixed_centres = _centre_list(rec, cidx, w, name)
            r.notes = clean(rec.get('notes')) or r.notes
            r.sources.append(f"{sh_fix}, fila {rec['_row']}")
            if not r.specs or not r.mods:
                w(AVIS, f"{name}: falta l'especialitat o la modalitat.")
    else:
        warnings.append(DataWarning(AVIS, 'Activitat fixa', "No hi ha la pestanya d'activitat fixa: tot es reparteix com a extra.", src))
    sh_ext = book.sheet('Activitat extra', 'Actividad extra IA', 'Actividad extra', 'Extra')
    if sh_ext:
        rows, hrow, cmap = read_table(book, sh_ext, SPEC_EXTRA, required=['name'], key_cols=['name'])
        for rec in rows:
            name = clean(rec.get('name'))
            w = warn_at(sh_ext, rec['_row'], 'Activitat extra')
            r = get_rad(name, clean(rec.get('email')))
            r.in_extra = True
            if not r.email and clean(rec.get('email')):
                r.email = clean(rec.get('email'))
            act = rec.get('active')
            r.extra_active = not (act is not None and fold(act) in ('no', 'n', '0', 'inactiu', 'baixa'))
            for s in parse_specs(rec.get('spec')):
                if s not in r.specs:
                    r.specs.append(s)
            mods = parse_modalities(rec.get('mod'))
            for m in mods:
                if m not in r.mods:
                    r.mods.append(m)
            mean = [c for c in parse_capacity(rec.get('mean')) if not c[1]]
            mx = [c for c in parse_capacity(rec.get('max')) if not c[1]]
            organ_caps = [c for c in parse_capacity(rec.get('mean')) + parse_capacity(rec.get('max')) if c[1]]
            r.mod_mean = {m: (a + b) / 2 for m, _, a, b in mean if m != '*'}
            r.mod_max = {m: b for m, _, a, b in mx if m != '*'}
            any_mean = [(a + b) / 2 for m, _, a, b in mean if m == '*']
            any_max = [b for m, _, a, b in mx if m == '*']
            r.mean = any_mean[0] if any_mean else sum(r.mod_mean.values())
            r.max = any_max[0] if any_max else sum(r.mod_max.values())
            if any_max and r.mod_mean and r.mean > r.max:
                w(AVIS, f"{name}: la mitjana és per modalitat ({', '.join(f'{m} {v:g}' for m, v in r.mod_mean.items())}) però el màxim és únic ({r.max:g}); es compta com a {r.max:g} en total.", 'Confirma-ho amb Gestió TD.')
                r.mean, r.mod_mean = r.max, {}
            r.mean = r.mean or r.max
            r.max = r.max or r.mean
            if r.max < r.mean:
                w(AVIS, f"{name}: el màxim ({r.max:g}) és més petit que la mitjana ({r.mean:g}); es pren el màxim.")
                r.mean = r.max
            if organ_caps and 'PR' not in r.specs:
                r.specs.append('PR')
            given = set(r.mod_mean) | set(r.mod_max)
            missing = [m for m in mods if given and m not in given and not any_mean]
            if missing:
                w(INFO, f"{name}: no diu quants {'/'.join(missing)} pot fer; no se li'n proposen.")
                for m in missing:
                    if m in r.mods and not r.in_fixed:
                        r.mods.remove(m)
            r.extra_centres = _centre_list(rec, cidx, w, name)
            if clean(rec.get('notes')):
                r.notes = '; '.join(x for x in (r.notes, clean(rec.get('notes'))) if x)
            r.sources.append(f"{sh_ext}, fila {rec['_row']}")
            if r.extra_active and not r.max and not r.in_fixed:
                w(AVIS, f"{name}: sense mitjana ni màxim d'estudis; no se li proposa activitat extra.", 'Completa el perfil.')
            elif r.extra_active and r.max and (not r.specs or not r.mods):
                w(AVIS, f"{name}: falta l'especialitat o la modalitat; no se li proposa activitat.", 'Completa el perfil.')
    names = NameIndex(rads)

    # ------------------------------------------- Rodes, regles, absències, paràmetres
    keys = lambda text: [r.key for r in names.in_text(text)]
    for c, fixed, extra, both, kind in raw_centres:
        c.fixed_roster, c.extra_roster = keys(fixed), keys(extra)
        for part, is_fixed in _split_roster(both, kind):
            (c.fixed_roster if is_fixed else c.extra_roster).extend(keys(part))
    rules = []
    sh = book.sheet('Regles')
    if sh:
        rows, hrow, cmap = read_table(book, sh, SPEC_RULES, required=['kind'], key_cols=['kind', 'rads'])
        for rec in rows:
            w = warn_at(sh, rec['_row'], 'Regles')
            kind = next((k for k in RULE_KINDS if fold(rec.get('kind')).startswith(fold(k)[:4])), '')
            if not kind:
                w(AVIS, f"Tipus de regla '{clean(rec.get('kind'))}' desconegut: ignorada.", ' · '.join(RULE_KINDS))
                continue
            ck = cidx.find(rec.get('centre')) if clean(rec.get('centre')) else ''
            if clean(rec.get('centre')) and ck is None:
                w(AVIS, f"Centre '{clean(rec.get('centre'))}' desconegut: regla ignorada.")
                continue
            organ = (parse_specs(rec.get('organ')) or [''])[0]
            day = clean(rec.get('day'))
            r = Rule(kind=kind, centre=ck or '', mod=(parse_modalities(rec.get('mod')) or [''])[0], organ=organ,
                     room=norm_key(rec.get('room')), franja=parse_franja(rec.get('franja')),
                     weekday=None if fold(day).startswith('cap') else parse_weekday(day) if day else None,
                     weekend=fold(day).startswith('cap'), value=parse_number(rec.get('value'), 0) or 0,
                     notes=clean(rec.get('notes')), row=rec['_row'])
            for part in re.split(r'[;\n>]+|(?<=[a-zà-ÿ])\s*,\s*(?=[A-ZÀ-Ý][a-zà-ÿ]+\s*(?:[;,>]|$))', str(rec.get('rads') or '')):
                if not clean(part):
                    continue
                rd, note = names.find(part)
                if rd:
                    r.rads.append(rd.key)
                    r.names.append(rd.name)
                else:
                    r.names.append(clean(part))
                    w(INFO, f"{note}: la regla l'esmenta però no té perfil; se li assigna sense comptar capacitat." if 'no és al quadre' in note else note)
            rules.append(r)
    absences = {}
    sh = book.sheet('Absències', 'Absencies', 'Vacances')
    if sh:
        rows, hrow, cmap = read_table(book, sh, SPEC_ABS, required=['name', 'from'], key_cols=['name', 'from'])
        for rec in rows:
            w = warn_at(sh, rec['_row'], 'Absències')
            rd, note = names.find(rec.get('name'))
            a, b = parse_date(rec.get('from')), parse_date(rec.get('to'))
            if rd is None or a is None:
                w(AVIS, f"Absència ignorada: {note if rd is None else 'falta la data d’inici'}.")
                continue
            code = _ABS.get(fold(rec.get('code')), 'A' if not clean(rec.get('code')) else fold(rec.get('code'))[:1].upper())
            d = a
            while d <= (b or a):
                absences.setdefault(rd.key, {})[d] = code if code in ('V', 'B', 'C', 'A', 'M') else 'A'
                d += dt.timedelta(days=1)
    params = Params()
    sh = book.sheet('Paràmetres', 'Parametres')
    if sh:
        ws = book.data[sh]
        labels = {norm_key(v): k for k, v in _PARAM_LABELS.items()}
        for r in range(1, min(ws.max_row, 60) + 1):
            k = labels.get(norm_key(ws.cell(row=r, column=1).value))
            v = book.value(sh, r, 2)
            if not k or v in (None, ''):
                continue
            if k in ('reply_to', 'signature'):
                setattr(params, k, clean(v))
            elif k in ('outside_roster', 'fill_fixed'):
                setattr(params, k, parse_bool(v, getattr(params, k)))
            else:
                n = parse_number(v)
                if n is None:
                    warnings.append(DataWarning(AVIS, 'Paràmetres', f"Valor '{clean(v)}' no numèric per a '{_PARAM_LABELS[k]}': s'usa el valor per defecte.", f"{sh}, fila {r}"))
                    continue
                setattr(params, k, n / 100 if k == 'margin' and n > 1 else n)
    params.clamp()
    if not rads:
        warnings.append(DataWarning(ERROR, 'Radiòlegs', "El fitxer no té cap radiòleg: calen les pestanyes Activitat fixa i/o Activitat extra.", src))
    if not centres:
        warnings.append(DataWarning(AVIS, 'Centres', "No hi ha la pestanya Centres: tots els centres es tracten per agendes i sense roda.", src))
    cfg = Config(source=src, radiologists=rads, centres=centres, rules=rules, params=params, absences=absences,
                 warnings=warnings)
    cfg.names = names
    return cfg
