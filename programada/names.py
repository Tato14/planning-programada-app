"""Trobar radiòlegs i centres pel nom tal com l'escriu cadascú.

'Dra. Alpha', 'A. Alpha' o 'ALPHA' són Alpha, Anna; 'Epsilonn' (lletra de més) és Epsilon; 'IDI Demo Nord'
és 'Demo Nord'. Si un cognom és de dues persones, decideix qui pot fer aquella agenda i,
si encara no és clar, es demana el nom complet en lloc d'endevinar-lo."""
from __future__ import annotations

import difflib
import re
from typing import Callable, Optional

from .normalize import fold, norm_key, clean, centre_words

_TITLES = {'dr', 'dra', 'drs', 'doctor', 'doctora', 'sr', 'sra', 'td'}


def _toks(s) -> list:
    return [t for t in re.split(r'[^a-z]+', fold(s)) if t]


def _close(a: str, b: str) -> bool:
    if a == b:
        return True
    if len(a) >= 5 and (b.startswith(a) or a.startswith(b) and len(b) >= 5):
        return True
    return min(len(a), len(b)) >= 5 and difflib.SequenceMatcher(None, a, b).ratio() >= 0.84


class NameIndex:
    def __init__(self, rads: dict):
        self.rads = list(rads.values())
        self.by_key = {**{norm_key(r.name): r for r in self.rads}, **{r.key: r for r in self.rads}}

    @staticmethod
    def _split(r) -> tuple:
        if ',' in r.name:
            sur, giv = r.name.split(',', 1)
        else:
            parts = r.name.split()
            sur, giv = (' '.join(parts[1:]) or parts[0], parts[0]) if parts else ('', '')
        return _toks(sur), _toks(giv)

    def candidates(self, text) -> list:
        k = norm_key(text)
        if k in self.by_key:
            return [self.by_key[k]]
        toks = [t for t in _toks(text) if t not in _TITLES]
        long_ = [t for t in toks if len(t) > 2]
        inits = {c for t in toks if len(t) <= 2 for c in t}
        if not long_:                            # cognoms de dues lletres ('Dr. Pi', 'Bo'): només si és exacte
            return [r for r in self.rads if any(len(t) == 2 and t in self._split(r)[0] for t in toks)]
        out = []
        for r in self.rads:
            sur, giv = self._split(r)
            if not all(any(_close(t, x) or (len(x) <= 2 and t[0] in x) for x in sur + giv) for t in long_):
                continue                         # 'Susanna Alpha' casa amb 'Alpha, S' 
            if not any(any(_close(t, x) for x in sur) for t in long_):
                continue
            exact = all(any(t == x for x in sur + giv) for t in long_)
            init_ok = not inits or not giv or bool(inits & {g[0] for g in giv})
            first = bool(sur) and any(_close(t, sur[0]) for t in long_)
            out.append((exact, init_ok, first, r))
        if any(o[2] for o in out):
            out = [o for o in out if o[2]]       # 'Sigma' és Sigma Alpha abans que Beta Sigma
        if any(o[1] for o in out):
            out = [o for o in out if o[1]]
        if any(o[0] for o in out):
            out = [o for o in out if o[0]]
        return [o[3] for o in out]

    def find(self, text, prefer: Optional[Callable] = None) -> tuple:
        """(radiòleg o None, nota). prefer(r) filtra quan un cognom és de més d'una persona."""
        c = self.candidates(text)
        if not c:
            return None, f"'{clean(text)}' no és al quadre de radiòlegs"
        if len(c) > 1 and prefer:
            f = [r for r in c if prefer(r)]
            if len(f) == 1:
                return f[0], f"'{clean(text)}': {f[0].name} (l'altre cognom igual no fa aquesta activitat)"
            c = f or c
        if len(c) == 1:
            return c[0], ''
        return None, f"'{clean(text)}' pot ser {' o '.join(r.name for r in c[:4])}: escriu el nom complet"

    def in_text(self, text) -> list:
        """Radiòlegs esmentats en un text lliure, per ordre d'aparició ('Alpha, Beta, Gamma')."""
        out = []
        for m in re.finditer(r'(?:[A-Za-zÀ-ÿ]{1,2}\.\s*)?[A-Za-zÀ-ÿ]{4,}(?:\s+[A-Za-zÀ-ÿ]{4,})?', str(text or '')):
            text_, parts = m.group(0), m.group(0).split()
            found = self.candidates(text_)
            for chunk in ([] if found or len(parts) < 2 else [parts[0], parts[-1]]):
                found = found + self.candidates(chunk)
            out += [r for r in found if r not in out]
        return out


_SYN = {'mayo': 'maig', 'plataforma': 'plataforma'}


def _cw(s) -> frozenset:
    return frozenset(_SYN.get(w, w) for w in centre_words(s))


class CentreIndex:
    def __init__(self, centres: dict):
        self.centres = centres
        self.alias = []
        for c in centres.values():
            for a in [c.name] + list(c.aliases):
                w = _cw(a)
                if w:
                    self.alias.append((w, c.key))
            if fold(c.entry).startswith('plataf'):
                self.alias.append((frozenset({'plataforma'}), c.key))

    def find(self, text) -> Optional[str]:
        """Clau del centre, o None."""
        w = _cw(text)
        if not w:
            return None
        best = None
        for aw, key in self.alias:
            if aw == w or aw <= w or (w <= aw and len(w) >= 1):
                score = (aw == w, len(aw & w), -len(aw ^ w))
                if best is None or score > best[0]:
                    best = (score, key)
        return best[1] if best else None
