"""Normalització de textos, números, dates, franges, modalitats, òrgans i noms.

Tot el que entra per Excel passa per aquí abans d'arribar al model, de manera que
"MSK", "SME", "Osteo" i "SMS" són la mateixa especialitat, "Setmana 9 al 15 novembre"
és una setmana i "Dra. Alpha" és Alpha, Anna.
"""
from __future__ import annotations

import datetime as dt
import math
import re
import unicodedata
from typing import Optional

# ---------------------------------------------------------------------------
# Textos
# ---------------------------------------------------------------------------


def fold(s) -> str:
    """Minúscules sense accents ni espais als extrems. None -> ''."""
    if s is None:
        return ''
    s = str(s)
    s = unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode()
    return s.strip().lower()


def norm_key(s) -> str:
    """Clau de comparació: fold + sense espais, guions, punts ni barres.

    "RM-Neuro" -> "rmneuro", "Hospital Demo Nord" -> "hospitaldemonord".
    """
    return re.sub(r'[\s\-_./·,;:()\[\]\'"]+', '', fold(s))


def clean(s) -> str:
    """Text net per mostrar (manté accents i majúscules)."""
    if s is None:
        return ''
    if isinstance(s, float) and s.is_integer():
        s = int(s)
    return re.sub(r'\s+', ' ', str(s)).strip()


_STOP = {'de', 'del', 'dels', 'la', 'el', 'els', 'les', 'l', 'd', 'i', 'y', 'the'}


def words(s, singles: bool = False) -> set:
    """Paraules significatives (sense accents ni articles) per comparar noms.

    Els números es mantenen sempre ('CAP Demo 2'). Les lletres soltes només si
    singles=True, i encara llavors una lletra amb punt ('H.', 'U.', 'A.') és una
    abreviatura i no compta; una lletra sense punt ('Edifici A') forma part del nom."""
    out = set()
    for m in re.finditer(r'([a-z0-9]+)(\.?)', fold(s)):
        w, dot = m.group(1), m.group(2)
        if w in _STOP:
            continue
        if len(w) >= 2 or w.isdigit() or (singles and not dot):
            out.add(w)
    return out


def split_list(v) -> list:
    """'Hospital A, Hospital B; C' -> ['Hospital A', 'Hospital B', 'C']."""
    if v is None:
        return []
    out = []
    for part in re.split(r'[,;\n]+', str(v)):
        p = clean(part)
        if p and p not in out:
            out.append(p)
    return out


# ---------------------------------------------------------------------------
# Sí / No i números
# ---------------------------------------------------------------------------

_YES = {'si', 's', 'yes', 'y', 'true', 'cert', '1', 'x', 'ok'}
_NO = {'no', 'n', 'false', 'fals', '0', '-'}


def parse_bool(v, default: bool) -> bool:
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    f = fold(v)
    if f == '':
        return default
    if f in _YES:
        return True
    if f in _NO:
        return False
    return default


def parse_number(v, default: Optional[float] = None) -> Optional[float]:
    """'12,5' -> 12.5 · '1.000' -> 1000 · '1.234,5' -> 1234.5 · '1,234.5' -> 1234.5."""
    if v is None or v == '':
        return default
    if isinstance(v, bool):
        return float(v)
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace('%', '').replace(' ', '').replace('\u00a0', '')
    if s == '':
        return default
    if ',' in s and '.' in s:
        # El separador que surt l'últim és el decimal
        if s.rfind(',') > s.rfind('.'):
            s = s.replace('.', '').replace(',', '.')
        else:
            s = s.replace(',', '')
    elif re.fullmatch(r'-?\d{1,3}(\.\d{3})+', s):
        s = s.replace('.', '')          # 1.000 = mil (separador de milers)
    else:
        s = s.replace(',', '.')
    try:
        return float(s)
    except ValueError:
        return default


def round_half_up(x: float) -> int:
    return int(math.floor(x + 0.5))


_ACTIVE_NO = {'no', 'n', 'inactiu', 'inactiva', 'baixa', 'excedencia', 'vacances', 'fals', 'false',
              'jubilat', 'jubilada', 'permis', '0'}
_ACTIVE_YES = {'si', 's', 'yes', 'y', 'actiu', 'activa', 'x', '1', 'ok', 'cert', 'true'}


