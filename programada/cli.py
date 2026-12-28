"""Línia d'ordres.

  python -m programada proposa --quadre Quadre_TD.xlsx --cobertures *.xlsx --setmanes 2027-01-11 -o Proposta.xlsx
  python -m programada valida  --quadre Quadre_TD.xlsx --proposta Proposta.xlsx -o Assignacio.xlsx --correus Correus.zip
  python -m programada plantilles -o plantilles
  python -m programada demo -o demo
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

from . import __version__
from .config_io import load_config
from .coverage_io import load_coverage, month_weeks, weekly_blocks
from .emails import build_zip
from .engine import make_plan
from .model import ERROR
from .normalize import iso_label, monday_of, parse_date
from .proposal import continue_from, read_proposal
from .validator import check, failures
from .writer import totals, write_plan


def _weeks(texts: list, known: list) -> list:
    """Dates (qualsevol dia de la setmana) o mesos ('2027-01'). Buit: la primera setmana amb demanda des d'avui."""
    out = set()
    for t in texts or []:
        d = parse_date(t)
        if d:
            out.add(monday_of(d))
        elif len(t) == 7 and t[4] == '-':
            out.update(month_weeks(dt.date(int(t[:4]), int(t[5:]), 1)))
        else:
            raise SystemExit(f"Setmana '{t}': escriu una data (2027-01-11) o un mes (2027-01).")
    if not out and known:
        out = {next((w for w in known if w >= monday_of(dt.date.today())), known[0])}
    return sorted(out)


def _report(plan, checks) -> int:
    t = totals(plan)
    print(f"{', '.join(iso_label(w) for w in plan.weeks)}: {t['assigned']} de {t['demand']} estudis assignats "
          f"({t['fixed']} de fixa, {t['extra']} d'extra), {t['pending']} pendents, {t['rads']} radiòlegs.")
    for w in checks:
        print(f"  {w.level}: {w.message} [{w.source}]")
    return 1 if failures(checks) else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='programada', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--version', action='version', version=__version__)
    sub = ap.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('proposa', help='proposta a partir del quadre i les cobertures')
    a.add_argument('--quadre', required=True)
    a.add_argument('--cobertures', nargs='+', required=True)
    a.add_argument('--setmanes', nargs='*', help='dates (2027-01-11) o mesos (2027-01)')
    a.add_argument('--anterior', help="assignació validada anterior: memòria, pendents i el que ja està validat")
    a.add_argument('--sense-fixos', action='store_true', help='no respecta la columna Radiòleg fix de les cobertures')
    a.add_argument('-o', '--sortida', default='Proposta.xlsx')
    v = sub.add_parser('valida', help="llegeix la proposta revisada, la comprova i prepara els correus")
    v.add_argument('--quadre', required=True)
    v.add_argument('--proposta', required=True)
    v.add_argument('-o', '--sortida', default='Assignacio.xlsx')
    v.add_argument('--correus', default='Correus.zip')
    for name, text in (('plantilles', 'plantilles buides'), ('demo', 'joc de dades fictici i la seva proposta')):
        s = sub.add_parser(name, help=text)
        s.add_argument('-o', '--sortida', default=name)
    args = ap.parse_args(argv)

    if args.cmd == 'plantilles':
        from .templates import config_workbook, coverage_workbook
        d = Path(args.sortida)
        d.mkdir(parents=True, exist_ok=True)
        config_workbook().save(d / 'Plantilla_Quadre_TD.xlsx')
        coverage_workbook().save(d / 'Plantilla_Cobertura.xlsx')
        print(f"Plantilles a {d}/")
        return 0
    if args.cmd == 'demo':
        import io
        from .demo import WEEKS, demo_config, demo_coverages
        d = Path(args.sortida)
        d.mkdir(parents=True, exist_ok=True)
        name, data = demo_config()
        (d / name).write_bytes(data)
        covs = demo_coverages()
        for raw, n in covs:
            (d / n).write_bytes(raw)
        cfg = load_config(io.BytesIO(data), name)
        cov = load_coverage(covs, cfg)
        plan = make_plan(cfg, WEEKS, weekly_blocks(cov, cfg, WEEKS), cov.warnings)
        checks = check(plan)
        write_plan(plan, d / 'DEMO_Proposta_gener_2027.xlsx', checks, cov.files)
        return _report(plan, checks)
    cfg = load_config(args.quadre)
    if any(w.level == ERROR for w in cfg.warnings):
        print('\n'.join(w.message for w in cfg.warnings if w.level == ERROR), file=sys.stderr)
        return 2
    if args.cmd == 'valida':
        plan = read_proposal(args.proposta, cfg, Path(args.proposta).name)
        checks = check(plan)
        write_plan(plan, args.sortida, checks)
        Path(args.correus).write_bytes(build_zip(plan))
        return _report(plan, checks)
    cov = load_coverage([(p, Path(p).name) for p in args.cobertures], cfg)
    weeks = _weeks(args.setmanes, cov.weeks())
    prev = read_proposal(args.anterior, cfg, Path(args.anterior).name) if args.anterior else None
    blocks, memory, notes = continue_from(prev, cfg, weekly_blocks(cov, cfg, weeks, not args.sense_fixos), weeks)
    if not blocks:
        print("Cap activitat en aquestes setmanes. Amb demanda: " + ', '.join(f"{w:%Y-%m-%d}" for w in cov.weeks()), file=sys.stderr)
        return 2
    plan = make_plan(cfg, weeks, blocks, cov.warnings + notes, memory)
    checks = check(plan)
    write_plan(plan, args.sortida, checks, cov.files)
    return _report(plan, checks)
