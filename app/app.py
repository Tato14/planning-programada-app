"""Activitat programada TD: interfície d'una pàgina (Streamlit)."""
from __future__ import annotations

import copy
import datetime as dt
import html
import io
import os
import sys
from collections import defaultdict
from pathlib import Path

import pandas as pd
import streamlit as st

_here = Path(__file__).resolve().parent
ROOT = _here if (_here / 'programada').is_dir() else _here.parent   # també quan s'executa via streamlit_app.py
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from programada import __version__  # noqa: E402
from programada.config_io import load_config  # noqa: E402
from programada.coverage_io import load_coverage, weekly_blocks  # noqa: E402
from programada.demo import demo_config, demo_coverages  # noqa: E402
from programada.emails import build_zip, messages  # noqa: E402
from programada.engine import make_plan  # noqa: E402
from programada.model import AVIS, ERROR, INFO, Params  # noqa: E402
from programada.normalize import WEEKDAY_LONG, iso_label, monday_of  # noqa: E402
from programada.proposal import (DECISIONS, EDITABLE, EXPLAIN, PENDENT, changed_blocks, continue_from, decide, proposal_rows,  # noqa: E402
                                 read_proposal)
from programada.templates import config_workbook, coverage_workbook  # noqa: E402
from programada.validator import check, failures  # noqa: E402
from programada.writer import (CAL, CENTRE_HEADERS, all_warnings, calendar, centre_rows, radiologist_rows, short_name, totals,  # noqa: E402
                               write_plan)

XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
NEW, REVIEW = 'Fer una proposta', 'Validar una proposta revisada a l’Excel'
PALETTE = {'light': {'Fixa': '#2a78d6', 'Extra': '#eb6834', 'ink': '#3d3d3a', 'surface': '#ffffff'},
           'dark': {'Fixa': '#3987e5', 'Extra': '#d95926', 'ink': '#c3c2b7', 'surface': '#0e1117'}}

st.set_page_config(page_title='Activitat programada TD', page_icon='🗓️', layout='wide')


# --------------------------------------------------------------------------- Utilitats

def _secret(name, default=None):
    """Secret de Streamlit o, si no n'hi ha, variable d'entorn (Docker)."""
    try:
        v = st.secrets.get(name)
        if v:
            return v
    except Exception:
        pass
    return os.environ.get(name, default)


def _gate():
    pwd = _secret('APP_PASSWORD')
    if not pwd or st.session_state.get('auth_ok'):
        return
    st.title('Activitat programada TD')
    v = st.text_input('Contrasenya', type='password')
    if v:
        if v == pwd:
            st.session_state['auth_ok'] = True
            st.rerun()
        else:
            st.error('Contrasenya incorrecta.')
    st.stop()


def _book_bytes(wb) -> bytes:
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@st.cache_data(show_spinner=False)
def _templates() -> tuple:
    return _book_bytes(config_workbook()), _book_bytes(coverage_workbook())


@st.cache_data(show_spinner=False)
def _demo() -> tuple:
    return demo_config(), demo_coverages()


@st.cache_data(show_spinner='Llegint els fitxers...', max_entries=6)
def _read(config: tuple, coverages: tuple):
    """(quadre, cobertures, error). El quadre es llegeix sempre amb les seves cobertures perquè s'hi afegeixen els centres nous."""
    try:
        cfg = load_config(io.BytesIO(config[1]), config[0])
    except Exception as e:
        return None, None, f"No es pot llegir '{config[0]}' com a Excel ({type(e).__name__}). Comprova que sigui un .xlsx sense contrasenya."
    return cfg, load_coverage([(data, name) for name, data in coverages], cfg), None


def _plan_bytes(plan, checks, files=None) -> bytes:
    buf = io.BytesIO()                                      # a la memòria: l'app no escriu res al disc
    write_plan(plan, buf, checks, files)
    return buf.getvalue()


def _height(n: int, top: int = 640) -> int:
    return min(36 * (n + 1) + 4, top)


def _code(plan) -> str:
    a, b = min(plan.weeks), max(plan.weeks) + dt.timedelta(days=6)
    return f"{a:%Y%m%d}-{b:%Y%m%d}"