def parse_active(v) -> Optional[bool]:
    """Columna 'Actiu': buit = sí. 'No', 'No (baixa)', 'Baixa', 'Excedència'... = no.
    Es mira la primera paraula sencera ('Nou' o 'Només matins' no són 'no'). None si no s'entén."""
    if v is None:
        return True
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    raw = str(v).strip()
    if raw == '':
        return True
    if raw in ('-', '–', '—'):
        return False
    toks = [t for t in re.split(r'[^a-z0-9]+', fold(raw)) if t]
    if not toks:
        return None
    if toks[0] in _ACTIVE_NO:
        return False
    if toks[0] in _ACTIVE_YES:
        return True
    return None


# ---------------------------------------------------------------------------
# Dates
# ---------------------------------------------------------------------------

EXCEL_EPOCH = dt.date(1899, 12, 30)


def parse_date(v) -> Optional[dt.date]:
    """Accepta date, datetime, número de sèrie d'Excel o text dd/mm/aaaa, aaaa-mm-dd."""
    if v is None or v == '':
        return None
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if 20000 < v < 80000:
            return EXCEL_EPOCH + dt.timedelta(days=int(v))
        return None
    s = str(v).strip()
    m = re.match(r'^(\d{4})-(\d{1,2})-(\d{1,2})', s)
    if m:
        try:
            return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = re.match(r'^(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})$', s)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if y < 100:
            y += 2000
        try:
            return dt.date(y, mo, d)
        except ValueError:
            return None
    return None


def parse_date_list(v) -> list:
    """'12/10/2026, 01/11/2026' -> [date, date]. Accepta també una sola data."""
    if v is None or v == '':
        return []
    if isinstance(v, (dt.date, dt.datetime)):
        return [parse_date(v)]
    out = []
    for part in re.split(r'[,;\s]+', str(v)):
        d = parse_date(part)
        if d and d not in out:
            out.append(d)
    return sorted(out)


def monday_of(d: dt.date) -> dt.date:
    return d - dt.timedelta(days=d.weekday())


def next_monday(today: Optional[dt.date] = None) -> dt.date:
    today = today or dt.date.today()
    return monday_of(today) + dt.timedelta(days=7)


def week_label(monday: dt.date) -> str:
    """'2026-W43 (19/10-25/10)'."""
    y, w, _ = monday.isocalendar()
    sunday = monday + dt.timedelta(days=6)
    return f"{y}-W{w:02d} ({monday:%d/%m}-{sunday:%d/%m})"


def week_code(monday: dt.date) -> str:
    y, w, _ = monday.isocalendar()
    return f"{y}W{w:02d}"


def fmt_date(d: Optional[dt.date]) -> str:
    return d.strftime('%d/%m/%Y') if d else ''


# ---------------------------------------------------------------------------
# Dies de la setmana
# ---------------------------------------------------------------------------

WEEKDAY_SHORT = ['Dl', 'Dt', 'Dc', 'Dj', 'Dv', 'Ds', 'Dg']
WEEKDAY_LONG = ['Dilluns', 'Dimarts', 'Dimecres', 'Dijous', 'Divendres', 'Dissabte', 'Diumenge']

_WEEKDAY_MAP = {}
for i, (s_, l_) in enumerate(zip(WEEKDAY_SHORT, WEEKDAY_LONG)):
    _WEEKDAY_MAP[fold(s_)] = i
    _WEEKDAY_MAP[fold(l_)] = i
for i, names in enumerate([
        ('lunes', 'lun', 'l', 'monday', 'mon'),
        ('martes', 'mar', 'm', 'tuesday', 'tue'),
        ('miercoles', 'mie', 'x', 'wednesday', 'wed'),
        ('jueves', 'jue', 'j', 'thursday', 'thu'),
        ('viernes', 'vie', 'v', 'friday', 'fri'),
        ('sabado', 'sab', 's', 'saturday', 'sat'),
        ('domingo', 'dom', 'd', 'sunday', 'sun')]):
    for n in names:
        _WEEKDAY_MAP.setdefault(n, i)


def parse_weekday(v) -> Optional[int]:
    """0 = dilluns ... 6 = diumenge. None si no s'interpreta."""
    if v is None or v == '':
        return None
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        i = int(v)
        return i - 1 if 1 <= i <= 7 else None
    f = fold(v).rstrip('.')
    return _WEEKDAY_MAP.get(f)


