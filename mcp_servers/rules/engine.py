"""Moteur de règles déterministe.

Logique à trois valeurs : vrai, faux, ou inconnu (une clé manque dans la situation).
- ``tout``     : faux si une condition est fausse ; sinon inconnu si une est inconnue ; sinon vrai.
- ``un_parmi`` : vrai si une condition est vraie ; sinon inconnu si une est inconnue ; sinon faux.
Résultat d'une règle : vrai -> eligible, faux -> non_eligible, inconnu -> manque [clés].
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from mcp_servers.rules.models import (
    Condition,
    Feuille,
    Regle,
    ResultatDroit,
    Statut,
    Tout,
    Valeur,
)

Situation = Mapping[str, Valeur]


@dataclass(frozen=True)
class _Eval:
    etat: bool | None  # None = inconnu
    manque: frozenset[str] = field(default_factory=frozenset)
    raisons: tuple[str, ...] = ()


def _meme_valeur(a: object, b: object) -> bool:
    # True == 1 en Python : on compare aussi les types.
    return type(a) is type(b) and a == b


def _entier(v: object) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _evaluer_feuille(f: Feuille, situation: Situation) -> _Eval:
    if f.cle not in situation:
        return _Eval(None, frozenset({f.cle}))
    v = situation[f.cle]
    ops = f.ops
    ok = True
    if ops.egal is not None:
        ok &= _meme_valeur(v, ops.egal)
    if ops.dans is not None:
        ok &= any(_meme_valeur(v, x) for x in ops.dans)
    n = _entier(v)
    if ops.min is not None:
        ok &= n is not None and n >= ops.min
    if ops.max is not None:
        ok &= n is not None and n <= ops.max
    return _Eval(True, raisons=(f"{f.cle} = {v}",)) if ok else _Eval(False)


def evaluer_condition(condition: Condition, situation: Situation) -> _Eval:
    if isinstance(condition, Feuille):
        return _evaluer_feuille(condition, situation)

    est_tout = isinstance(condition, Tout)
    enfants = condition.tout if isinstance(condition, Tout) else condition.un_parmi
    evals = [evaluer_condition(c, situation) for c in enfants]
    vrais = [e for e in evals if e.etat is True]
    inconnus = [e for e in evals if e.etat is None]

    if est_tout:
        if any(e.etat is False for e in evals):
            return _Eval(False)
        if inconnus:
            return _Eval(None, frozenset().union(*(e.manque for e in inconnus)))
        return _Eval(True, raisons=tuple(r for e in vrais for r in e.raisons))

    if vrais:
        return _Eval(True, raisons=tuple(r for e in vrais for r in e.raisons))
    if inconnus:
        return _Eval(None, frozenset().union(*(e.manque for e in inconnus)))
    return _Eval(False)


def evaluer_regle(regle: Regle, situation: Situation) -> ResultatDroit:
    e = evaluer_condition(regle.quand, situation)
    statut = {True: Statut.ELIGIBLE, False: Statut.NON_ELIGIBLE, None: Statut.MANQUE}[e.etat]
    return ResultatDroit(
        droit_id=regle.id,
        statut=statut,
        manque=tuple(sorted(e.manque)),
        raisons=e.raisons,
        source=regle.source,
        statut_reel=regle.statut_reel,
        regle_version=regle.version,
        urgence=regle.urgence,
    )


def chercher_droits(regles: Iterable[Regle], situation: Situation) -> list[ResultatDroit]:
    """Évalue toutes les règles ; les plus urgentes d'abord."""
    resultats = [evaluer_regle(r, situation) for r in regles]
    return sorted(resultats, key=lambda r: (r.urgence, r.droit_id))