def _warnings_box(ws: list, title: str, expanded: bool = False):
    count = {lv: sum(1 for w in ws if w.level == lv) for lv in (ERROR, AVIS, INFO)}
    with st.expander(f"{title}: {count[ERROR]} errors, {count[AVIS]} avisos, {count[INFO]} notes", expanded=expanded or bool(count[ERROR])):
        if ws:
            st.dataframe(pd.DataFrame([w.as_row() for w in ws]), hide_index=True, width='stretch', height=_height(len(ws), 420))
        else:
            st.write('Cap avís.')


# --------------------------------------------------------------------------- Vistes

def _metrics(plan):
    t = totals(plan)
    cols = st.columns(6)
    pct = f"{t['coverage'] * 100:.1f}%".replace('.', ',') if t['coverage'] is not None else '-'
    for c, (label, value, hint) in zip(cols, (
            ('Estudis', t['demand'], 'Exploracions de les setmanes triades.'),
            ('Assignats', t['assigned'], f"Cobertura del {pct}"),
            ('Pendents', t['pending'], 'Sense radiòleg: el motiu és a la pestanya Pendents.'),
            ("D'activitat fixa", t['fixed'], 'Dins del quadre setmanal de cadascú.'),
            ("D'activitat extra", t['extra'], 'Per sobre dels fixos, en proporció a la mitjana declarada.'),
            ('Radiòlegs', t['rads'], 'Amb activitat assignada.'))):
        c.metric(label, value, help=hint)


def _load_chart(plan):
    import altair as alt
    try:
        pal = PALETTE.get(st.context.theme.type or 'light', PALETTE['light'])
    except Exception:
        pal = PALETTE['light']
    acc = defaultdict(lambda: [0.0, 0.0])
    for a in plan.assignments:
        acc[a.name][0] += a.load - a.extra
        acc[a.name][1] += a.extra
    by_name = {r.name: r for r in plan.config.radiologists.values()}
    rows, refs = [], []
    for name in sorted(acc):
        r = by_name.get(name)
        ref = sum((r.fixed_max + r.extra_mean) * (1 - plan.config.absent_fraction(r.key, w)) for w in plan.weeks) if r else None
        for i, kind in enumerate(('Fixa', 'Extra')):
            rows.append({'Radiòleg': name, 'Tipus': kind, 'Estudis': round(acc[name][i], 1), 'ordre': i,
                         'Fixos més mitjana': round(ref, 1) if ref is not None else None})
        if ref:
            refs.append({'Radiòleg': name, 'Fixos més mitjana': round(ref, 1)})
    if not rows:
        return
    y = alt.Y('Radiòleg:N', sort=None, title=None, scale=alt.Scale(paddingInner=0.35), axis=alt.Axis(labelLimit=230, labelOverlap=False))
    bars = alt.Chart(pd.DataFrame(rows)).mark_bar(cornerRadiusEnd=4, stroke=pal['surface'], strokeWidth=2).encode(
        y=y, x=alt.X('sum(Estudis):Q', title='Estudis', stack='zero'),
        color=alt.Color('Tipus:N', scale=alt.Scale(domain=['Fixa', 'Extra'], range=[pal['Fixa'], pal['Extra']]), legend=alt.Legend(orient='top', title=None)),
        order='ordre:Q', tooltip=['Radiòleg', 'Tipus', 'Estudis', 'Fixos més mitjana'])
    ticks = alt.Chart(pd.DataFrame(refs)).mark_tick(color=pal['ink'], thickness=2, size=16).encode(
        y=y, x='Fixos més mitjana:Q', tooltip=['Radiòleg', 'Fixos més mitjana'])
    st.altair_chart((bars + ticks).properties(height=alt.Step(24)), use_container_width=True)
    st.caption('La ratlla vertical és el que cadascú pot assumir: els estudis fixos més la mitjana d’extra, amb les absències descomptades.')


