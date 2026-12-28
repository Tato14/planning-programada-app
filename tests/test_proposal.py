"""El circuit setmanal: Gestió TD revisa, es torna a llegir, i la setmana següent en parteix."""
import datetime as dt
import io

import openpyxl
import pytest
from conftest import MON, WEEK, Coverage, agenda, centre, config, plan_of, rad, volume, weekly_blocks, who
from programada.engine import make_plan
from programada.model import AVIS, ERROR, ESTUDIS
from programada.proposal import HEADERS, WAS, changed_blocks, continue_from, decide, proposal_rows, read_proposal
from programada.validator import check, failures
from programada.writer import write_plan


def key(plan):
    return sorted((a.block_id, a.rad, a.n, a.load, a.extra) for a in plan.assignments)


def saved(plan, edit=None) -> io.BytesIO:
    """Desa la proposta i, com faria Gestió TD a l'Excel, hi escriu edit(fila -> {columna: valor})."""
    buf = io.BytesIO()
    write_plan(plan, buf, check(plan))
    if edit:
        wb = openpyxl.load_workbook(buf)
        ws = wb['Proposta']
        for r in range(2, ws.max_row + 1):
            row = {h: ws.cell(r, i).value for i, h in enumerate(HEADERS, start=1)}
            for h, v in (edit(row) or {}).items():
                ws.cell(r, HEADERS.index(h) + 1).value = v
        buf = io.BytesIO()
        wb.save(buf)
    buf.seek(0)
    return buf


def test_rellegir_sense_canvis_es_identic(demo_plan, demo_cfg):
    p = read_proposal(saved(demo_plan), demo_cfg, 'demo.xlsx')
    assert key(p) == key(demo_plan)
    assert [(x.block_id, x.n, x.reasons[0].lower()) for x in p.pendings] == [(x.block_id, x.n, x.reasons[0].lower()) for x in demo_plan.pendings]
    assert {a.status for a in p.assignments} == {'Validada'} and not failures(check(p))


@pytest.fixture
def small():
    cfg = config([rad('Alpha', mean=30, top=60, centres=['nord']), rad('Beta', mean=30, top=60, centres=['nord']), rad('Gamma', 'B', mean=30, centres=['sud'])],
                 [centre('nord'), centre('sud')])
    return cfg, plan_of(cfg, [agenda('nord', 0, 20), agenda('nord', 1, 20)])


def test_canviar_compartir_rebutjar_i_treure(small):
    cfg, p = small
    b1, b2 = (b.id for b in p.blocks)
    rows = proposal_rows(p)
    rows[0]['Radiòleg final'] = 'Gamma'
    d = decide(p, rows)
    assert [(a.rad, a.status) for a in d.assignments if a.block_id == b1] == [('gamma', 'Canviada')]
    assert [w.level for w in check(d)] == [AVIS] and not failures(check(d))          # es respecta, però s'avisa: Gamma no fa neuro
    rows = proposal_rows(p)
    rows[0].update({'Comparteix amb': 'Beta' if rows[0]['Radiòleg proposat'].startswith('Alpha') else 'Alpha', "Estudis de l'altre": 5})
    assert sorted(a.n for a in decide(p, rows).assignments if a.block_id == b1) == [5, 15]
    rows = proposal_rows(p)
    rows[0]['Decisió'], rows[1]['Decisió'] = 'Rebutja', 'Treu'
    d = decide(p, rows)
    assert not d.assignments and [(x.block_id, x.n) for x in d.pendings] == [(b1, 20)] and d.removed == [b2]


def test_donar_una_pendent(small):
    cfg, _ = small
    p = plan_of(cfg, [agenda('nord', 0, 9, 'MA')])
    rows = proposal_rows(p)
    assert rows[0]['Estat'] == 'Pendent'
    rows[0]['Radiòleg final'] = 'Dra. Alpha'
    d = decide(p, rows)
    assert who(d) == ['alpha'] and not d.pendings


