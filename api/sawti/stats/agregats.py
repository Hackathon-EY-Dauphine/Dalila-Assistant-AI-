"""Agrégats pour l'écran ministère : lit UNIQUEMENT le schéma ``stats``.

Masquage :
- primaire : toute case < seuil (5) vaut ``None`` (« masqué ») ;
- secondaire : dans un groupe qui partitionne un total publié (ex. les gouvernorats d'un
  type), si UNE seule case est masquée, on masque aussi la plus petite case visible.
  Sinon « total - cases visibles » redonnerait la case masquée.
Limite connue : le croisement de plusieurs vues (jour x gouvernorat…) n'est pas audité ici
(contrôle de divulgation complet : phase 8).
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from sawti.dossier.models import Evenement, QuestionSansFiche
from sawti.stats.evenements import ConfigStats


class CaseType(BaseModel):
    type: str
    nombre: int | None


class CaseJour(BaseModel):
    jour: dt.date
    type: str
    nombre: int | None


class CaseDroit(BaseModel):
    droit_id: str
    nombre: int | None


class CaseGouvernorat(BaseModel):
    gouvernorat: str | None  # None = non renseigné
    type: str
    nombre: int | None


class CaseTranche(BaseModel):
    tranche_age: str | None
    type: str
    nombre: int | None


class Agregats(BaseModel):
    du: dt.date
    au: dt.date
    seuil_masquage: int
    types: dict[str, str]  # type -> libellé
    droits: dict[str, str]  # droit_id -> nom_fr
    totaux: list[CaseType]
    par_jour: list[CaseJour]
    par_droit: list[CaseDroit]
    par_gouvernorat: list[CaseGouvernorat]
    par_tranche_age: list[CaseTranche]


class QuestionFrequente(BaseModel):
    question_fr: str
    nombre: int
    dernier_jour: dt.date


class QuestionsSansFiche(BaseModel):
    du: dt.date
    au: dt.date
    questions: list[QuestionFrequente]  # les plus fréquentes d'abord


def lister_questions(s: Session, du: dt.date, au: dt.date, limite: int = 200) -> QuestionsSansFiche:
    q = QuestionSansFiche
    req = (
        select(q.question_fr, func.count(), func.max(q.jour))
        .where(q.jour >= du, q.jour <= au)
        .group_by(q.question_fr)
        .order_by(func.count().desc(), func.max(q.jour).desc())
        .limit(limite)
    )
    return QuestionsSansFiche(
        du=du,
        au=au,
        questions=[
            QuestionFrequente(question_fr=t, nombre=n, dernier_jour=j)
            for t, n, j in s.execute(req).all()
        ],
    )


class PeriodeInvalide(ValueError):
    pass


def masquer_groupe(comptes: Sequence[int], seuil: int) -> list[int | None]:
    """Masquage primaire puis secondaire d'un groupe de cases qui partitionne un total."""
    res: list[int | None] = [c if c >= seuil else None for c in comptes]
    if sum(r is None for r in res) == 1 and len(res) > 1:
        visibles = [i for i, r in enumerate(res) if r is not None]
        res[min(visibles, key=lambda i: comptes[i])] = None
    return res


def verifier_periode(du: dt.date, au: dt.date, config: ConfigStats) -> None:
    if du > au:
        raise PeriodeInvalide("« du » doit précéder « au »")
    if (au - du).days + 1 > config.duree_max_jours:
        raise PeriodeInvalide(f"période limitée à {config.duree_max_jours} jours")


def _compter(s: Session, du: dt.date, au: dt.date, *colonnes: Any) -> list[tuple[Any, ...]]:
    req = (
        select(*colonnes, func.count())
        .where(Evenement.jour >= du, Evenement.jour <= au)
        .group_by(*colonnes)
        .order_by(*colonnes)
    )
    return [tuple(r) for r in s.execute(req).all()]


def _par_type(lignes: list[tuple[Any, ...]], seuil: int) -> list[tuple[Any, ...]]:
    """Masque groupe par groupe ; la dernière colonne avant le compte est le type."""
    groupes: dict[str, list[tuple[Any, ...]]] = defaultdict(list)
    for ligne in lignes:
        groupes[ligne[-2]].append(ligne)
    sortie = []
    for groupe in groupes.values():
        masques = masquer_groupe([g[-1] for g in groupe], seuil)
        sortie += [(*g[:-1], m) for g, m in zip(groupe, masques, strict=True)]
    return sortie


def agreger(
    s: Session, du: dt.date, au: dt.date, config: ConfigStats, droits: dict[str, str]
) -> Agregats:
    verifier_periode(du, au, config)
    seuil = config.seuil_masquage
    E = Evenement

    totaux = [
        CaseType(type=t, nombre=n if n >= seuil else None) for t, n in _compter(s, du, au, E.type)
    ]
    par_jour = [
        CaseJour(jour=j, type=t, nombre=n)
        for j, t, n in _par_type(_compter(s, du, au, E.jour, E.type), seuil)
    ]
    lignes_droit = [
        (d, n)
        for d, t, n in _compter(s, du, au, E.droit_id, E.type)
        if t == "droit_eligible" and d is not None
    ]
    par_droit = [
        CaseDroit(droit_id=d, nombre=m)
        for (d, _), m in zip(
            lignes_droit, masquer_groupe([n for _, n in lignes_droit], seuil), strict=True
        )
    ]
    par_gouvernorat = [
        CaseGouvernorat(gouvernorat=g, type=t, nombre=n)
        for g, t, n in _par_type(_compter(s, du, au, E.gouvernorat, E.type), seuil)
    ]
    par_tranche = [
        CaseTranche(tranche_age=a, type=t, nombre=n)
        for a, t, n in _par_type(_compter(s, du, au, E.tranche_age, E.type), seuil)
    ]
    return Agregats(
        du=du,
        au=au,
        seuil_masquage=seuil,
        types=config.types,
        droits=droits,
        totaux=totaux,
        par_jour=par_jour,
        par_droit=par_droit,
        par_gouvernorat=par_gouvernorat,
        par_tranche_age=par_tranche,
    )
