"""Les premisses de Gestió TD, una per una, en casos petits on la resposta es pot saber de cap."""
import datetime as dt

import pytest
from conftest import MON, WEEK, agenda, centre, config, loads, plan_of, rad, rule, volume, who
from programada.model import ESTUDIS
from programada.validator import check, failures


def ok(plan):
    assert not failures(check(plan)), [w.message for w in failures(check(plan))]
    return plan


# ------------------------------------------------------------------ Fixa primer, extra després

def test_fixa_abans_que_extra():
    cfg = config([rad('Alpha', fixed=30, fixed_centres=['nord']), rad('Beta', mean=60, top=90, centres=['nord'])], [centre('nord')])
    p = ok(plan_of(cfg, [agenda('nord', d, 10) for d in range(5)]))
    assert loads(p) == {'alpha': (30, 0), 'beta': (0, 20)}


def test_el_centre_propi_de_la_fixa_es_estable():
    """Cadascú als seus centres: no s'intercanvien encara que la càrrega fos la mateixa."""
    cfg = config([rad('Alpha', fixed=20, fixed_centres=['nord', 'sud']), rad('Beta', fixed=20, fixed_centres=['sud', 'nord'])], [centre('nord'), centre('sud')])
    p = ok(plan_of(cfg, [agenda('nord', 0, 10), agenda('nord', 1, 10), agenda('sud', 0, 10), agenda('sud', 1, 10)]))
    assert set(who(p, centre='nord')) == {'alpha'} and set(who(p, centre='sud')) == {'beta'}


def test_deficit_de_fixos_repartit():
    cfg = config([rad('Alpha', fixed=40, fixed_centres=['nord']), rad('Beta', fixed=40, fixed_centres=['nord'])], [centre('nord')])
    p = ok(plan_of(cfg, [agenda('nord', d, 10) for d in range(4)]))
    assert loads(p) == {'alpha': (20, 0), 'beta': (20, 0)}


def test_els_fixos_es_completen_en_altres_centres():
    """La fixa és obligatòria: si als seus centres no n'hi ha prou, l'altra activitat la completa. Es pot desactivar."""
    r = rad('Alpha', fixed=50, fixed_centres=['nord'], mean=40, top=60, centres=['sud'])
    centres, rows = [centre('nord'), centre('sud')], [agenda('nord', 0, 20), agenda('sud', 1, 20)]
    assert loads(ok(plan_of(config([r], centres), rows))) == {'alpha': (40, 0)}
    assert loads(ok(plan_of(config([r], centres, fill_fixed=False), rows))) == {'alpha': (20, 20)}


def test_completar_els_fixos_passa_davant_de_l_extra():
    """Qui té fixos per omplir va abans que qui només faria extra, encara que sigui en un altre centre."""
    rads = [rad('Alpha', fixed=40, fixed_centres=['nord'], mean=20, top=40, centres=['sud']), rad('Beta', mean=60, top=90, centres=['sud'])]
    rows = [agenda('nord', 0, 20), agenda('sud', 1, 20), agenda('sud', 2, 20)]
    assert loads(ok(plan_of(config(rads, [centre('nord'), centre('sud')]), rows))) == {'alpha': (40, 0), 'beta': (0, 20)}


@pytest.mark.parametrize('first', ['nord', 'sud'])
def test_la_fixa_primer_als_seus_centres(first):
    """Completar els fixos en altres centres és l'últim recurs: si n'hi ha prou als seus, es queda als seus."""
    second = 'sud' if first == 'nord' else 'nord'
    rads = [rad('Alpha', fixed=20, fixed_centres=[first], mean=20, top=40, centres=[second]), rad('Beta', mean=30, top=60, centres=['nord', 'sud'])]
    p = ok(plan_of(config(rads, [centre('nord'), centre('sud')]), [agenda('nord', 0, 20), agenda('sud', 0, 20)]))
    assert who(p, centre=first) == ['alpha'] and loads(p)['alpha'] == (20, 0)


def test_agenda_a_mitges_entre_fixa_i_extra():
    cfg = config([rad('Alpha', fixed=25, fixed_centres=['nord'], mean=20, top=40, centres=['nord'])], [centre('nord')])
    p = ok(plan_of(cfg, [agenda('nord', 0, 28)]))
    a = p.assignments[0]
    assert (a.kind, a.extra, a.kind_text) == ('Fixa', 3, '25 fixa + 3 extra')