def parse_weekday_list(v) -> Optional[list]:
    """"Dl,Dt,Dc,Dj,Dv" -> [0,1,2,3,4]. Accepta rangs "Dl-Dv". Buit -> []. Il·legible -> None."""
    if v is None or str(v).strip() == '':
        return []
    s = str(v)
    m = re.match(r'^\s*([^\s,;\-]+)\s*-\s*([^\s,;\-]+)\s*$', s)
    if m:
        a, b = parse_weekday(m.group(1)), parse_weekday(m.group(2))
        if a is not None and b is not None and a <= b:
            return list(range(a, b + 1))
    out = []
    for part in re.split(r'[,;/\s]+', s):
        if not part or fold(part) in ('i', 'y', 'e', 'and', 'et'):
            continue
        d = parse_weekday(part)
        if d is None:
            return None
        if d not in out:
            out.append(d)
    return sorted(out)


def weekday_list_text(days) -> str:
    return ', '.join(WEEKDAY_SHORT[d] for d in sorted(days))


# ---------------------------------------------------------------------------
# Franges
# ---------------------------------------------------------------------------

FRANGES = ['Matí', 'Tarda', 'Nit', 'Tot el dia']
FRANJA_ORDER = {'Matí': 0, 'Tarda': 1, 'Nit': 2, 'Tot el dia': 3, '': 4}
_FRANJA_MAP = {
    'mati': 'Matí', 'm': 'Matí', 'manana': 'Matí', 'morning': 'Matí', 'am': 'Matí', 'mat': 'Matí',
    'tarda': 'Tarda', 't': 'Tarda', 'tarde': 'Tarda', 'afternoon': 'Tarda', 'pm': 'Tarda', 'tar': 'Tarda',
    'nit': 'Nit', 'n': 'Nit', 'noche': 'Nit', 'night': 'Nit',
    'toteldia': 'Tot el dia', 'dia': 'Tot el dia', 'tot': 'Tot el dia',
    'todoeldia': 'Tot el dia', 'diasencer': 'Tot el dia', 'diacomplet': 'Tot el dia', 'all': 'Tot el dia',
}


def parse_franja(v) -> str:
    """Retorna una de FRANGES o '' si és buit o no interpretable."""
    if v is None:
        return ''
    k = norm_key(v)
    if k == '':
        return ''
    if k in _FRANJA_MAP:
        return _FRANJA_MAP[k]
    # Formats horaris: "8-15", "15-21", "08:00-15:00" -> punt mig del rang
    m = re.match(r'^(\d{1,2})(?::?\d{2})?[-a](\d{1,2})', fold(v).replace(' ', ''))
    if m:
        a, b = int(m.group(1)) % 24, int(m.group(2)) % 24
        if b <= a:
            b += 24
        mid = ((a + b) / 2) % 24
        if 7 <= mid < 15:
            return 'Matí'
        if 15 <= mid < 21:
            return 'Tarda'
        return 'Nit'
    for key, val in _FRANJA_MAP.items():
        if len(key) > 2 and k.startswith(key):
            return val
    return ''


# ---------------------------------------------------------------------------
# Mesos i setmanes escrites a mà
# ---------------------------------------------------------------------------

MONTHS_CA = ['Gener', 'Febrer', 'Març', 'Abril', 'Maig', 'Juny', 'Juliol', 'Agost', 'Setembre', 'Octubre',
             'Novembre', 'Desembre']
_MONTH_WORDS = {}
for _i, _names in enumerate([
        ('gener', 'enero'), ('febrer', 'febrero'), ('marc', 'marzo'), ('abril',), ('maig', 'mayo'),
        ('juny', 'junio'), ('juliol', 'julio'), ('agost', 'agosto'), ('setembre', 'septiembre', 'setiembre'),
        ('octubre',), ('novembre', 'noviembre'), ('desembre', 'diciembre')]):
    for _n in _names:
        _MONTH_WORDS[_n] = _i + 1


def month_in_text(s, skip=()) -> Optional[int]:
    """'Cobertura Demo Nord novembre.xlsx' -> 11. Compta l'últim mes esmentat i no compten les
    paraules del nom del centre (skip): 'Dos de Maig novembre' és novembre."""
    out = None
    for tok in re.findall(r'[a-z]+', fold(s)):
        if tok in _MONTH_WORDS and tok not in skip:
            out = _MONTH_WORDS[tok]
    return out


