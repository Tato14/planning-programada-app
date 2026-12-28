"""Correus als radiòlegs, un cop Gestió TD ha validat l'assignació.

Un correu per radiòleg amb l'activitat fixa i l'extra separades: per agendes als centres de SAP i
per nombre d'estudis a la plataforma, el RIS i RM3. Es generen com a esborranys .eml (amb
X-Unsent, l'Outlook els obre a punt de revisar i enviar) i com a taula d'Excel per automatitzar-ne
l'enviament amb Power Automate. L'eina no envia res."""
from __future__ import annotations

import datetime as dt
import html
import io
import re
import zipfile
from collections import defaultdict
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formatdate

import openpyxl

from .model import Plan, FIXA, EXTRA
from .normalize import FRANJA_ORDER, fold, iso_label
from .writer import table


WHERE = {'sap': 'al SAP del centre', 'ris': 'al RIS', 'plataf': 'a la plataforma de TD'}      # segons Entrada, a Centres


@dataclass
class Message:
    rad: str
    name: str
    to: str
    subject: str
    text: str
    html: str
    n: int
    n_extra: int


def _span(plan: Plan) -> str:
    a, b = min(plan.weeks), max(plan.weeks) + dt.timedelta(days=6)
    return f"{a:%d/%m} al {b:%d/%m/%Y}"


def _greeting(name: str) -> str:
    given = name.split(',', 1)[1].strip() if ',' in name else name
    return given if len(given) > 2 and not re.fullmatch(r'[A-Z. ]{1,4}', given) else name.split(',')[0]


def _items(plan: Plan) -> dict:
    """{radiòleg: {setmana: {'Fixa'|'Extra': [(bloc, assignació, estudis)]}}}."""
    bm, out = plan.blocks_by_id(), defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    for a in plan.assignments:
        b = bm[a.block_id]
        if b.divisible:                                     # un volum es pot separar en fixa i extra
            for kind, n in ((FIXA, a.n - a.n_extra), (EXTRA, a.n_extra)):
                if n:
                    out[a.rad][b.week][kind].append((b, a, n))
        else:
            out[a.rad][b.week][a.kind].append((b, a, a.n))
    for weeks in out.values():
        for kinds in weeks.values():
            for rows in kinds.values():
                rows.sort(key=lambda t: (t[0].date or dt.date.max, FRANJA_ORDER.get(t[0].franja, 9), t[0].centre_name))
    return out


def _cells(cfg, b, a, n) -> list:
    what = ' '.join(x for x in (b.mod, b.organ_label()) if x)
    entry = cfg.centres[b.centre].entry if b.centre in cfg.centres else ''
    where = WHERE.get(fold(entry)[:6], entry)
    if b.divisible:
        return ['Durant la setmana', '', b.centre_name, '', what, f"{n} estudis", where]
    note = f" ({a.n_extra} d'extra)" if 0 < a.n_extra < a.n and a.kind == FIXA else f" ({a.n - a.n_extra} de fixa)" if 0 < a.n_extra < a.n else ''
    part = '' if a.n == b.n else f", part d'una agenda de {b.n}"
    return [b.when(), b.franja, b.centre_name, b.room, what, f"{n} estudis{note}{part}", where]


