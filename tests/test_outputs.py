"""Excel, correus, línia d'ordres, app i protecció de dades."""
import email
import io
import re
import subprocess
import zipfile
from email import policy
from pathlib import Path

import openpyxl
import pytest
from conftest import MON, ROOT, WEEK, agenda, centre, config, plan_of, rad, volume
from programada.cli import main
from programada.emails import build_zip, messages
from programada.model import ESTUDIS
from programada.proposal import EDITABLE, HEADERS, decide, proposal_rows
from programada.validator import check
from programada.writer import write_plan


@pytest.fixture(scope='module')
def wb(demo_plan, demo_cov, tmp_path_factory):
    path = tmp_path_factory.mktemp('x') / 'demo.xlsx'
    write_plan(demo_plan, path, check(demo_plan), demo_cov.files)
    return openpyxl.load_workbook(path)


def test_pestanyes_i_taules(wb):
    names = wb.sheetnames
    assert names[:3] == ['Resum', 'Proposta', 'Per radiòleg'] and names[-5:] == ['Pendents', 'Avisos', 'Paràmetres i regles', 'Històric', 'Llistes']
    assert {'Demo Nord', 'Demo Ciutat', 'Demo Sud', 'Demo Costa', 'Demo Plataforma', 'Demo RM3'} <= set(names)
    tables = {t for ws in wb for t in ws.tables}
    assert {'tProposta', 'tRadiolegs', 'tPendents', 'tAvisos', 'tCentres', 'tSetmanes', 'tHistoric'} <= tables
    ws = wb['Proposta']
    assert [c.value for c in ws[1]] == HEADERS
    assert {ws.cell(1, HEADERS.index(h) + 1).fill.fgColor.rgb for h in EDITABLE} == {'00BF8F00'}
    assert len(ws.data_validations.dataValidation) == 3 and wb['Llistes'].sheet_state == 'hidden'


def test_calendari_amb_el_format_de_td(wb, demo_plan):
    """Setmanes, màquina i franja, amb el radiòleg a cada casella."""
    ws = wb['Demo Nord']
    col_a = [ws.cell(r, 1).value for r in range(1, 12)]
    assert col_a[0].startswith('PLANNING TD · DEMO NORD · GENER 2027') and col_a[3:8] == ['SETMANA', 'MÀQUINA', 'MATÍ', 'TARDA', 'NIT']
    assert ws['B3'].value == 'DILLUNS' and ws['B4'].value.date() == MON and ws['B4'].fill.fgColor.rgb == '00FFC000'
    text = '\n'.join(str(c.value) for row in ws.iter_rows() for c in row if c.value)
    mine = [a for a in demo_plan.assignments if demo_plan.block(a.block_id).centre == 'demonord']
    assert sum(text.count(f"{n}\n") for n in {a.name.split(',')[0] for a in mine}) == len(mine) and 'PENDENT' in text


def test_noms_de_pestanya_llargs_o_repetits(tmp_path):
    long = 'Centre amb un nom llarguíssim que no hi cap: 1/2'
    a, b = centre('a'), centre('b')
    a.name = b.name = long
    p = plan_of(config([rad('Alpha', mean=90, centres=['a', 'b'])], [a, b]), [agenda('a', 0, 5), agenda('b', 0, 5)])
    for x in p.blocks:
        x.centre_name = long
    write_plan(p, tmp_path / 'x.xlsx')
    assert len([n for n in openpyxl.load_workbook(tmp_path / 'x.xlsx').sheetnames if n.startswith('Centre amb')]) == 2


def test_correus():
    cfg = config([rad('Alpha', 'N/B', 'TC/RM', fixed=30, fixed_centres=['nord', 'costa'], mean=20, top=40, centres=['costa', 'sud'])],
                 [centre('nord', entry='SAP'), centre('costa', ESTUDIS, entry='RIS'), centre('sud', protocol=True, notice_days=3, entry='Plataforma')],
                 reply_to='td@exemple.org')
    p = plan_of(cfg, [agenda('nord', 0, 20), volume('costa', 18), agenda('sud', 1, 10)])
    p = decide(p, proposal_rows(p))
    m, = messages(p)
    fixed, extra = m.text.split('Activitat extra')
    assert 'Dl 04/01 · Tarda · Nord · RM1 · RM Neuro · 20 estudis · al SAP del centre' in fixed
    assert 'Durant la setmana · Costa · TC Body · 10 estudis · al RIS' in fixed and '· a la plataforma de TD' in extra
    assert 'Costa · TC Body · 8 estudis' in extra and 'Sud' in extra and 'cal protocol·litzar' in m.text and "Total: 48 estudis, 18 d'extra." in m.text
    with zipfile.ZipFile(io.BytesIO(build_zip(p))) as z:
        assert sorted(z.namelist()) == ['Correus.xlsx', 'LLEGEIX-ME.txt', 'alpha_ana.eml']
        msg = email.message_from_bytes(z.read('alpha_ana.eml'), policy=policy.default)
        assert (msg['To'], msg['Reply-To'], msg['X-Unsent']) == ('alpha@exemple.org', 'td@exemple.org', '1')
        assert msg.get_body(('plain',)).get_content().strip() == m.text.strip()
        ws = openpyxl.load_workbook(io.BytesIO(z.read('Correus.xlsx'))).active
        assert ws['A2'].value == 'Alpha, Ana' and 'tCorreus' in ws.tables


