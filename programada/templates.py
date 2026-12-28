"""Les dues plantilles: el quadre de Gestió TD i la cobertura que omple cada centre.

El quadre té les mateixes columnes que ja fa servir Gestió TD per a l'activitat fixa i l'extra; les
premisses que abans eren text (rodes, protocol·lització, opcions 1-2-3, cardio...) passen a files de
les pestanyes Centres i Regles. Les dues plantilles porten desplegables per evitar els errors que
s'han vist a les cobertures reals."""
from __future__ import annotations

import datetime as dt

import openpyxl
from openpyxl.styles import Alignment, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from .config_io import _PARAM_LABELS
from .model import RULE_KINDS, Params
from .writer import Font, HEAD, HEAD_FONT, NOTE, TITLE, align

CENTRE_COLS = ['Centre prioritari'] + [f'{i}a prioritat' for i in range(2, 7)]
FIXED = ['Radiòleg', 'Correu', 'Sistema/òrgan', 'Modalitat', 'Estudis fixos setmanals'] + CENTRE_COLS[:4] + ['Observacions']
EXTRA = ['Actiu', 'Radiòleg', 'Correu', 'Sistema/òrgan', 'Modalitat', 'Estudis mitjana setmanal', 'Estudis màxims setmanals'] + CENTRE_COLS + ['Observacions']
CENTRES = ['Centre', 'Altres noms', 'Entrada', "S'assigna per", 'Tipus de programació', 'Protocol·lització prèvia', "Dies d'avís", 'Només la roda',
           'Rotació (setmanes)', 'Compta per', 'Modalitat', 'Especialitat', 'Hi fan activitat fixa', 'Hi fan activitat extra', 'Observacions']
RULES = ['Tipus', 'Centre', 'Modalitat', 'Òrgan', 'Sala', 'Franja', 'Dia', 'Radiòlegs (en ordre)', 'Valor', 'Observacions']
ABSENCES = ['Radiòleg', 'Codi', 'Des de', 'Fins a', 'Observacions']
COVERAGE = ['Centre', 'Data', 'Franja', 'Sala', 'Modalitat', 'Òrgan o sistema', 'Exploracions', 'Complexitat', 'Observacions', 'Radiòleg fix']
PARAM_NOTES = {
    'margin': "Quan una agenda no hi cap del tot, es permet passar-se aquest percentatge en lloc de partir-la.",
    'min_chunk': 'A la plataforma, el RIS i RM3, cap lot més petit.',
    'weight_low': 'Multiplicador de càrrega. 1 = compta igual que qualsevol altra.',
    'weight_normal': '', 'weight_high': 'P. ex. 1,5 si una agenda complexa costa un 50% més.',
    'outside_roster': 'Només quan a la roda hi ha menys de quatre candidats. Surten marcats.',
    'fill_fixed': "Sí: si algú no omple els fixos als seus centres, el que fa en altres centres compta com a fixa fins al seu quadre. No: compta com a extra.",
    'time_limit_s': 'Per setmana. Normalment en calen menys.',
    'reply_to': 'On han de respondre els radiòlegs.', 'signature': ''}
GUIDE = [
    ('Activitat fixa', "Una fila per radiòleg amb quadre setmanal: quants estudis fixos fa i a quins centres, per ordre. Es pot posar un rang (30-50)."),
    ('Activitat extra', "Una fila per radiòleg: la mitjana i el màxim setmanals que pot assumir, i els centres per ordre de prioritat. Es poden separar per modalitat (TC 20; RM 10). Actiu = No el treu del repartiment."),
    ('Centres', "Per on entren les peticions, si s'assigna per agendes o per exploracions, si cal protocol·litzar abans, cada quant roten les agendes i qui hi fa activitat fixa i extra."),
    ('Regles', "Les excepcions, una per fila. Exclusiu: només aquests radiòlegs. Ordre: opció 1, 2, 3. Fix: sempre aquest radiòleg. Primer: rep l'extra abans que els altres, fins al nombre d'estudis de Valor (en blanc, la seva mitjana). Compta: l'agenda val N estudis (Valor) per a ell o ella."),
    ('Absències', "Un període per fila (V vacances, B baixa, C congrés, A absència, M mig dia). Redueixen la capacitat de la setmana en proporció."),
    ('Paràmetres', "Marge, lot mínim, pes de la complexitat i dades dels correus."),
]


