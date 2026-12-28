"""Joc de dades fictici: un quadre de TD, cinc cobertures i una extracció del SAP.

Cap nom, centre ni xifra és real. Les cobertures imiten com arriben: una fa servir la plantilla i
les altres tenen columnes canviades, abreviatures, setmanes escrites a mà, un any mal posat, una
fila repetida o només el total del mes."""
from __future__ import annotations

import datetime as dt
import io
import random

import openpyxl

from .templates import config_workbook, coverage_workbook

MONTH = dt.date(2027, 1, 1)
WEEKS = [dt.date(2027, 1, 4) + dt.timedelta(days=7 * i) for i in range(4)]
MAIL = '@exemple.org'


def _fixed(name, mail, spec, mod, n, centres, notes=''):
    return [name, mail + MAIL, spec, mod, n] + (centres + [''] * 4)[:4] + [notes]


def _extra(name, mail, spec, mod, mean, top, centres, notes='', active='Sí'):
    return [active, name, mail + MAIL, spec, mod, mean, top] + (centres + [''] * 6)[:6] + [notes]


N, S, C, R, P, M = 'Demo Nord', 'Demo Sud', 'Demo Ciutat', 'Demo Costa', 'Demo Plataforma', 'Demo RM3'
CONFIG = {
    'fixed': [
        _fixed('Alpha, Anna', 'anna.alpha', 'N', 'RM', '30-48', [N, C]),
        _fixed('Beta, Bernat', 'bernat.beta', 'B-N-SMS', 'TC-RM', 50, [N, C], 'Agendes miscel·lànies.'),
        _fixed('Gamma, Carla', 'carla.gamma', 'B', 'TC', 25, [R, N]),
        _fixed('Delta, David', 'david.delta', 'SMS', 'RM', 30, [M, C]),
    ],
    'extra': [
        _extra('Beta, Bernat', 'bernat.beta', 'B-N-SMS', 'TC-RM', 40, 80, [S]),
        _extra('Gamma, Carla', 'carla.gamma', 'B', 'TC', 20, 45, [S, P]),
        _extra('Epsilon, Elena', 'elena.epsilon', 'N', 'TC-RM', 'TC 20; RM 20', 'TC 40; RM 40', [C, N]),
        _extra('Zeta, Zoe', 'zoe.zeta', 'N', 'RM', 30, 50, [C]),
        _extra('Eta, Enric', 'enric.eta', 'SMS', 'RM', 30, 60, [C, M]),
        _extra('Theta, Teresa', 'teresa.theta', 'B', 'TC', 10, 15, [R]),
        _extra('Iota, Ignasi', 'ignasi.iota', 'B-Pròstata', 'TC-RM', 'TC 25; RM 10', 'TC 50; RM 30', [P, S]),
        _extra('Kappa, Clara', 'clara.kappa', 'B-SMS', 'TC-RM', 20, 35, [S, C]),
        _extra('Lambda, Laura', 'laura.lambda', 'N', 'TC-RM', 60, 100, [C, N]),
        _extra('Omicron, Oriol', 'oriol.omicron', 'B', 'TC', 30, 50, [R, S, P]),
        _extra('Pi, Pilar', 'pilar.pi', 'SMS', 'TC-RM', '15-25', 40, [S, M]),
        _extra('Rho, Roger', 'roger.rho', 'N', 'RM', 8, 12, [C], 'Màxim més petit que les agendes del seu centre.'),
        _extra('Sigma, Sílvia', 'silvia.sigma', 'SMS', 'RM', 15, 25, [M, C]),
        _extra('Tau, Toni', 'toni.tau', 'N', 'TC-RM', 20, 40, [C], 'De permís.', 'No'),
        _extra('Ypsilon, Íngrid', 'ingrid.ypsilon', 'B', 'TC', 20, 40, [P, R]),
    ],
    'centres': [
        [N, 'Hospital Demo Nord', 'SAP', 'Agendes', 'Fixa i extra', 'No', '', '', '', '', '', '', 'Beta; Alpha', 'Lambda; Epsilon', 'Agendes miscel·lànies: Beta principal.'],
        [S, 'Hospital Demo Sud', 'SAP', 'Agendes', 'Extra', 'Sí', 3, '', '', '', 'TC', '', '', 'Beta; Kappa; Pi; Gamma; Iota; Omicron', 'Avisar tres dies abans per protocol·litzar.'],
        [C, 'CAP Demo Ciutat', 'SAP', 'Agendes', 'Extra', 'No', '', '', 2, '', '', '', '', 'Lambda; Epsilon; Zeta; Eta; Kappa; Rho; Sigma; Tau', "Les agendes s'intercanvien cada 15 dies."],
        [R, '', 'RIS', 'Exploracions', 'Fixa i extra', 'No', '', 'Sí', '', '', 'TC', 'Body', 'Gamma', 'Theta; Omicron; Ypsilon', 'Només els que tenen accés al RIS.'],
        [P, 'Plataforma', 'Plataforma', 'Exploracions', 'Extra', 'No', '', '', '', '', '', 'Body', '', 'Iota; Ypsilon; Omicron', ''],
        [M, 'RM3 virtual', 'SAP', 'Exploracions', 'Fixa i extra', 'No', '', '', '', '', 'RM', '', 'Delta', 'Eta; Pi; Sigma', 'Extracció del SAP, amb entrades gairebé diàries.'],
    ],
    'rules': [
        ['Exclusiu', '', 'RM', 'Cardio', '', '', '', 'Omega', '', 'RM cardio: només Omega, que no té fila al quadre.'],
        ['Ordre', P, 'RM', '', '', '', '', 'Iota; Beta', '', 'RM de la plataforma: opció 1 Iota, opció 2 Beta.'],
        ['Fix', N, 'RM', 'Neuro', '', 'Tarda', '', 'Alpha', '', 'Les agendes de neuro de la tarda són sempre d’Alpha.'],
        ['Primer', R, 'TC', '', '', '', '', 'Theta', '', "Fa extra cada setmana: se li assigna en primer lloc."],
        ['Compta', N, 'RM', 'Neuro', 'RM1', '', 'Dimarts', 'Alpha', 12, "L'agenda de dimarts compta com a 12 estudis."],
    ],
    'absences': [
        ['Alpha, Anna', 'V', dt.date(2027, 1, 18), dt.date(2027, 1, 24), ''],
        ['Eta, Enric', 'C', dt.date(2027, 1, 13), dt.date(2027, 1, 15), 'Congrés'],
        ['Lambda, Laura', 'V', dt.date(2027, 1, 25), dt.date(2027, 1, 27), ''],
    ],
    'params': {'reply_to': 'gestio.td' + MAIL, 'signature': 'Gestió de Telediagnòstic (demo)'},
}