# ------------------------------------------------------------------ Repartiment de l'extra

def test_extra_en_proporcio_a_la_mitjana():
    cfg = config([rad('Alpha', mean=60, top=120, centres=['nord']), rad('Beta', mean=20, top=40, centres=['nord'])], [centre('nord')])
    p = ok(plan_of(cfg, [agenda('nord', d, 10, franja=f) for d in range(4) for f in ('Matí', 'Tarda')]))
    assert loads(p) == {'alpha': (0, 60), 'beta': (0, 20)}


def test_extra_es_compensa_entre_setmanes():
    cfg = config([rad('Alpha', mean=20, top=40, centres=['nord']), rad('Beta', mean=20, top=40, centres=['nord'])], [centre('nord')])
    p = ok(plan_of(cfg, [agenda('nord', 0, 20, week=MON + i * WEEK) for i in range(4)], [MON + i * WEEK for i in range(4)]))
    assert loads(p) == {'alpha': (0, 40), 'beta': (0, 40)}


def test_centre_prioritari():
    cfg = config([rad('Alpha', mean=20, top=40, centres=['nord', 'sud']), rad('Beta', mean=20, top=40, centres=['sud', 'nord'])], [centre('nord'), centre('sud')])
    p = ok(plan_of(cfg, [agenda('nord', 0, 15), agenda('sud', 0, 15)]))
    assert who(p, centre='nord') == ['alpha'] and who(p, centre='sud') == ['beta']


def test_primer_rep_la_seva_mitjana_abans():
    cfg = config([rad('Alpha', 'B', 'TC', mean=10, top=15, centres=['costa']), rad('Beta', 'B', 'TC', mean=60, top=90, centres=['costa'])],
                 [centre('costa', ESTUDIS)], [rule('Primer', 'alpha', centre='costa')])
    p = ok(plan_of(cfg, [volume('costa', 20)]))
    assert loads(p) == {'alpha': (0, 10), 'beta': (0, 10)}


def test_primer_amb_una_quantitat():
    """'Alguns TC cada setmana': els primers 10, i la resta es reparteix com sempre."""
    rads = [rad(n, 'B', 'TC', mean=30, top=60, centres=['costa']) for n in ('Alpha', 'Beta')]
    got = {}
    for value in (0, 10):
        cfg = config(rads, [centre('costa', ESTUDIS)], [rule('Primer', 'alpha', centre='costa', value=value)])
        got[value] = loads(ok(plan_of(cfg, [volume('costa', 40)])))['alpha'][1]
    assert got[0] == 30 and 17 <= got[10] <= 23, got


# ------------------------------------------------------------------ Agendes senceres i lots

def test_agenda_sencera_encara_que_passi_una_mica():
    """15 de màxim i una agenda de 18: se li dona sencera, no es parteix."""
    cfg = config([rad('Alpha', mean=10, top=15, centres=['nord'])], [centre('nord')])
    p = ok(plan_of(cfg, [agenda('nord', 0, 18)]))
    assert [(a.rad, a.n) for a in p.assignments] == [('alpha', 18)]
    assert any('passa del màxim' in f for f in p.assignments[0].flags)


def test_mai_dues_agendes_per_sobre_del_marge():
    cfg = config([rad('Alpha', mean=20, top=25, centres=['nord'])], [centre('nord')])
    p = ok(plan_of(cfg, [agenda('nord', 0, 20), agenda('nord', 1, 20)]))
    assert sum(a.n for a in p.assignments) == 20 and sum(x.n for x in p.pendings) == 20
    assert 'no tenen lloc' in p.pendings[0].reasons[0]


def test_dues_setmanes_seguides_no_passen_de_dos_maxims():
    cfg = config([rad('Alpha', mean=10, top=20, centres=['nord'])], [centre('nord')])
    weeks = [MON, MON + WEEK, MON + 2 * WEEK]
    p = ok(plan_of(cfg, [agenda('nord', 0, 28, week=w) for w in weeks], weeks))
    bm = p.blocks_by_id()
    assert sorted(bm[a.block_id].week for a in p.assignments) == [weeks[0], weeks[2]]