def messages(plan: Plan) -> list:
    cfg, out = plan.config, []
    for k, weeks in sorted(_items(plan).items(), key=lambda kv: fold(cfg.radiologists[kv[0]].name if kv[0] in cfg.radiologists else kv[0])):
        r = cfg.radiologists.get(k)
        name = r.name if r else k
        subject = f"Activitat programada TD · {'setmana del' if len(plan.weeks) == 1 else 'setmanes del'} {_span(plan)}"
        intro = f"Aquesta és la teva activitat programada de Telediagnòstic, {'setmana del' if len(plan.weeks) == 1 else 'setmanes del'} {_span(plan)}."
        text = [f"Bon dia, {_greeting(name)},", '', intro, '']
        page = [f"<p>Bon dia, {html.escape(_greeting(name))},</p><p>{html.escape(intro)}</p>"]
        n = n_extra = 0
        notes = []
        for w in sorted(weeks):
            if len(plan.weeks) > 1:
                text += [f"SETMANA {iso_label(w)}", '']
                page.append(f"<h3 style='color:#1f4e79;margin:18px 0 4px'>Setmana {iso_label(w)}</h3>")
            for kind, title in ((FIXA, 'Activitat fixa'), (EXTRA, 'Activitat extra')):
                rows = weeks[w].get(kind)
                if not rows:
                    continue
                text.append(title)
                body = []
                for b, a, m in rows:
                    c = _cells(cfg, b, a, m)
                    text.append('- ' + ' · '.join(x for x in c if x))
                    body.append('<tr>' + ''.join(f"<td style='padding:3px 10px 3px 0;border-bottom:1px solid #ddd'>{html.escape(x)}</td>" for x in c) + '</tr>')
                    n += m
                    n_extra += m if b.divisible and kind == EXTRA else 0 if b.divisible else a.n_extra
                    if b.protocol:
                        notes.append(f"{b.centre_name}, {b.when()}: cal protocol·litzar els estudis abans.")
                    for f in a.flags:
                        if f.startswith('la part de'):
                            notes.append(f"{b.centre_name}, {b.when()}: {f}.")
                    if b.notes and not b.divisible:
                        notes.append(f"{b.centre_name}, {b.when()}: observació del centre, «{b.notes.strip('() ')}».")
                text.append('')
                page.append(f"<p style='margin:10px 0 2px'><b>{title}</b></p><table style='border-collapse:collapse;font-size:13px'>{''.join(body)}</table>")
        notes = list(dict.fromkeys(notes))
        if notes:
            text += ['A tenir en compte'] + [f"- {x}" for x in notes] + ['']
            page.append("<p style='margin:14px 0 2px'><b>A tenir en compte</b></p><ul>" + ''.join(f"<li>{html.escape(x)}</li>" for x in notes) + '</ul>')
        end = [f"Total: {n} estudis" + (f", {n_extra} d'extra." if n_extra else '.'),
               "Cada estudi s'ha d'informar en un màxim de 14 dies; pots fer-ho en l'horari que et vagi bé.",
               "Si no pots assumir alguna part, respon aquest correu al més aviat possible i ho reassignarem."]
        text += end + ['', 'Gràcies,', cfg.params.signature]
        page += [f"<p>{html.escape(x)}</p>" for x in end] + [f"<p>Gràcies,<br>{html.escape(cfg.params.signature)}</p>"]
        out.append(Message(k, name, r.email if r else '', subject, '\n'.join(text),
                           "<html><body style='font-family:Segoe UI,Arial,sans-serif;font-size:14px'>" + '\n'.join(page) + '</body></html>', n, n_extra))
    return out


def eml(m: Message, reply_to: str = '') -> bytes:
    msg = EmailMessage()
    if m.to:
        msg['To'] = m.to
    if reply_to:
        msg['Reply-To'] = reply_to
    msg['Subject'] = m.subject
    msg['Date'] = formatdate(localtime=True)
    msg['X-Unsent'] = '1'
    msg.set_content(m.text)
    msg.add_alternative(m.html, subtype='html')
    return msg.as_bytes()


README = """Esborranys dels correus als radiòlegs.

- Obre cada .eml amb l'Outlook d'escriptori: s'obre com un missatge nou, a punt de revisar i enviar.
- Correus.xlsx té els mateixos correus en una taula (tCorreus), per enviar-los amb Power Automate
  ("List rows present in a table" i "Send an email from a shared mailbox").
- Els que no tenen adreça al quadre surten sense destinatari i amb el nom marcat a la taula.
"""


def build_zip(plan: Plan) -> bytes:
    ms, buf, used = messages(plan), io.BytesIO(), set()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for m in ms:
            base = re.sub(r'[^a-z0-9]+', '_', fold(m.name)).strip('_') or 'radioleg'
            name, i = base, 2
            while name in used:
                name, i = f"{base}_{i}", i + 1
            used.add(name)
            z.writestr(f"{name}.eml", eml(m, plan.config.params.reply_to))
        wb = openpyxl.Workbook()
        wb.active.title = 'Correus'
        table(wb.active, 'tCorreus', ['Radiòleg', 'Correu', 'Assumpte', 'Estudis', "D'extra", 'CosHTML', 'CosText'],
              [[m.name, m.to or 'SENSE ADREÇA', m.subject, m.n, m.n_extra, m.html, m.text] for m in ms],
              widths={'CosHTML': 30, 'CosText': 60})
        x = io.BytesIO()
        wb.save(x)
        z.writestr('Correus.xlsx', x.getvalue())
        z.writestr('LLEGEIX-ME.txt', README.encode('utf-8'))
    return buf.getvalue()
