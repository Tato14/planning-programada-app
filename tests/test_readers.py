"""Lectura del quadre i de les cobertures tal com arriben."""
import datetime as dt

import openpyxl
import pytest
from conftest import MON, book, centre, config, rad
from programada.config_io import load_config
from programada.coverage_io import load_coverage, month_weeks, weekly_blocks
from programada.model import AVIS, ERROR, ESTUDIS
from programada.normalize import parse_capacity, parse_complexity, parse_franja, parse_modalities, parse_organs, parse_specs


@pytest.mark.parametrize('text, codes', [
    ('NRL/BDY', ['N', 'B']), ('MSQ', ['SMS']), ('Osteo', ['SMS']), ('SME', ['SMS']), ('MSK', ['SMS']), ('Body', ['B']), ('BODY/cardio', ['B', 'C']),
    ('RM mama', ['MA']), ('Neuro/Mama', ['N', 'MA']), ('RM DE GENOLL SENSE CONTRAST', ['SMS']), ('RM columna lumbar', ['COL']), ('Pròstata', ['PR']),
    ('Miscel·lània', ['N', 'B', 'SMS']), ('sa', []), ('', [])])
def test_organs(text, codes):
    assert parse_organs(text)[0] == codes


@pytest.mark.parametrize('text, out', [
    ('TC 20-30; RM 10', [('TC', '', 20, 30), ('RM', '', 10, 10)]), ('50TC o RM', [('*', '', 50, 50)]), ('30-50', [('*', '', 30, 50)]),
    (48, [('*', '', 48, 48)]), ('TC 40; RM 10', [('TC', '', 40, 40), ('RM', '', 10, 10)]), (None, [])])
def test_capacitat(text, out):
    assert parse_capacity(text) == out


def test_altres_normalitzacions():
    assert parse_modalities('TC y RM') == ['TC', 'RM'] and parse_modalities('RMN') == ['RM'] and parse_modalities('TAC') == ['TC']
    assert parse_specs('B-N-SMS') == ['B', 'N', 'SMS']
    assert [parse_franja(x) for x in ('MATÍ', 'tarde', 'N', '15-21', 'Tot el dia')] == ['Matí', 'Tarda', 'Nit', 'Tarda', 'Tot el dia']
    assert [parse_complexity(x) for x in ('ALTA', 'baja', 'Alta/baixa', '')] == ['Alta', 'Baixa', 'Normal', '']


def test_mes_per_dilluns():
    assert month_weeks(dt.date(2027, 1, 1)) == [dt.date(2027, 1, d) for d in (4, 11, 18, 25)]
    assert len(month_weeks(dt.date(2027, 3, 1))) == 5
    every = [w for m in range(1, 13) for w in month_weeks(dt.date(2027, m, 1))]
    assert len(every) == len(set(every)) == 52


# ------------------------------------------------------------------ Quadre

SPANISH = {
    'Actividad fija IA': [['', 'Radiólogo', 'Sistem Organ', 'Modalidad', 'Estudios fijos semanales', 'Centro prioritario', '2ª Prioridad', 'Particularidad', 'Correo'],
                          ['', 'Alpha, Anna', 'N', 'RM', '30-50', 'Demo Nord', 'Demo Sud', '', 'a@exemple.org'],
                          ['', 'Beta, Bernat', 'B', 'TC y RM', 25, 'Demo Costa', '', '', 'b@exemple.org']],
    'Actividad extra IA': [['Activo', 'Radiólogo', 'B-N', 'Modalidad', 'Estudios media semanal', 'Estudios máximos semanal', 'Centro prioritario', '2ª Prioridad', 'Correo'],
                           ['SI', 'Bernat Beta', 'B', 'TC y RM', 20, 'TC 40; RM 10', 'Demo Sud', '', 'b@exemple.org'],
                           ['NO', 'Gamma, Carla', 'B', 'TC', 10, 20, 'Demo Sud', '', 'g@exemple.org'],
                           ['SI', 'Delta, David', 'SMS', 'RM-TC', 'RM 40', 'RM 60', 'Demo Nord', '', 'd@exemple.org'],
                           ['SI', 'Epsilon, Elena', '', '', '', '', '', '', '']],
    'Centros y premisas': [['', '', ''],
                           ['Centros', 'Por dónde entran petis', 'Tipo de programación', 'Protocolización previa', 'Radiólogos prioridad'],
                           ['Demo Nord', 'SAP', 'Programada fija', 'NO', 'FIJA Alpha _ ACI Delta'],
                           ['Demo Sud', 'SAP', 'Actividad extra', 'SI', 'ACI Beta, Gamma'],
                           ['Demo Costa', 'RIS', 'Actividad extra/Actividad fija', 'NO', 'FIJA Beta 25 _ ACI Gamma 10 cada semana'],
                           ['PREMISAS:'], ['Asignar primero la fija']]}