def _sheet(wb, name: str, note: str, headers: list, rows: list, widths: dict, blank: int = 40):
    ws = wb.create_sheet(name)
    ws['A1'] = note
    ws['A1'].font = NOTE
    for j, h in enumerate(headers, start=1):
        c = ws.cell(3, j, h)
        c.fill, c.font, c.alignment = HEAD, HEAD_FONT, Alignment(wrap_text=True, vertical='center')
        ws.column_dimensions[get_column_letter(j)].width = widths.get(h, 14)
    ws.row_dimensions[3].height = 32
    for i, r in enumerate(rows, start=4):
        for j, v in enumerate(r, start=1):
            c = ws.cell(i, j, None if v == '' else v)
            c.font, c.alignment = Font(), align(v, len(str(v)) > 30)
            if isinstance(v, dt.date):
                c.number_format = 'dd/mm/yyyy'
    ws.freeze_panes = 'B4'
    return ws, 3 + len(rows) + blank


def _choices(ws, headers: list, header: str, last: int, values, strict: bool = True):
    """Desplegable en una columna: llista de valors o rang d'un altre full."""
    f = values if isinstance(values, str) else '"' + ','.join(values) + '"'
    dv = DataValidation(type='list', formula1=f, allow_blank=True, showErrorMessage=strict,
                        errorTitle=header, error='Tria un valor de la llista.')
    c = get_column_letter(headers.index(header) + 1)
    dv.add(f"{c}4:{c}{last}")
    ws.add_data_validation(dv)


YESNO, MODS = ('Sí', 'No'), ('TC', 'RM', 'TC-RM')
EXAMPLES = [
    ['Hospital Exemple', dt.date(2027, 1, 11), 'Tarda', 'RM1', 'RM', 'Neuro', 12, 'Normal', 'Una fila per agenda: sala i franja.', ''],
    ['Hospital Exemple', dt.date(2027, 1, 11), 'Nit', 'RM2', 'RM', 'Neuro/Múscul', 16, 'Normal', "Agenda miscel·lània: els òrgans, separats amb una barra.", ''],
    ['Hospital Exemple', dt.date(2027, 1, 13), 'Matí', 'TC1', 'TC', 'Body', 24, 'Alta', 'Complexitat alta: oncològics de control.', ''],
    ['Hospital Exemple', dt.date(2027, 1, 16), 'Tot el dia', 'RM1', 'RM', 'Body/Cardio', 14, 'Alta', 'Cap de setmana, un sol torn llarg.', ''],
    ['RIS Exemple', dt.date(2027, 1, 11), '', '', 'TC', 'Body', 60, 'Normal', 'Per volum: una fila per setmana, amb la data del dilluns.', ''],
]
ORGANS = ('Neuro', 'Body', 'Múscul', 'Cardio', 'Mama', 'Pròstata', 'Neuro/Body', 'Neuro/Múscul', 'Body/Múscul', 'Neuro/Body/Múscul', 'Body/Cardio')
SHIFTS = ('Matí', 'Tarda', 'Nit', 'Tot el dia')