def test_passar_tot_un_volum_a_qui_ja_en_feia_una_part():
    cfg = config([rad(n, 'B', 'TC', mean=10, top=12, centres=['costa']) for n in ('Alpha', 'Beta')], [centre('costa', ESTUDIS)])
    p = plan_of(cfg, [volume('costa', 20)])
    rows = proposal_rows(p)
    assert len(rows) == 2
    rows[1]['Radiòleg final'] = rows[0]['Radiòleg proposat']
    d = decide(p, rows)
    assert [(a.n, a.status) for a in d.assignments] == [(20, 'Canviada')]
    assert [w.level for w in check(d)] == [AVIS]             # passa del màxim perquè ho ha decidit Gestió TD


def test_nom_que_no_es_al_quadre_o_ambigu():
    cfg = config([rad('Roca Alpha', mean=30, centres=['nord']), rad('Roca Beta', mean=30, centres=['nord'])], [centre('nord')])
    p = plan_of(cfg, [agenda('nord', 0, 20)])
    for name, level in (('Omega', AVIS), ('Roca', ERROR)):
        rows = proposal_rows(p)
        rows[0]['Radiòleg final'] = name
        d = decide(p, rows)
        assert [a.name for a in d.assignments] == [name] and [w.level for w in d.warnings if w.category == 'Decisions'] == [level]


def test_files_esborrades_o_xifres_canviades(small):
    cfg, p = small
    rows = proposal_rows(p)
    d = decide(p, rows[1:])
    assert [(x.block_id, x.n) for x in d.pendings] == [(p.blocks[0].id, 20)]
    rows[0]['Estudis'] = 12
    d = decide(p, rows)
    assert [x.n for x in d.pendings] == [8]
    rows[0]['Estudis'] = 25
    d = decide(p, rows)
    assert sum(b.n for b in d.blocks) == 45 and any('Es prenen 25' in w.message for w in d.warnings)


def test_canvis_fets_a_l_excel(small):
    cfg, p = small
    first = p.blocks[0].id
    d = read_proposal(saved(p, lambda r: {'Radiòleg final': 'Gamma, Gna', 'Comentari': 'ho demana ella'} if r['Ref'] == first else None), cfg, 'x.xlsx')
    a = next(a for a in d.assignments if a.block_id == first)
    assert (a.rad, a.status, a.comment) == ('gamma', 'Canviada', 'ho demana ella')


def test_es_recorda_que_havia_proposat_l_eina(small):
    """Quants canvis fa Gestió TD i sobre què: es compten en validar i no es perden en tornar a llegir el fitxer."""
    cfg, p = small
    b1, b2 = (b.id for b in p.blocks)
    first = {a.block_id: a.name for a in p.assignments}
    assert not changed_blocks(p) and all(r[WAS] == '' for r in proposal_rows(p))
    d = read_proposal(saved(p, lambda r: {'Radiòleg final': 'Gamma, Gna'} if r['Ref'] == b1 else {'Decisió': 'Rebutja'}), cfg, 'x.xlsx')
    assert changed_blocks(d) == {b1, b2} and {r['Ref']: r[WAS] for r in proposal_rows(d) if r[WAS]} == {b1: first[b1]}
    again = read_proposal(saved(d), cfg, 'x.xlsx')
    assert changed_blocks(again) == {b1, b2} and [a.was for a in again.assignments] == [first[b1]]
    undone = decide(again, [{**r, 'Radiòleg final': first[b1]} if r['Ref'] == b1 else r for r in proposal_rows(again)])
    assert changed_blocks(undone) == {b2} and [(a.status, a.was) for a in undone.assignments] == [('Validada', '')]
    buf = io.BytesIO()
    write_plan(d, buf, check(d))
    cells = [[c.value for c in row] for row in openpyxl.load_workbook(buf)['Resum'].iter_rows(max_col=2)]
    assert ['Canvis de Gestió TD', '2 de 2 agendes o volums'] in cells


def test_un_altre_excel_no_serveix(small):
    with pytest.raises(ValueError):
        buf = io.BytesIO()
        openpyxl.Workbook().save(buf)
        buf.seek(0)
        read_proposal(buf, small[0], 'x.xlsx')