def test_volum_en_lots_minims():
    cfg = config([rad(n, 'B', 'TC', mean=10, top=20, centres=['costa']) for n in ('Alpha', 'Beta', 'Gamma')], [centre('costa', ESTUDIS)], min_chunk=8)
    p = ok(plan_of(cfg, [volume('costa', 25)]))
    assert sum(a.n for a in p.assignments) == 25 and min(a.n for a in p.assignments) >= 8


def test_complexitat():
    cfg = config([rad('Alpha', mean=20, top=20, centres=['nord'])], [centre('nord')], weight_high=1.5, margin=0)
    p = ok(plan_of(cfg, [agenda('nord', 0, 12, complexity='Alta')]))
    assert p.assignments[0].load == 18


def test_compta_un_valor_fix_per_agenda():
    cfg = config([rad('Alpha', fixed=(30, 50), fixed_centres=['nord'])], [centre('nord')], [rule('Compta', 'alpha', centre='nord', value=12)])
    p = ok(plan_of(cfg, [agenda('nord', d, 7) for d in range(4)]))
    assert loads(p) == {'alpha': (48, 0)}


# ------------------------------------------------------------------ Regles

def test_exclusiu_encara_que_no_sigui_al_quadre():
    r = rule('Exclusiu', mod='RM', organ='C')
    r.names = ['Omega']
    cfg = config([rad('Alpha', 'C/B', mean=40, centres=['nord'])], [centre('nord')], [r])
    p = ok(plan_of(cfg, [agenda('nord', 0, 6, 'C')]))
    assert [(a.name, a.kind_text) for a in p.assignments] == [('Omega', 'Extra')]        # sense fixos declarats, tot és extra


def test_agenda_mixta_amb_cardio():
    """Body/Cardio: el body es reparteix i s'avisa que el cardio és d'un altre."""
    r = rule('Exclusiu', mod='RM', organ='C')
    r.names = ['Omega']
    cfg = config([rad('Alpha', 'B', mean=40, centres=['nord'])], [centre('nord')], [r])
    p = ok(plan_of(cfg, [agenda('nord', 0, 12, 'B/C')]))
    assert who(p) == ['alpha'] and "la part de cardio és d'Omega" in p.assignments[0].flags


def test_ordre_opcio_1_2_i_3():
    """RM de la plataforma: tot a l'opció 1 fins que està plena, llavors a la 2."""
    rads = [rad('Alpha', 'B', 'RM', mean=10, top=20, centres=['plat']), rad('Beta', 'B', 'RM', mean=60, top=90, centres=['plat']),
            rad('Gamma', 'B', 'RM', mean=60, top=90, centres=['plat'])]
    cfg = config(rads, [centre('plat', ESTUDIS)], [rule('Ordre', 'alpha', 'beta', centre='plat', mod='RM')], margin=0)
    assert loads(ok(plan_of(cfg, [volume('plat', 18, mod='RM')]))) == {'alpha': (0, 18)}
    assert loads(ok(plan_of(cfg, [volume('plat', 45, mod='RM')]))) == {'alpha': (0, 20), 'beta': (0, 25)}


def test_ordre_mana_sobre_completar_els_fixos():
    """L'opció 2 té fixos per omplir, però l'activitat és de l'opció 1 mentre hi càpiga."""
    rads = [rad('Alpha', 'B', 'RM', mean=10, top=20, centres=['plat']), rad('Beta', 'B', 'RM', fixed=50, fixed_centres=['nord'], mean=20, top=40, centres=['plat'])]
    cfg = config(rads, [centre('plat', ESTUDIS), centre('nord')], [rule('Ordre', 'alpha', 'beta', centre='plat', mod='RM')], margin=0)
    assert loads(ok(plan_of(cfg, [volume('plat', 18, mod='RM')]))) == {'alpha': (0, 18)}
    assert loads(ok(plan_of(cfg, [volume('plat', 45, mod='RM')]))) == {'alpha': (0, 20), 'beta': (25, 0)}


