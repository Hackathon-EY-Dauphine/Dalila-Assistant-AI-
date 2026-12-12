"""``GET /api/stats/agregats`` : écran ministère (contrat docs/AVANCEMENT.md §5.6).

Ne lit que le schéma ``stats``. Pas encore protégé par un rôle : les rôles (ministère,
juriste, admin…) arrivent en phase 8. À ne pas exposer hors démo d'ici là.
"""

from __future__ import annotations

import datetime as dt
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, sessionmaker

from mcp_servers.rules import charger_catalogue
from sawti.config import Settings, get_settings
from sawti.dossier.db import fabrique_sessions
from sawti.stats.agregats import (
    Agregats,
    PeriodeInvalide,
    QuestionsSansFiche,
    agreger,
    lister_questions,
    verifier_periode,
)
from sawti.stats.evenements import ConfigStats, charger_config_stats

routeur = APIRouter(prefix="/api/stats", tags=["stats"])


@lru_cache
def config_stats() -> ConfigStats:
    return charger_config_stats()


@lru_cache
def noms_des_droits() -> dict[str, str]:
    return {i: f.nom_fr for i, f in charger_catalogue().fiches.items()}


@lru_cache
def _sessions(url: str) -> sessionmaker[Session]:
    return fabrique_sessions(url)


def sessions_stats(settings: Annotated[Settings, Depends(get_settings)]) -> sessionmaker[Session]:
    if not settings.database_url:
        raise HTTPException(503, "base de données non configurée")
    return _sessions(settings.database_url)


@routeur.get("/agregats", response_model=Agregats)
def agregats(
    sessions: Annotated[sessionmaker[Session], Depends(sessions_stats)],
    config: Annotated[ConfigStats, Depends(config_stats)],
    du: Annotated[dt.date | None, Query(description="AAAA-MM-JJ, défaut : au - 29 j")] = None,
    au: Annotated[dt.date | None, Query(description="AAAA-MM-JJ, défaut : aujourd'hui")] = None,
) -> Agregats:
    au = au or dt.date.today()
    du = du or au - dt.timedelta(days=29)
    try:
        verifier_periode(du, au, config)
    except PeriodeInvalide as e:
        raise HTTPException(422, str(e)) from e
    with sessions() as s:
        return agreger(s, du, au, config, noms_des_droits())


@routeur.get("/questions-sans-fiche", response_model=QuestionsSansFiche)
def questions_sans_fiche(
    sessions: Annotated[sessionmaker[Session], Depends(sessions_stats)],
    config: Annotated[ConfigStats, Depends(config_stats)],
    du: Annotated[dt.date | None, Query(description="AAAA-MM-JJ, défaut : au - 29 j")] = None,
    au: Annotated[dt.date | None, Query(description="AAAA-MM-JJ, défaut : aujourd'hui")] = None,
) -> QuestionsSansFiche:
    """File des juristes : questions hors catalogue, sans identité, à transformer en fiches."""
    au = au or dt.date.today()
    du = du or au - dt.timedelta(days=29)
    try:
        verifier_periode(du, au, config)
    except PeriodeInvalide as e:
        raise HTTPException(422, str(e)) from e
    with sessions() as s:
        return lister_questions(s, du, au)
