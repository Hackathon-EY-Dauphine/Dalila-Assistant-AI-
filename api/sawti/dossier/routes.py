"""Accès au dossier (contrat docs/AVANCEMENT.md §5.8).

- ``GET /api/me/dossier`` : l'utilisatrice lit SON dossier avec son numéro et son code à
  4 chiffres (en-têtes ``X-Telephone`` et ``X-Code``, jamais dans l'URL : pas de trace dans
  les journaux du serveur web). Même réponse pour un numéro inconnu et un code faux ;
  blocage après N essais faux. Chaque lecture et chaque échec est journalisé.
- ``GET /api/admin/journal`` : journal des accès, sans contenu (rôle admin).

Aucun jeton du personnel (ministère, juriste…) n'ouvre un dossier.
"""

from __future__ import annotations

import asyncio
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query

from mcp_servers.dossier.service import (
    CodeBloque,
    CodeRefuse,
    DossierLu,
    DossierService,
    EntreeJournal,
)
from sawti.acces import Role, exiger_role
from sawti.config import Settings, get_settings

routeur = APIRouter(tags=["dossier"])


@lru_cache
def _service(url: str) -> DossierService:
    from mcp_servers.dossier.server import service_depuis_env

    return service_depuis_env()


def service_dossier(settings: Annotated[Settings, Depends(get_settings)]) -> DossierService:
    if not settings.database_url:
        raise HTTPException(503, "base de données non configurée")
    return _service(settings.database_url)


@routeur.get("/api/me/dossier", response_model=DossierLu)
async def mon_dossier(
    service: Annotated[DossierService, Depends(service_dossier)],
    x_telephone: Annotated[str, Header()],
    x_code: Annotated[str, Header()],
) -> DossierLu:
    try:
        return await asyncio.to_thread(service.lire_dossier, x_telephone, x_code)
    except CodeBloque:
        raise HTTPException(429, "trop d'essais : réessayer plus tard") from None
    except CodeRefuse:
        raise HTTPException(401, "numéro ou code incorrect") from None


@routeur.get("/api/admin/journal", response_model=list[EntreeJournal])
def journal(
    _role: Annotated[Role, Depends(exiger_role("admin"))],
    service: Annotated[DossierService, Depends(service_dossier)],
    limite: Annotated[int, Query(ge=1, le=1000)] = 200,
) -> list[EntreeJournal]:
    return service.journal(limite)