def _calendar_html(plan, centre: str) -> str:
    order, names, franges, cells = calendar(plan, centre)
    e = html.escape
    base = 'border:1px solid #7f7f7f;padding:3px 6px;text-align:center;color:#1a1a19;'
    out = ["<div style='overflow-x:auto'><table style='border-collapse:collapse;font-size:12px;min-width:900px'>"]
    for w in sorted({k[0] for k in cells}):
        cols = [(wd, order[wd] or [None]) for wd in range(7)]
        out.append('<tr>' + f"<td style='{base}background:#fff;text-align:left'></td>" + ''.join(
            f"<td colspan='{len(rs)}' style='{base}background:#fff'>{WEEKDAY_LONG[wd].upper()}</td>" for wd, rs in cols) + '</tr>')
        out.append('<tr>' + f"<td style='{base}background:#fff;text-align:left'><b>SETMANA</b></td>" + ''.join(
            f"<td colspan='{len(rs)}' style='{base}background:#ffc000'>{w + dt.timedelta(days=wd):%d/%m}</td>" for wd, rs in cols) + '</tr>')
        out.append('<tr>' + f"<td style='{base}background:#fff;text-align:left'>MÀQUINA</td>" + ''.join(
            f"<td style='{base}background:#fff'>{e(names.get(r, '')) if r is not None else ''}</td>" for wd, rs in cols for r in rs) + '</tr>')
        for f in franges:
            row = [f"<td style='{base}background:#{CAL[f]};text-align:left'>{e((f or 'Sense franja').upper())}</td>"]
            for wd, rs in cols:
                for r in rs:
                    parts = []
                    for b, asg, miss in cells.get((w, wd, r, f), []):
                        what = e(b.organ_label() or b.mod)
                        parts += [f"<b>{e(short_name(a.name))}</b><br>{what} · {a.n}" for a in asg]
                        if miss:
                            parts.append(f"<b style='color:#c00000'>PENDENT</b><br>{what} · {miss}")
                    row.append(f"<td style='{base}background:#{CAL[f]};min-width:92px'>{'<br>'.join(parts)}</td>")
            out.append('<tr>' + ''.join(row) + '</tr>')
        out.append("<tr><td style='height:10px;border:none'></td></tr>")
    return ''.join(out) + '</table></div>'


def _calendar_tab(plan):
    names = {b.centre: (b.centre_name, b.divisible) for b in plan.blocks}
    pick = st.selectbox('Centre', sorted(names, key=lambda k: (names[k][1], names[k][0])), format_func=lambda k: names[k][0], key='cal_centre')
    if not names[pick][1]:
        st.markdown(_calendar_html(plan, pick), unsafe_allow_html=True)
        return
    bm, acc = plan.blocks_by_id(), defaultdict(int)
    for a in plan.assignments:
        b = bm[a.block_id]
        if b.centre == pick:
            acc[a.name, f"{b.mod} {b.organ_label()}".strip(), b.week] += a.n
    rows = defaultdict(dict)
    for (name, what, w), n in acc.items():
        rows[name, what][f"Setmana {iso_label(w)}"] = n
    df = pd.DataFrame([{'Radiòleg': k[0], 'Activitat': k[1], **{f"Setmana {iso_label(w)}": v.get(f"Setmana {iso_label(w)}", 0) for w in plan.weeks}}
                       for k, v in sorted(rows.items())])
    st.caption('Aquest centre es reparteix per nombre d’estudis i setmana.')
    st.dataframe(df, hide_index=True, width='stretch', height=_height(len(df)))


def _pending_tab(plan):
    if not plan.pendings:
        st.write('Tota l’activitat té radiòleg.')
    bm = plan.blocks_by_id()
    for p in plan.pendings:
        st.markdown(f"**{bm[p.block_id].label()}** · {p.n} estudis (ref. {p.block_id})")
        st.markdown('\n'.join([f"- {r[:1].upper()}{r[1:]}." for r in p.reasons]
                              + ([f"- Candidats: {'; '.join(p.candidates)}."] if p.candidates else [])))