def test_ordre_passa_per_davant_del_perfil():
    cfg = config([rad('Alpha', 'B', 'TC', mean=40, centres=['nord'])], [centre('nord')], [rule('Ordre', 'alpha', centre='nord', mod='TC')])
    p = ok(plan_of(cfg, [agenda('nord', 5, 30, 'N/B/SMS', 'TC')]))
    assert who(p) == ['alpha'] and any('el quadre no diu que faci' in f for f in p.assignments[0].flags)


def test_fix_i_substitucio_si_no_hi_es():
    cfg_ = lambda ab: config([rad('Alpha', fixed=48, fixed_centres=['nord']), rad('Beta', mean=40, centres=['nord'])], [centre('nord')],
                             [rule('Fix', 'alpha', centre='nord', organ='N')], ab)
    assert who(ok(plan_of(cfg_({}), [agenda('nord', 0, 20)]))) == ['alpha']
    away = {'alpha': {MON + dt.timedelta(days=i): 'V' for i in range(7)}}
    p = ok(plan_of(cfg_(away), [agenda('nord', 0, 20)]))
    assert who(p) == ['beta'] and any('Alpha' in f and 'vacances' in f for f in p.assignments[0].flags)


def test_fix_per_organ_no_agafa_les_mixtes():
    cfg = config([rad('Alpha', 'N', fixed=48, fixed_centres=['nord']), rad('Beta', 'N/B', mean=40, centres=['nord'])], [centre('nord')],
                 [rule('Fix', 'alpha', centre='nord', organ='N')])
    p = ok(plan_of(cfg, [agenda('nord', 0, 10, 'N'), agenda('nord', 1, 10, 'N/B')]))
    assert who(p) == ['alpha', 'beta']


def test_pacte_de_la_cobertura():
    cfg = config([rad('Alpha', fixed=20, fixed_centres=['nord']), rad('Beta', mean=60, top=90, centres=['nord'])], [centre('nord')])
    rows = [agenda('nord', d, 15, fixed='alpha') for d in range(3)] + [agenda('nord', 4, 10)]
    p = ok(plan_of(cfg, rows))
    assert loads(p) == {'alpha': (45, 0), 'beta': (0, 10)}          # es respecta, però no se li afegeix res més
    assert any('passa dels estudis fixos' in f for a in p.assignments for f in a.flags)
    assert loads(ok(plan_of(cfg, rows, respect=False)))['beta'][1] >= 30


def test_regla_exclusiva_mana_sobre_fix():
    cfg = config([rad('Alpha', mean=40, centres=['nord']), rad('Beta', mean=40, centres=['nord'])], [centre('nord')],
                 [rule('Exclusiu', 'alpha', centre='nord'), rule('Fix', 'beta', centre='nord')])
    assert who(ok(plan_of(cfg, [agenda('nord', 0, 10)]))) == ['alpha']


def test_regles_exclusives_contradictories():
    cfg = config([rad('Alpha', mean=40, centres=['nord']), rad('Beta', mean=40, centres=['nord'])], [centre('nord')],
                 [rule('Exclusiu', 'alpha', centre='nord'), rule('Exclusiu', 'beta', mod='RM')])
    p = ok(plan_of(cfg, [agenda('nord', 0, 10)]))
    assert not p.assignments and 'contradiuen' in p.pendings[0].reasons[0]


# ------------------------------------------------------------------ Centres

def test_acces_restringit():
    rads = [rad('Alpha', 'B', 'TC', mean=10, centres=['costa']), rad('Beta', 'B', 'TC', mean=90)]
    p = ok(plan_of(config(rads, [centre('costa', ESTUDIS, only_roster=True)]), [volume('costa', 40)]))
    assert set(who(p)) == {'alpha'} and p.pendings


def test_fora_de_la_roda_nomes_si_cal_i_marcat():
    rads = [rad('Alpha', mean=20, centres=['nord']), rad('Beta', mean=90)]
    p = ok(plan_of(config(rads, [centre('nord')]), [agenda('nord', 0, 20), agenda('nord', 1, 20)]))
    assert set(who(p)) == {'alpha', 'beta'}
    assert [a.rad for a in p.assignments if 'fora de la roda habitual del centre' in a.flags] == ['beta']
    p = ok(plan_of(config(rads, [centre('nord')], outside_roster=False), [agenda('nord', 0, 20), agenda('nord', 1, 20)]))
    assert set(who(p)) == {'alpha'} and p.pendings