def test_quadre_de_td_sense_tocar():
    """El fitxer que ja manté Gestió TD, en castellà i amb les premisses en text."""
    c = load_config(book(SPANISH), 'quadre.xlsx')
    r = c.radiologists
    a, b = r['alphaanna'], r['betabernat']
    assert (a.fixed_min, a.fixed_max, a.fixed_centres) == (30, 50, ['demonord', 'demosud'])
    assert (b.in_fixed, b.in_extra, b.mean, b.max, b.mod_max) == (True, True, 20, 50, {'TC': 40, 'RM': 10})     # mateixa persona, dos quadres
    assert r['gammacarla'].extra_max == 0 and r['deltadavid'].mods == ['RM']
    assert set(c.centres) == {'demonord', 'demosud', 'democosta'}
    costa, sud = c.centres['democosta'], c.centres['demosud']
    assert (costa.unit, costa.only_roster, costa.fixed_roster, costa.extra_roster) == (ESTUDIS, True, ['betabernat'], ['gammacarla'])
    assert sud.protocol and sud.extra_roster == ['betabernat', 'gammacarla']
    assert any('Epsilon' in w.message and w.level == AVIS for w in c.warnings)


def test_quadre_catala_amb_regles(demo_cfg):
    c = demo_cfg
    assert [r.kind for r in c.rules] == ['Exclusiu', 'Ordre', 'Fix', 'Primer', 'Compta']
    assert c.rules[0].names == ['Omega'] and not c.rules[0].rads
    assert c.rules[1].rads == ['iotaignasi', 'betabernat']
    assert c.centres['demociutat'].rotate_weeks == 2 and c.centres['demosud'].notice_days == 3
    assert c.absent_fraction('alphaanna', dt.date(2027, 1, 18)) == 1 and c.absent_fraction('etaenric', dt.date(2027, 1, 11)) == pytest.approx(0.6)
    assert not [w for w in c.warnings if w.level in (AVIS, ERROR)]


def test_quadre_buit_es_un_error():
    assert any(w.level == ERROR for w in load_config(book({'Full': [['res']]})).warnings)


# ------------------------------------------------------------------ Cobertures

CFG = lambda: config([rad('Alpha', 'N/B/SMS', 'TC/RM', mean=50, centres=['nord'])], [centre('nord'), centre('costa', ESTUDIS)])
HEAD = ['Centre', 'Data', 'Modalitat', 'Franja', 'Sala', 'Òrgan o sistema', 'Exploracions', 'Observacions', 'Radiòleg fix']


def read(rows, name='Cobertura Nord gener.xlsx', cfg=None, **kw):
    return load_coverage([(book({'Hoja1': rows}).getvalue(), name)], cfg or CFG(), **kw)


def test_plantilla():
    cov = read([HEAD, ['Nord', dt.date(2027, 1, 5), 'RM', 'Tarda', 'RM1', 'Neuro', 12, '', 'Dra. Alpha']])
    r = cov.rows[0]
    assert (r.centre, r.date, r.week, r.mod, r.franja, r.specs, r.n, r.fixed) == ('nord', dt.date(2027, 1, 5), MON, 'RM', 'Tarda', ['N'], 12, 'alpha')