def _tables_tab(plan):
    _load_chart(plan)
    headers, rows = radiologist_rows(plan)
    df = pd.DataFrame(rows, columns=headers)
    df['Extra sobre la mitjana'] = [f"{v * 100:.0f}%" if v is not None else '' for v in (r[-2] for r in rows)]
    df['Fixos per setmana'] = [f"{v:g}" if isinstance(v, float) else v or '' for v in (r[3] for r in rows)]
    st.dataframe(df.fillna(0), hide_index=True, width='stretch', height=_height(len(df)))
    st.dataframe(pd.DataFrame(centre_rows(plan), columns=CENTRE_HEADERS).fillna(0), hide_index=True, width='stretch')


# --------------------------------------------------------------------------- Edició de la proposta

SHOWN = ['Ref', 'Setmana', 'Centre', 'Dia', 'Franja', 'Sala', 'Activitat', 'Estudis', 'Radiòleg proposat', 'Tipus'] + EDITABLE + EXPLAIN
CHOICES = ('Decisió', 'Radiòleg final', 'Comparteix amb')
BLANK = '—'                                                # els desplegables buits ensenyarien 'None'


def _editor(plan) -> list:
    """Taula editable. Els canvis es guarden a part (per fila), de manera que es pot filtrar sense perdre'ls."""
    ss = st.session_state
    rows, edits = proposal_rows(plan), ss.setdefault('edits', {})
    c = st.columns([2, 2, 1])
    centre = c[0].selectbox('Centre', ['Tots'] + sorted({r['Centre'] for r in rows}), key='ed_centre')
    week = c[1].selectbox('Setmana', ['Totes'] + list(dict.fromkeys(r['Setmana'] for r in rows)), key='ed_week')
    only = c[2].checkbox('Només pendents', key='ed_only')
    view = [i for i, r in enumerate(rows) if centre in ('Tots', r['Centre']) and week in ('Totes', r['Setmana']) and (not only or r['Estat'] == PENDENT)]
    key = f"ed_{ss['run']}_{centre}_{week}_{only}"
    if ss.get('ed_key') != key:                             # en canviar de filtre es parteix dels canvis ja fets
        ss['ed_key'] = key
        blank = lambda d: {h: (BLANK if h in CHOICES else '') if v is None else v for h, v in d.items()}
        shown = [h for h in SHOWN if h != 'Setmana' or len(plan.weeks) > 1]
        ss['ed_base'] = pd.DataFrame([blank({**rows[i], 'Activitat': f"{rows[i]['Modalitat']} {rows[i]['Òrgan o sistema']}".strip(), **edits.get(i, {})})
                                      for i in view], index=view, columns=shown)
    names = sorted((r.name for r in plan.config.radiologists.values()), key=str.lower)
    names += sorted({n for r in plan.config.rules for n in r.names if n not in names})
    cc = st.column_config
    edited = st.data_editor(
        ss['ed_base'], key=key, hide_index=True, width='stretch', height=_height(len(view)), disabled=[h for h in SHOWN if h not in EDITABLE],
        column_config={'Decisió': cc.SelectboxColumn(options=[BLANK] + list(DECISIONS), width=95, help='En blanc: conforme. Rebutja: queda pendent. Treu: no la fa TD.'),
                       'Radiòleg final': cc.SelectboxColumn(options=[BLANK] + names, width='medium', help='Només si vols canviar el proposat o donar una pendent a algú.'),
                       'Comparteix amb': cc.SelectboxColumn(options=[BLANK] + names, width='medium', help='Un segon radiòleg per a la mateixa agenda.'),
                       "Estudis de l'altre": cc.TextColumn(validate=r'^\d{0,3}$', help='Quants en fa el segon. En blanc: la meitat.'),
                       'Activitat': cc.TextColumn(width=135), 'Tipus': cc.TextColumn(width=125), 'Comentari': cc.TextColumn(width='medium'), 'Motiu': cc.TextColumn(width='large'), 'Avisos': cc.TextColumn(width='large')})
    for i in view:
        now = {h: (None if pd.isna(edited.at[i, h]) or edited.at[i, h] in ('', BLANK) else edited.at[i, h]) for h in EDITABLE}
        if any(v is not None for v in now.values()):
            edits[i] = now
        else:
            edits.pop(i, None)
    touched = [i for i, v in edits.items() if any(v[h] is not None for h in EDITABLE if h != 'Comentari')]
    st.caption(f"{len(view)} files. {len(touched)} amb canvis." if touched else f"{len(view)} files. Sense canvis: tot és conforme.")
    return [{**r, **edits.get(i, {})} for i, r in enumerate(rows)]