def _bytes(wb) -> bytes:
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _loose(headers: list, rows: list, title: str = '', first: int = 1) -> bytes:
    """Un full sense plantilla, tal com l'escriuria un centre."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Hoja1'
    if title:
        ws.cell(1, 2, title)
    for j, h in enumerate(headers, start=1):
        ws.cell(first, j, h)
    for i, r in enumerate(rows, start=first + 1):
        for j, v in enumerate(r, start=1):
            if v not in ('', None):
                c = ws.cell(i, j, v)
                if isinstance(v, dt.date):
                    c.number_format = 'dd/mm/yyyy'
    return _bytes(wb)


def _north() -> bytes:
    rows = []
    for i, w in enumerate(WEEKS):
        d = lambda k: w + dt.timedelta(days=k)
        rows += [
            [N, d(0), 'Tarda', 'RM1', 'RM', 'Neuro', 9 + i % 2, 'Normal', '', ''],
            [N, d(1), 'Tarda', 'RM1', 'RM', 'Neuro', 8, 'Normal', '', ''],
            [N, d(1), 'Nit', 'RM2', 'RM', 'Neuro/Múscul', 14, 'Alta', '', ''],
            [N, d(2), 'Matí', 'TC1', 'TC', 'Neuro/Body', 18 - i, 'Normal', '', ''],
            [N, d(3), 'Tarda', 'RM2', 'RM', 'Neuro', 10, 'Normal', '', ''],
            [N, d(4), 'Tarda', 'TC1', 'TC', 'Neuro/Body', 16, 'Baixa', '', ''],
        ]
        if i % 2 == 0:
            rows.append([N, d(5), 'Tot el dia', 'RM1', 'RM', 'Body/Cardio', 12, 'Alta', '', ''])
        if i == 1:
            rows.append([N, d(4), 'Tarda', 'RM2', 'RM', 'Mama', 6, 'Normal', '', ''])
        if i == 3:
            rows.append([N, d(5), 'Matí', 'RM1', 'RM', 'Cardio', 5, 'Alta', '', ''])
    return _bytes(coverage_workbook(rows))


def _south() -> bytes:
    """Setmanes escrites en una columna a part, dies sense data i l'òrgan a la columna d'activitat."""
    head = ['', 'Centre', 'Data', 'Modalitat', 'Franja', 'Sala', 'Activitat', 'Exploracions', 'Observacions']
    label = {0: 'Setmana 4 al 10 gener', 1: 'Setmana 11 al 17 gener', 2: 'Setmana 18 al 24 gener', 3: 'Setmana 25 al 31 gener'}
    rows = []
    for i, _ in enumerate(WEEKS):
        rows += [
            [label[i], 'IDI Demo Sud', 'Dimarts', 'TC', 'MATÍ', 'TAC 2', 'TC Body', 26, '(16 PACIENTS)'],
            ['', '', 'Dimecres', 'TC', 'MATÍ', 'TAC 1', 'TC SME', 13, ''],
            ['', '', 'Dijous', 'TC', 'TARDA', 'TAC 1', 'TC BODY', 24 if i % 2 else 28, '(15 PACIENTS)'],
            []]
    return _loose(head, rows)


def _city() -> bytes:
    """Títol a dalt, centre només a la primera fila, abreviatures, un any mal escrit, una fila repetida
    i una agenda de dos dies."""
    head = ['Centre', 'Data', 'Equip', 'Modalitat', 'Torn', 'Òrgan', 'Nº exploracions', 'Complexitat', 'Observacions']
    rows = []
    for i, w in enumerate(WEEKS):
        d = lambda k: w + dt.timedelta(days=k)
        rows += [
            ['Demo Ciutat' if i == 0 else '', d(0), 'RM1', 'RMN', 'Matí', 'NRL', 8, '', ''],
            ['', d(0), 'RM1', 'RMN', 'Tarda', 'NRL', 20, '', ''],
            ['', d(1).replace(year=2026) if i == 1 else d(1), 'TAC', 'TAC', 'Tarda', 'NRL', 22, '', ''],
            ['', d(2), 'TAC', 'TAC', 'Matí', 'BDY', 7, '', ''],
            ['', d(2), 'RM2', 'RMN', 'Tarda', 'NRL', 20, '', ''],
            ['', d(3), 'RM1', 'RMN', 'Tarda', 'MSQ', 20, '', ''],
            ['', d(4), 'RM1', 'RMN', 'Tarda', 'NRL', 20, '', ''],
            ['', d(4), 'RM2', 'RMN', 'Tarda', 'Osteo', 21, '', ''],
        ]
        if i == 0:
            rows.append(['', d(3), 'RM1', 'RMN', 'Tarda', 'MSQ', 20, '', ''])      # repetida
        if i == 2:
            rows.append(['', f"{d(5).day} i {d(6):%d/%m/%Y}", 'RM2', 'RMN', '', 'NRL', 30, '', 'Agenda de cap de setmana'])
        else:
            rows.append(['', d(5), 'RM2', 'RMN', 'Tot el dia', 'MSQ', 28, '', ''])
    return _loose(head, rows, 'COBERTURA GENER 2027', 3)


def _totals(centre: str, rows: list) -> bytes:
    return _loose(['Centre', 'Data', 'Modalitat', 'Òrgan o sistema', 'Exploracions'], [[centre, 'gener'] + r for r in rows])


def _sap() -> bytes:
    """Extracció del SAP: una fila per estudi, amb un identificador de pacient que l'eina no llegeix."""
    rnd = random.Random(3)
    kinds = ['RM DE GENOLL SENSE CONTRAST', "RM D'ESPATLLA SENSE CONTRAST", 'RM DE COLUMNA LUMBAR', 'RM DE MALUC', 'RM DE TURMELL']
    rows, k = [], 1
    for w, total in zip(WEEKS, (46, 38, 52, 41)):
        for _ in range(total):
            rows.append([f"FICTICI-{k:04d}", w + dt.timedelta(days=rnd.choice([0, 0, 1, 1, 2, 3, 3, 4, 5])), 'DEMO RM3', rnd.choice(kinds)])
            k += 1
    rows.sort(key=lambda r: r[1])
    return _loose(['Pacient', 'Data', 'Sala tractament (descr)', 'Denomin.prestació'], rows)


def demo_config() -> tuple:
    return 'DEMO_Quadre_TD.xlsx', _bytes(config_workbook(CONFIG))


def demo_coverages() -> list:
    """[(bytes, nom)], com les demana load_coverage."""
    return [(_north(), 'DEMO_Cobertura_Nord_gener.xlsx'), (_south(), 'DEMO_Cobertura_Sud_gener.xlsx'),
            (_city(), 'DEMO_Cobertura_Ciutat_gener.xlsx'), (_totals(R, [['TC', 'Body', 236]]), 'DEMO_Cobertura_Costa_gener.xlsx'),
            (_totals(P, [['TC', 'Body', 84], ['RM', 'Body', 26], ['RM', 'Pròstata', 9]]), 'DEMO_Cobertura_Plataforma_gener.xlsx'),
            (_sap(), 'DEMO_Extraccio_RM3_gener.xlsx')]