def test_rotacio_cada_15_dies():
    rads = [rad('Alpha', mean=60, top=60, centres=['ciutat']), rad('Beta', mean=60, top=60, centres=['ciutat', 'nord'])]
    weeks = [MON + i * WEEK for i in range(6)]
    p = ok(plan_of(config(rads, [centre('ciutat', rotate_weeks=2)]), [agenda('ciutat', 0, 20, week=w) for w in weeks], weeks))
    seq = who(p)
    assert all(len(set(seq[i:i + 3])) > 1 for i in range(4)), seq


def test_avis_de_protocollitzacio():
    p = ok(plan_of(config([rad('Alpha', mean=40, centres=['sud'])], [centre('sud', protocol=True, notice_days=3)]), [agenda('sud', 1, 20)]))
    assert 'cal protocol·litzar: avisar 3 dies abans' in p.assignments[0].flags


# ------------------------------------------------------------------ Absències, pendents i estabilitat

def test_absencia_parcial_redueix_la_capacitat():
    ab = {'alpha': {MON + dt.timedelta(days=i): 'V' for i in range(3)}}
    cfg = config([rad('Alpha', 'B', 'TC', fixed=50, fixed_centres=['costa'])], [centre('costa', ESTUDIS)], absences=ab, margin=0)
    p = ok(plan_of(cfg, [volume('costa', 60)]))
    assert loads(p) == {'alpha': (20, 0)} and p.pendings[0].n == 40


def test_pendent_diu_per_que():
    cfg = config([rad('Alpha', 'N', mean=40, centres=['nord'])], [centre('nord')])
    p = ok(plan_of(cfg, [agenda('nord', 0, 7, 'MA'), agenda('nord', 1, 9, 'N/MA')]))
    assert [x.reasons[0] for x in p.pendings] == ['cap radiòleg del quadre fa Mama de RM', 'cap radiòleg del quadre fa Neuro/Mama de RM']
    assert p.pendings[1].candidates == ['Neuro: Alpha, Ana', 'Mama: ningú']


def test_qui_no_rep_res_perque_el_maxim_es_massa_petit():
    cfg = config([rad('Alpha', mean=60, centres=['nord']), rad('Rho', mean=8, top=12, centres=['nord'])], [centre('nord')])
    p = ok(plan_of(cfg, [agenda('nord', 0, 20)]))
    assert any('Rho' in w.message and 'més petit' in w.message for w in p.warnings)


@pytest.mark.parametrize('specs, mods, need, mod, can', [
    ('N', 'RM', 'COL', 'RM', True), ('SMS', 'RM', 'COL', 'RM', True), ('B', 'RM', 'COL', 'RM', False),
    ('B', 'RM', 'PR', 'RM', True), ('N', 'RM', 'PR', 'RM', False), ('B', 'TC', 'B', 'RM', False)])
def test_columna_i_prostata(specs, mods, need, mod, can):
    p = plan_of(config([rad('Alpha', specs, mods, mean=40, centres=['nord'])], [centre('nord')]), [agenda('nord', 0, 10, need, mod)])
    assert bool(p.assignments) is can


def test_mateixes_dades_mateix_pla(demo_cfg, demo_cov, demo_plan):
    from programada.coverage_io import weekly_blocks
    from programada.demo import WEEKS
    from programada.engine import make_plan
    again = make_plan(demo_cfg, WEEKS[:2], weekly_blocks(demo_cov, demo_cfg, WEEKS[:2]))
    first = [(a.block_id, a.rad, a.n) for a in demo_plan.assignments if demo_plan.block(a.block_id).week in WEEKS[:2]]
    assert [(a.block_id, a.rad, a.n) for a in again.assignments] == first


def test_demo_sense_incompliments(demo_plan):
    assert not failures(check(demo_plan))
    assert all(s == 'OPTIMAL' for _, s, _ in demo_plan.stats)
    assert sum(b.n for b in demo_plan.blocks) == 1789
    assert [(demo_plan.block(p.block_id).organ_label(), p.n) for p in demo_plan.pendings] == [('Mama', 6)]