def test_linia_d_ordres(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    from programada.demo import demo_config, demo_coverages
    name, data = demo_config()
    Path(name).write_bytes(data)
    files = []
    for raw, n in demo_coverages():
        Path(n).write_bytes(raw)
        files.append(n)
    assert main(['proposa', '--quadre', name, '--cobertures', *files, '--setmanes', '2027-01-06', '-o', 'p1.xlsx']) == 0
    assert '04/01-10/01' in capsys.readouterr().out
    assert main(['valida', '--quadre', name, '--proposta', 'p1.xlsx', '-o', 'a1.xlsx', '--correus', 'c1.zip']) == 0
    assert zipfile.is_zipfile('c1.zip')
    assert main(['proposa', '--quadre', name, '--cobertures', *files, '--setmanes', '2027-01-11', '--anterior', 'a1.xlsx', '-o', 'p2.xlsx']) == 0
    assert openpyxl.load_workbook('p2.xlsx')['Històric']['A4'].value.date() == MON
    assert main(['plantilles', '-o', 'pl']) == 0 and len(list(Path('pl').iterdir())) == 2
    assert main(['proposa', '--quadre', name, '--cobertures', *files, '--setmanes', '2030-01-07']) == 2


# ------------------------------------------------------------------ App

def test_app_demo_de_cap_a_peus(demo_plan):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / 'streamlit_app.py'), default_timeout=120).run()
    assert not at.exception
    at.button[0].click().run()                              # Carregar la demo
    assert not at.exception
    at.multiselect[0].set_value([MON]).run()
    next(b for b in at.button if b.label.startswith('Proposar')).click().run()
    assert not at.exception
    assert [at.metric[0].value, at.metric[2].value] == [str(sum(b.n for b in demo_plan.blocks if b.week == MON)), '0']
    next(b for b in at.button if b.label.startswith('Validar')).click().run()
    assert not at.exception and any('Assignació validada' in s.value for s in at.success)
    at.radio[0].set_value(at.radio[0].options[1]).run()
    assert not at.exception


def test_app_amb_contrasenya(monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv('APP_PASSWORD', 'fictícia')
    at = AppTest.from_file(str(ROOT / 'streamlit_app.py'), default_timeout=60).run()
    assert len(at.text_input) == 1 and not at.button
    at.text_input[0].set_value('una altra').run()
    assert at.error and not at.button
    at.text_input[0].set_value('fictícia').run()
    assert at.button


# ------------------------------------------------------------------ Protecció de dades

def test_cap_dada_real_al_repositori():
    """Només es versionen les plantilles i la demo, i enlloc hi ha adreces que no siguin d'exemple."""
    files = subprocess.run(['git', 'ls-files', '-co', '--exclude-standard'], cwd=ROOT, capture_output=True, text=True).stdout.split('\n')
    files = [f for f in files if f and (ROOT / f).exists()]
    if not files:
        pytest.skip('no és un repositori git')
    data = [f for f in files if re.search(r'\.(xlsx?|csv|eml|zip|msg|docx?|pdf)$', f, re.I)]
    assert all(re.match(r'plantilles/Plantilla_\w+\.xlsx$|demo/DEMO_\w+\.xlsx$', f) for f in data), data
    mail = re.compile(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+')
    for f in files:
        if f in data:
            book_ = openpyxl.load_workbook(ROOT / f)
            text = '\n'.join(str(c.value) for ws in book_ for row in ws.iter_rows() for c in row if c.value is not None)
        else:
            text = (ROOT / f).read_text(encoding='utf-8', errors='ignore')
        assert not [m for m in mail.findall(text) if not m.endswith(('exemple.org', 'example.org'))], f


def test_l_identificador_de_pacient_no_surt_enlloc(wb, demo_cov, demo_plan):
    assert 'FICTICI' not in repr(demo_cov) + repr(demo_plan.blocks)
    assert not any('FICTICI' in str(c.value) for ws in wb for row in ws.iter_rows() for c in row if c.value)
    assert WEEK.days == 7