_WEEK_RE = re.compile(r"(\d{1,2})\s*(?:de\s+|d')?([a-z]+)?\s*(?:al|a|-|fins al)\s*(\d{1,2})\s*(?:de\s+|d')?([a-z]+)?")


def parse_week_label(s, year: int, month_hint: Optional[int] = None) -> Optional[dt.date]:
    """Dilluns de 'Setmana 9 al 15 novembre', 'Del 2 al 8', 'Setmana 28 desembre al 3 gener'."""
    f = fold(s)
    m = _WEEK_RE.search(f)
    if not m:
        return None
    d1, d2 = int(m.group(1)), int(m.group(3))
    m1, m2 = _MONTH_WORDS.get(m.group(2) or ''), _MONTH_WORDS.get(m.group(4) or '')
    if m2 is None and m1 is None:
        m1 = month_hint
    if m1 is None and m2 is not None:
        m1 = m2 if d1 <= d2 else (m2 - 1 or 12)
    if m1 is None:
        return None
    for y in (year, year + 1, year - 1):
        try:
            d = dt.date(y, m1, d1)
        except ValueError:
            continue
        if d.weekday() == 0:
            return d
    try:
        return monday_of(dt.date(year, m1, d1))
    except ValueError:
        return None


def iso_label(monday: dt.date) -> str:
    """'09/11-15/11'."""
    return f"{monday:%d/%m}-{monday + dt.timedelta(days=6):%d/%m}"


def month_name(d: dt.date) -> str:
    return f"{MONTHS_CA[d.month - 1]} {d.year}"


# ---------------------------------------------------------------------------
# Modalitat, especialitat (òrgan o sistema) i complexitat
# ---------------------------------------------------------------------------

SPEC_LABEL = {'N': 'Neuro', 'B': 'Body', 'SMS': 'Múscul', 'C': 'Cardio', 'MA': 'Mama', 'PR': 'Pròstata',
              'COL': 'Columna'}
_ORGANS = [
    ('N', ('neur', 'nrl', 'nr', 'crani', 'cerebr', 'encefal', 'hipofis', 'oid')),
    ('B', ('bod', 'bdy', 'boy', 'abd', 'tora', 'pelvi', 'hepat', 'fetge', 'colang', 'uro', 'digest', 'renal')),
    ('SMS', ('sms', 'msk', 'msq', 'sme', 'oste', 'muscul', 'articul', 'genoll', 'espatll', 'maluc', 'peu', 'turmell',
             'ma', 'canell', 'colze', 'sacroil', 'atm', 'mandib', 'rodilla', 'hombro', 'cadera', 'mano', 'tobillo')),
    ('C', ('cardi', 'cor', 'coronari', 'corazon')),
    ('MA', ('mama', 'mames', 'mamo')),
    ('PR', ('prost',)),
    ('COL', ('column', 'cervic', 'dorsal', 'lumb', 'sacr', 'raquis')),
]
_MOD_TOK = {'rm': 'RM', 'rmn': 'RM', 'mr': 'RM', 'tc': 'TC', 'tac': 'TC', 'ct': 'TC', 'rx': 'RX', 'eco': 'ECO'}
_SKIP = {'de', 'd', 'del', 'la', 'el', 'l', 'i', 'y', 'e', 'sense', 'sin', 'amb', 'con', 'contrast', 'contraste',
         'estudi', 'estudis', 'virtual'}
_COMPOUND = {'cervicodorsal': 'COL', 'dorsolumbar': 'COL', 'cap i coll': 'N', 'toracoabdominal': 'B',
             'toracoabdominopelvic': 'B', 'misc': 'MISC'}


def _organ_of(tok: str) -> str:
    if tok in _COMPOUND:
        return _COMPOUND[tok]
    if tok.startswith('miscel'):
        return 'MISC'
    for code, pref in _ORGANS:
        for p in pref:
            if tok == p or (len(p) >= 3 and tok.startswith(p)):
                return code
    return ''