def test_columnes_canviades_titol_i_centre_nomes_a_dalt():
    cov = read([['COBERTURA GENER'], [], ['Data', 'Equip', 'Torn', 'Modalitat', 'Òrgan', 'Nº exploracions', 'Centre'],
                [dt.date(2027, 1, 4), 'RM1', 'MATÍ', 'RMN', 'NRL', 8, 'Hospital Nord'], [dt.date(2027, 1, 5), 'TAC', 'tarda', 'TAC', 'BDY', 9, None]])
    assert [(r.centre, r.mod, r.specs, r.n) for r in cov.rows] == [('nord', 'RM', ['N'], 8), ('nord', 'TC', ['B'], 9)]


def test_any_mal_escrit_i_cobertura_que_passa_d_any():
    dates = [dt.date(2026, 12, 21), dt.date(2026, 12, 28), dt.date(2020, 12, 29), dt.date(2027, 1, 4), dt.date(2026, 1, 11)]
    cov = read([HEAD] + [['Nord', d, 'RM', 'Tarda', f'RM{i}', 'Neuro', 8] for i, d in enumerate(dates)])
    assert [r.date for r in cov.rows] == [dates[0], dates[1], dt.date(2026, 12, 29), dates[3], dt.date(2027, 1, 11)]
    assert sum('corregit' in w.message for w in cov.warnings) == 2


@pytest.mark.parametrize('today, month', [(dt.date(2026, 12, 28), dt.date(2027, 1, 1)), (dt.date(2027, 1, 20), dt.date(2027, 1, 1)), (dt.date(2027, 11, 30), dt.date(2028, 1, 1))])
def test_gener_sense_any(today, month):
    """A finals de desembre, 'gener' és el de l'any que ve."""
    cov = read([['Centre', 'Data', 'Modalitat', 'Òrgan', 'Exploracions'], ['Costa', 'gener', 'TC', 'Body', 100]], 'Cobertura Costa gener.xlsx', near=today)
    assert cov.rows[0].month == month


def test_gener_sense_any_segueix_els_altres_fitxers():
    a = book({'Hoja1': [HEAD, ['Nord', dt.date(2027, 1, 5), 'RM', 'Tarda', 'RM1', 'Neuro', 12]]}).getvalue()
    b = book({'Hoja1': [['Centre', 'Data', 'Modalitat', 'Òrgan', 'Exploracions'], ['Costa', 'gener', 'TC', 'Body', 100]]}).getvalue()
    cov = load_coverage([(a, 'nord.xlsx'), (b, 'costa gener.xlsx')], CFG(), near=dt.date(2025, 6, 1))
    assert cov.weeks() == month_weeks(dt.date(2027, 1, 1))


def test_setmanes_escrites_a_ma():
    head = ['', 'Centre', 'Data', 'Modalitat', 'Franja', 'Sala', 'Activitat', 'Exploracions', 'Observacions']
    cov = read([head, ['Setmana 11 al 17 gener', 'Nord', 'Dimarts', 'TC', 'MATÍ', 'TAC 1', 'TC SME', 13, '(18 PACIENTS)'], ['', '', 'Dijous', 'TC', 'MATÍ', 'TAC 1', 'TC Body', 20],
                [], ['Setmana 18 al 24 gener', '', 'Dilluns', 'TC', 'MATÍ', 'TAC 1', 'TC Body', 20]], near=dt.date(2026, 12, 28))
    assert [r.date for r in cov.rows] == [dt.date(2027, 1, 12), dt.date(2027, 1, 14), dt.date(2027, 1, 18)]
    assert cov.rows[0].specs == ['SMS'] and cov.rows[0].patients == 18


def test_dos_dies_i_fila_repetida():
    row = ['Nord', dt.date(2027, 1, 7), 'RM', 'Tarda', 'RM1', 'Neuro', 20]
    cov = read([HEAD, ['Nord', '9 i 10/01/2027', 'RM', '', 'RM2', 'Neuro', 30], row, row])
    assert (cov.rows[0].date, cov.rows[0].date_end) == (dt.date(2027, 1, 9), dt.date(2027, 1, 10))
    assert len(cov.rows) == 2 and any('repetida' in w.message for w in cov.warnings)