def config_workbook(data: dict = None) -> openpyxl.Workbook:
    """Quadre de Gestió TD. data: {'fixed', 'extra', 'centres', 'rules', 'absences': files; 'params': {clau: valor}}."""
    data = data or {}
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Instruccions'
    ws['A1'] = "Quadre d'activitat programada de Telediagnòstic"
    ws['A1'].font = TITLE
    ws['A2'] = "S'omple un cop i es manté quan hi ha canvis. L'eina també llegeix les pestanyes «Actividad fija IA» i «Actividad extra IA» tal com les té ara Gestió TD."
    ws['A2'].font = NOTE
    for i, (a, b) in enumerate(GUIDE, start=4):
        ws.cell(i, 1, a).font = Font(bold=True)
        ws.cell(i, 2, b).font = Font()
        ws.cell(i, 1).alignment = ws.cell(i, 2).alignment = Alignment(wrap_text=True, vertical='top')
    ws.column_dimensions['A'].width, ws.column_dimensions['B'].width = 18, 110
    ws.sheet_view.showGridLines = False
    wide = {'Radiòleg': 28, 'Correu': 30, 'Sistema/òrgan': 14, 'Observacions': 50, 'Centre': 20, 'Altres noms': 24, 'Hi fan activitat fixa': 42,
            'Hi fan activitat extra': 48, 'Radiòlegs (en ordre)': 40, **{c: 17 for c in CENTRE_COLS}}
    names = "'Centres'!$A$4:$A$60"
    ws, last = _sheet(wb, 'Activitat fixa', "Estudis fixos de cada setmana i centres per ordre de prioritat.", FIXED, data.get('fixed', []), wide)
    _choices(ws, FIXED, 'Modalitat', last, MODS, strict=False)
    for c in CENTRE_COLS[:4]:
        _choices(ws, FIXED, c, last, names, strict=False)
    ws, last = _sheet(wb, 'Activitat extra', "Mitjana i màxim setmanals que cadascú pot assumir, a més de la fixa.", EXTRA, data.get('extra', []), wide)
    _choices(ws, EXTRA, 'Actiu', last, YESNO)
    _choices(ws, EXTRA, 'Modalitat', last, MODS, strict=False)
    for c in CENTRE_COLS:
        _choices(ws, EXTRA, c, last, names, strict=False)
    ws, last = _sheet(wb, 'Centres', "Una fila per centre. A les dues rodes, noms per ordre separats amb punt i coma.", CENTRES, data.get('centres', []), wide, 20)
    _choices(ws, CENTRES, 'Entrada', last, ('SAP', 'RIS', 'Plataforma'), strict=False)
    _choices(ws, CENTRES, "S'assigna per", last, ('Agendes', 'Exploracions'))
    _choices(ws, CENTRES, 'Tipus de programació', last, ('Fixa', 'Extra', 'Fixa i extra'))
    _choices(ws, CENTRES, 'Protocol·lització prèvia', last, YESNO)
    _choices(ws, CENTRES, 'Només la roda', last, YESNO)
    _choices(ws, CENTRES, 'Compta per', last, ('Exploracions', 'Pacients'))
    ws, last = _sheet(wb, 'Regles', "Les excepcions, una per fila. Una columna en blanc vol dir qualsevol.", RULES, data.get('rules', []), wide, 20)
    _choices(ws, RULES, 'Tipus', last, RULE_KINDS)
    _choices(ws, RULES, 'Centre', last, names, strict=False)
    _choices(ws, RULES, 'Modalitat', last, ('TC', 'RM'))
    _choices(ws, RULES, 'Òrgan', last, ORGANS[:6])
    _choices(ws, RULES, 'Franja', last, SHIFTS)
    _choices(ws, RULES, 'Dia', last, ('Dilluns', 'Dimarts', 'Dimecres', 'Dijous', 'Divendres', 'Dissabte', 'Diumenge', 'Cap de setmana'))
    ws, last = _sheet(wb, 'Absències', "Un període per fila.", ABSENCES, data.get('absences', []), wide)
    _choices(ws, ABSENCES, 'Codi', last, ('V', 'B', 'C', 'A', 'M'))
    base, given = Params(), data.get('params', {})
    rows = []
    for k, label in _PARAM_LABELS.items():
        v = given.get(k, getattr(base, k))
        rows.append([label, round(v * 100) if k == 'margin' else ('Sí' if v else 'No') if isinstance(v, bool) else v, PARAM_NOTES[k]])
    _sheet(wb, 'Paràmetres', "Es poden canviar a l'app per a una prova concreta.", ['Paràmetre', 'Valor', 'Notes'], rows,
           {'Paràmetre': 46, 'Valor': 34, 'Notes': 90}, 0)
    return wb


def coverage_workbook(rows: list = None, title: str = '') -> openpyxl.Workbook:
    """Plantilla comuna de cobertura: una fila per agenda."""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    note = title or "Una fila per agenda. Si el centre va per volum (plataforma, RIS), una fila per setmana o per mes, amb la data del dilluns o el nom del mes."
    ws, last = _sheet(wb, 'Cobertura', note, COVERAGE, rows or [],
                      {'Centre': 20, 'Data': 13, 'Sala': 14, 'Òrgan o sistema': 20, 'Exploracions': 13, 'Observacions': 44, 'Radiòleg fix': 26}, 300)
    _choices(ws, COVERAGE, 'Franja', last, SHIFTS)
    _choices(ws, COVERAGE, 'Modalitat', last, ('TC', 'RM'))
    _choices(ws, COVERAGE, 'Òrgan o sistema', last, ORGANS, strict=False)
    _choices(ws, COVERAGE, 'Complexitat', last, ('Baixa', 'Normal', 'Alta'))
    n = DataValidation(type='whole', operator='between', formula1='1', formula2='500', allow_blank=True, errorTitle='Exploracions',
                       error="Només el nombre d'exploracions. Els comentaris, a Observacions.")
    c = get_column_letter(COVERAGE.index('Exploracions') + 1)
    n.add(f"{c}4:{c}{last}")
    ws.add_data_validation(n)
    td = get_column_letter(COVERAGE.index('Radiòleg fix') + 1)
    ws[f"{td}3"].fill = PatternFill('solid', fgColor='BF8F00')
    ws[f"{td}2"] = 'Només Gestió TD'
    ws[f"{td}2"].font = NOTE
    for r in range(4, last + 1):
        ws.cell(r, 2).number_format = 'dd/mm/yyyy'
    _sheet(wb, 'Exemple', "Com s'omple. Aquest full no es llegeix.", COVERAGE, EXAMPLES,
           {'Centre': 20, 'Data': 13, 'Sala': 14, 'Òrgan o sistema': 20, 'Exploracions': 13, 'Observacions': 60, 'Radiòleg fix': 26})
    return wb