def parse_organs(v) -> tuple:
    """(['N', 'B'], [paraules no enteses]). 'NRL/BOD/MSQ' -> N, B, SMS; 'RM mama' -> MA.

    En una prestació ('RM de genoll sense contrast') compta la primera part del cos."""
    f = fold(v)
    if not f:
        return [], []
    for k, code in _COMPOUND.items():
        if ' ' in k and k in f:
            f = f.replace(k, ' ' + SPEC_LABEL.get(code, '').lower()[:4] + ' ')
    codes, unknown = [], []
    for tok in re.split(r'[^a-z0-9]+', f):
        if not tok or tok in _SKIP or tok in _MOD_TOK or tok.isdigit() or re.fullmatch(r'\d+(t|5t)?', tok):
            continue
        c = _organ_of(tok)
        if c == 'MISC':
            for x in ('N', 'B', 'SMS'):
                if x not in codes:
                    codes.append(x)
        elif c:
            if c not in codes:
                codes.append(c)
        else:
            unknown.append(tok)
    return codes, unknown


def parse_specs(v) -> list:
    """Especialitats d'un perfil: 'B-N-SMS' -> ['B', 'N', 'SMS'], 'Body' -> ['B']."""
    out = []
    for tok in re.split(r'[^a-z0-9]+', fold(v)):
        c = {'b': 'B', 'n': 'N', 'sms': 'SMS', 'c': 'C'}.get(tok) or _organ_of(tok)
        if c == 'MISC':
            out += [x for x in ('N', 'B', 'SMS') if x not in out]
        elif c and c not in out:
            out.append(c)
    return out


def parse_modalities(v) -> list:
    """'TC y RM' -> ['TC', 'RM'], 'TC-RM' -> ['TC', 'RM'], 'RM ' -> ['RM']."""
    out = []
    for tok in re.split(r'[^a-z]+', fold(v)):
        m = _MOD_TOK.get(tok)
        if m and m not in out:
            out.append(m)
    return out


def parse_complexity(v) -> str:
    """'Alta', 'Baixa', 'Normal' o ''. 'Alta/baixa' (mixta) compta com a normal."""
    f = fold(v)
    hi, lo = bool(re.search(r'alt', f)), bool(re.search(r'baix|baj|low', f))
    if hi and lo:
        return 'Normal'
    return 'Alta' if hi else 'Baixa' if lo else ('Normal' if re.search(r'norm|mitj|med', f) else '')


# ---------------------------------------------------------------------------
# Capacitat escrita a mà: 'TC 20-30; RM 10', '50TC o RM', '30-50', 'RM próstata 5-10'
# ---------------------------------------------------------------------------

def parse_capacity(v) -> list:
    """[(modalitat o '*', òrgan o '', mínim, màxim)]. Un número sol val per a qualsevol modalitat."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return []
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return [('*', '', float(v), float(v))]
    out = []
    for part in re.split(r'[;\n]+|(?<=\d)\s*,\s*(?=[A-Za-z])', str(v)):
        f = fold(part)
        m = re.search(r'(\d+(?:[.,]\d+)?)\s*(?:-|a|–)?\s*(\d+(?:[.,]\d+)?)?', f)
        if not m:
            continue
        a = float(m.group(1).replace(',', '.'))
        b = float(m.group(2).replace(',', '.')) if m.group(2) else a
        words_ = re.sub(r'\d+(?:[.,]\d+)?', ' ', f)
        mods = [x for x in (_MOD_TOK.get(t) for t in re.split(r'[^a-z]+', words_)) if x]
        either = bool(re.search(r'\b(tc|tac)\b.*\b(o|or)\b.*\brm\b|\brm\b.*\b(o|or)\b.*\b(tc|tac)\b', words_))
        organ = 'PR' if 'prost' in words_ else ''
        mod = '*' if either or not mods else mods[0]
        out.append((mod, organ, min(a, b), max(a, b)))
    return out


# ---------------------------------------------------------------------------
# Noms de centres
# ---------------------------------------------------------------------------

_CENTRE_NOISE = {'idi', 'hospital', 'universitari', 'universitario', 'h', 'cap', 'centre', 'centro', 'barcelona',
                 'virtual', 'hvh', 'doctor', 'dr', 'de', 'd', 'del', 'la', 'el', 'l'}


def centre_words(s) -> frozenset:
    return frozenset(w for w in re.split(r"[^a-z0-9]+", fold(s)) if w and w not in _CENTRE_NOISE)