# ------------------------------------------------------------------ D'una setmana a la següent

def week_after(cfg, prev, rows, week):
    blocks, mem, notes = continue_from(prev, cfg, weekly_blocks(Coverage(rows=rows), cfg, [week]), [week])
    p = make_plan(cfg, [week], blocks, notes, mem)
    assert not failures(check(p)), [w.message for w in failures(check(p))]
    return p


def test_les_pendents_passen_a_la_setmana_seguent_i_no_es_repeteix_el_rebutjat(small):
    cfg, p = small
    rejected = next(a.name for a in p.assignments if a.block_id == p.blocks[0].id)
    prev = read_proposal(saved(p, lambda r: {'Decisió': 'Rebutja'} if r['Ref'] == p.blocks[0].id else None), cfg, 'w1.xlsx')
    p2 = week_after(cfg, prev, [agenda('nord', 0, 10, week=MON + WEEK)], MON + WEEK)
    carried = next(b for b in p2.blocks if b.carried_from)
    a = next(a for a in p2.assignments if a.block_id == carried.id)
    assert (carried.n, carried.carried_from) == (20, MON) and a.name != rejected
    assert 'pendent de la setmana 04/01-10/01' in a.flags


def test_rotacio_i_equitat_a_partir_del_fitxer_validat():
    cfg = config([rad('Alpha', mean=30, top=60, centres=['ciutat']), rad('Beta', mean=30, top=60, centres=['ciutat'])], [centre('ciutat', rotate_weeks=2)])
    prev, seq = None, []
    for i in range(6):                                      # cada setmana, un fitxer nou a partir de l'anterior
        w = MON + i * WEEK
        p = week_after(cfg, prev, [agenda('ciutat', 0, 20, week=w)], w)
        seq += who(p)
        prev = read_proposal(saved(p), cfg, f"w{i}.xlsx")
    assert seq.count('alpha') in (2, 3, 4) and all(len(set(seq[i:i + 3])) > 1 for i in range(4)), seq


def test_mateixa_setmana_nomes_reparteix_el_nou():
    """RM3: a mitja setmana entren més estudis. El que ja està validat no es toca."""
    cfg = config([rad(n, 'SMS', mean=30, top=60, centres=['rm3', 'nord']) for n in ('Alpha', 'Beta', 'Gamma')], [centre('rm3', ESTUDIS), centre('nord')])
    first = plan_of(cfg, [volume('rm3', 30, 'SMS', 'RM'), agenda('nord', 0, 12, 'SMS')])
    prev = read_proposal(saved(first), cfg, 'w1.xlsx')
    p = week_after(cfg, prev, [volume('rm3', 47, 'SMS', 'RM'), agenda('nord', 0, 12, 'SMS')], MON)
    total = lambda plan: {(a.rad, plan.block(a.block_id).centre): sum(x.n for x in plan.assignments if x.rad == a.rad and plan.block(x.block_id).centre == plan.block(a.block_id).centre)
                          for a in plan.assignments}
    before, after = total(first), total(p)
    assert all(after[k] >= v for k, v in before.items()) and sum(a.n for a in p.assignments) == 59
    gone = continue_from(prev, cfg, weekly_blocks(Coverage(rows=[volume('rm3', 30, 'SMS', 'RM')]), cfg, [MON]), [MON])[2]
    assert any('ja no són a les cobertures' in w.message for w in gone)


def test_historic_de_quatre_setmanes(demo_plan, demo_cfg, demo_cov):
    from programada.demo import WEEKS
    prev = read_proposal(saved(demo_plan), demo_cfg, 'gener.xlsx')
    feb = WEEKS[-1] + WEEK
    p = week_after(demo_cfg, prev, [agenda('demociutat', 0, 20, week=feb)], feb)
    again = read_proposal(saved(p), demo_cfg, 'feb.xlsx')
    assert again.memory.weeks == set(WEEKS)
    assert again.memory.position(demo_cfg.radiologists['zetazoe'], feb) == p.memory.position(demo_cfg.radiologists['zetazoe'], feb)
    assert dt.date(2027, 2, 1) == feb