# --------------------------------------------------------------------------- Resultats

def _show(plan, checks, extra_warnings=()):
    pend, ws = sum(p.n for p in plan.pendings), all_warnings(plan, list(checks) + list(extra_warnings))
    t = st.tabs(['Per radiòleg', 'Calendari per centre', f'Pendents ({pend})', f'Avisos ({sum(1 for w in ws if w.level != INFO)})'])
    with t[0]:
        _tables_tab(plan)
    with t[1]:
        _calendar_tab(plan)
    with t[2]:
        _pending_tab(plan)
    with t[3]:
        _warnings_box(ws, 'Tots els avisos', expanded=True)


def _final(plan, checks, files=None):
    """Assignació validada: canvis que cal revisar i descàrregues."""
    bad = [w for w in checks if w.level in (ERROR, AVIS)]
    if bad:
        st.warning(f"Els canvis se salten {len(bad)} regles o límits. Es respecten, però convé mirar-s'ho.")
        st.dataframe(pd.DataFrame([w.as_row() for w in bad]).drop(columns=['Categoria', 'Suggeriment']), hide_index=True, width='stretch')
    else:
        st.success('Assignació validada: cap regla incomplerta.')
    ms = messages(plan)
    lost = [m.name for m in ms if not m.to]
    c = st.columns(2)
    c[0].download_button('Assignació validada (Excel)', _plan_bytes(plan, checks, files), f"Assignacio_{_code(plan)}.xlsx", mime=XLSX, type='primary', width='stretch',
                         help='És també el punt de partida de la setmana següent.')
    c[1].download_button(f'Correus als radiòlegs ({len(ms)}, .zip)', build_zip(plan), f"Correus_{_code(plan)}.zip", mime='application/zip', width='stretch',
                         help='Esborranys per obrir amb l’Outlook i una taula per a Power Automate. L’eina no envia res.')
    if lost:
        st.caption(f"Sense adreça al quadre: {'; '.join(lost)}.")
    with st.expander('Veure els correus'):
        pick = st.selectbox('Radiòleg', range(len(ms)), format_func=lambda i: ms[i].name, key='mail_pick') if ms else None
        if pick is not None:
            st.text(f"Assumpte: {ms[pick].subject}\n\n{ms[pick].text}")


def _params_form(base: Params) -> Params:
    p, L = copy.deepcopy(base).clamp(), Params.LIMITS
    with st.sidebar.expander('Paràmetres'):
        st.caption('Els del quadre. Aquí es poden canviar només per a una prova.')
        p.margin = st.slider('Marge sobre el màxim setmanal (%)', 0, 100, int(round(p.margin * 100)), 5, help='Per no partir una agenda.') / 100
        p.min_chunk = int(st.number_input('Lot mínim (exploracions)', *L['min_chunk'], int(p.min_chunk)))
        for k, label in (('weight_low', 'Pes de la complexitat baixa'), ('weight_normal', 'Pes de la normal'), ('weight_high', "Pes de l'alta")):
            setattr(p, k, float(st.number_input(label, *L[k], float(getattr(p, k)), 0.1)))
        p.outside_roster = st.checkbox('Proposar radiòlegs de fora de la roda', p.outside_roster, help='Només si a la roda hi ha menys de quatre candidats.')
        p.fill_fixed = st.checkbox('Completar els fixos amb altres centres', p.fill_fixed,
                                   help='Si algú no omple els fixos als seus centres, el que fa en altres centres compta com a fixa fins al seu quadre.')
        p.time_limit_s = float(st.number_input('Temps màxim per setmana (s)', *L['time_limit_s'], float(p.time_limit_s), 5.0))
    return p


# --------------------------------------------------------------------------- Pàgina