def test_notes_sota_la_taula_no_creen_centres():
    cfg = CFG()
    read([HEAD, ['Nord', dt.date(2027, 1, 7), 'RM', 'Tarda', 'RM1', 'Neuro', 20], [], ['TAC1 DISSABTE (de 08 a 20 h)'], ['Dia', 'Informa'], ['Observació llarga']], cfg=cfg)
    assert set(cfg.centres) == {'nord', 'costa'}


def test_centre_nou_avisa():
    cfg = CFG()
    cov = read([HEAD, ['Hospital Ponent', dt.date(2027, 1, 7), 'RM', 'Tarda', 'RM1', 'Neuro', 20]], cfg=cfg)
    assert cov.rows[0].centre == 'hospitalponent' and any('Ponent' in w.message and w.level == AVIS for w in cov.warnings)


def test_volum_del_mes_repartit():
    cov = read([['Centre', 'Data', 'Modalitat', 'Òrgan', 'Exploracions'], ['Costa', 'gener', 'TC', 'Body', 102]], 'Cobertura Costa gener.xlsx', near=MON)
    cfg = CFG()
    blocks = weekly_blocks(cov, cfg, month_weeks(MON))
    assert [b.n for b in blocks] == [26, 26, 25, 25] and all(b.divisible and b.estimated_week for b in blocks)


def test_extraccio_del_sap_no_llegeix_el_pacient():
    rows = [['Pacient', 'Data', 'Sala tractament (descr)', 'Denomin.prestació']]
    rows += [[f'SECRET-{i}', dt.date(2027, 1, 5), 'COSTA', 'RM DE GENOLL'] for i in range(9)] + [['SECRET-X', dt.date(2027, 1, 12), 'COSTA', 'RM CRANI']]
    cov = read(rows, 'extraccio.xlsx')
    assert [(r.centre, r.week, r.specs, r.n) for r in cov.rows] == [('costa', MON, ['SMS'], 9), ('costa', dt.date(2027, 1, 11), ['N'], 1)]
    assert 'SECRET' not in repr(cov) and any('pacient' in w.message for w in cov.warnings)


def test_fitxers_que_no_son_cobertures():
    cov = load_coverage([(b'no soc un excel', 'x.xlsx'), (book({'Full': [['Hola'], ['Adeu', 1, 2, 3]]}).getvalue(), 'y.xlsx')], CFG())
    assert [w.level for w in cov.warnings] == [ERROR, ERROR] and not cov.rows


def test_demo_llegida(demo_cov):
    assert len(demo_cov.files) == 6 and demo_cov.weeks() == [dt.date(2027, 1, d) for d in (4, 11, 18, 25)]
    messages = ' '.join(w.message for w in demo_cov.warnings)
    assert all(x in messages for x in ('Any 2026 corregit', 'Fila repetida', 'total del mes', 'identificadors de pacient'))


def test_noms():
    cfg = config([rad('Sigma', 'N'), rad('Kappa Sigma', 'B'), rad('Pi', 'SMS'), rad('Epsilon', 'N')], [centre('nord')])
    find = lambda t: getattr(cfg.names.find(t)[0], 'key', None)
    assert [find(t) for t in ('Dra. Sigma', 'Kappa', 'Dr. Pi', 'E. Epsilon', 'EPSILON', 'Epsilonn', 'Ena Epsilon', 'Ningú')] == \
        ['sigma', 'kappa sigma', 'pi', 'epsilon', 'epsilon', 'epsilon', 'epsilon', None]


def test_plantilles_es_llegeixen():
    import io
    from programada.templates import config_workbook, coverage_workbook
    for wb in (config_workbook(), coverage_workbook()):
        buf = io.BytesIO()
        wb.save(buf)
        assert openpyxl.load_workbook(buf)
    buf = io.BytesIO()
    coverage_workbook([['Nord', dt.date(2027, 1, 5), 'Tarda', 'RM1', 'RM', 'Neuro', 12, 'Alta', '', '']]).save(buf)
    cov = load_coverage([(buf.getvalue(), 'nord.xlsx')], CFG())
    assert [(r.n, r.complexity) for r in cov.rows] == [(12, 'Alta')]