def _new_proposal(config, coverages, previous):
    cfg, cov, error = _read(config, coverages)
    if error:
        st.error(error)
        return
    if any(w.level == ERROR for w in cfg.warnings) or not cov.rows:
        st.error('No es pot planificar: falten radiòlegs al quadre o cap cobertura té files amb exploracions.')
        _warnings_box(cfg.warnings + cov.warnings, 'Lectura dels fitxers', True)
        return
    prev = None
    if previous:
        try:
            prev = read_proposal(io.BytesIO(previous[1]), cfg, previous[0])
        except Exception as e:
            st.error(f"'{previous[0]}': {e}")
            return
    params = _params_form(cfg.params)
    weeks = cov.weeks()
    n = pd.DataFrame(cov.files, columns=['Fitxer', 'Full', 'Files', 'Format'])
    with st.expander(f"Dades llegides: {len(cov.files)} fulls, {len({r.centre for r in cov.rows})} centres, {len(cfg.radiologists)} radiòlegs al quadre"):
        st.dataframe(n, hide_index=True, width='stretch')
    _warnings_box(all_warnings_of(cfg, cov), 'Lectura dels fitxers')
    done = set(prev.weeks) if prev else set()
    todo = [w for w in weeks if w >= monday_of(dt.date.today()) and w not in done] or [w for w in weeks if w not in done] or weeks
    c = st.columns([3, 2])
    chosen = c[0].multiselect('Setmanes per planificar', weeks, default=todo[:1], format_func=lambda w: f"{iso_label(w)}/{w.year}",
                              help='Normalment, la setmana següent. També es poden planificar totes les del mes de cop.')
    respect = c[1].checkbox('Respectar el radiòleg que ja ve escrit a la cobertura', True, help='Columna Radiòleg fix: agendes pactades amb algú.')
    if prev:
        st.caption(f"Es parteix de {previous[0]}. Setmanes: {', '.join(iso_label(w) for w in prev.weeks)}. Assignacions: {len(prev.assignments)}. Blocs pendents: {len(prev.pendings)}.")
    sig = (config[0], len(config[1]), tuple((n_, len(d)) for n_, d in coverages), previous[0] if previous else '', tuple(chosen), respect,
           tuple(sorted(vars(params).items())))
    ss = st.session_state
    if st.button('Proposar l’assignació', type='primary', disabled=not chosen):
        cfg = copy.deepcopy(cfg)
        cfg.params = params
        blocks, memory, notes = continue_from(prev, cfg, weekly_blocks(cov, cfg, chosen, respect), sorted(chosen))
        bar = st.progress(0.0, 'Calculant...')
        plan = make_plan(cfg, chosen, blocks, cov.warnings + notes, memory,
                         progress=lambda i, k: bar.progress(i / k, f"Setmana {i} de {k}"))
        bar.empty()
        ss.update(plan=plan, checks=check(plan), files=cov.files, sig=sig, run=ss.get('run', 0) + 1, edits={}, ed_key=None, final=None)
    plan = ss.get('plan')
    if plan is None:
        return
    if ss['sig'] != sig:
        st.info('Has canviat les dades, les setmanes o els paràmetres. Es mostra la proposta anterior: torna a prémer «Proposar l’assignació».')
    st.divider()
    _metrics(plan)
    if failures(ss['checks']):
        st.error('La comprovació de regles ha trobat incompliments a la proposta: vegeu Avisos i no la feu servir.')
    st.subheader('Proposta')
    st.markdown('Revisa-la aquí o a l’Excel. En blanc vol dir conforme; per canviar algú, tria’l a **Radiòleg final**.')
    rows = _editor(plan)
    c = st.columns(2)
    if c[0].button('Validar i preparar els correus', type='primary', width='stretch'):
        final = decide(plan, rows)
        ss.update(final=final, final_checks=check(final), final_edits=copy.deepcopy(ss['edits']))
    c[1].download_button('Descarregar la proposta per revisar-la a l’Excel', _plan_bytes(plan, ss['checks'], ss['files']), f"Proposta_{_code(plan)}.xlsx",
                         mime=XLSX, width='stretch', help='Amb desplegables. Després es carrega a «Validar una proposta revisada a l’Excel».')
    final = ss.get('final')
    if final is not None:
        if ss['final_edits'] != ss['edits']:
            st.info('Hi ha canvis posteriors a la validació: torna a prémer «Validar i preparar els correus».')
        _final(final, ss['final_checks'], ss['files'])
    st.divider()
    _show(final if final is not None else plan, ss['final_checks'] if final is not None else ss['checks'])


def all_warnings_of(cfg, cov) -> list:
    order = {ERROR: 0, AVIS: 1, INFO: 2}
    return sorted(cfg.warnings + cov.warnings, key=lambda w: order.get(w.level, 3))


def _review(config, reviewed):
    try:
        cfg = load_config(io.BytesIO(config[1]), config[0])
        plan = read_proposal(io.BytesIO(reviewed[1]), cfg, reviewed[0])
    except Exception as e:
        st.error(f"No es pot llegir: {e}")
        return
    checks = check(plan)
    st.caption(f"{reviewed[0]}. Canvis de Gestió TD: {len(changed_blocks(plan))} de {len(plan.blocks)} agendes o volums. Pendents: {len(plan.pendings)}.")
    _metrics(plan)
    _final(plan, checks)
    st.divider()
    _show(plan, checks)


def main():
    _gate()
    ss = st.session_state
    st.title('Activitat programada TD')
    st.caption(f"Cobertures dels centres i quadre de TD → proposta de qui informa què, setmana a setmana. Versió {__version__}")
    mode = st.radio('Què vols fer?', [NEW, REVIEW], horizontal=True, label_visibility='collapsed')
    sb = st.sidebar
    sb.header('Fitxers')
    if not _secret('ENTORN_INTERN'):
        sb.warning('No hi pugis dades reals si l’app no s’executa en un equip o servidor de l’IDI.')
    up_cfg = sb.file_uploader('Quadre de Gestió TD', type=['xlsx'], key='up_cfg')
    up_cov = sb.file_uploader('Cobertures i extraccions del SAP', type=['xlsx'], accept_multiple_files=True, key='up_cov') if mode == NEW else None
    up_prev = sb.file_uploader('Assignació validada anterior (opcional)', type=['xlsx'], key='up_prev',
                               help='Dona continuïtat: rotació de les agendes, equitat de l’extra, pendents i el que ja està validat.') if mode == NEW \
        else sb.file_uploader('Proposta revisada', type=['xlsx'], key='up_rev')
    if sb.button('Carregar la demo', help='Dades fictícies: radiòlegs Alpha, Beta... i centres Demo.', width='stretch'):
        ss['demo'] = True
    if up_cfg is not None:
        ss['demo'] = False
    sb.divider()
    t_cfg, t_cov = _templates()
    sb.download_button('Plantilla del quadre de TD', t_cfg, 'Plantilla_Quadre_TD.xlsx', mime=XLSX, width='stretch')
    sb.download_button('Plantilla de cobertura', t_cov, 'Plantilla_Cobertura.xlsx', mime=XLSX, width='stretch')
    grab = lambda f: (f.name, f.getvalue())
    if ss.get('demo'):
        (name, data), covs = _demo()
        config, coverages = (name, data), tuple((n, d) for d, n in covs)
        st.caption('Demo amb dades fictícies de gener de 2027.')
    else:
        config = grab(up_cfg) if up_cfg else None
        coverages = tuple(grab(f) for f in up_cov) if up_cov else ()
    if mode == REVIEW:
        if config and up_prev:
            _review(config, grab(up_prev))
        else:
            st.info('Carrega el quadre de TD i la proposta que has revisat a l’Excel. L’eina comprova els canvis i prepara els correus.')
        return
    if not config or not coverages:
        st.info('Carrega el quadre de Gestió TD i les cobertures dels centres, o la demo.')
        st.markdown(
            '- **Llegeix** les cobertures tal com arriben, i avisa del que no entén amb el fitxer i la fila.\n'
            '- **Proposa** qui fa cada agenda: primer l’activitat fixa, després l’extra, en proporció al que cadascú pot assumir i segons especialitat, modalitat i centre prioritari.\n'
            '- **Gestió TD decideix**: accepta, canvia, comparteix o rebutja. L’eina comprova els canvis.\n'
            '- **Prepara** un correu per radiòleg i un calendari per centre. No envia res.')
        return
    _new_proposal(config, coverages, grab(up_prev) if up_prev else None)


main()
