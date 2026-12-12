"""``POST /api/documents`` : reçoit la photo d'un courrier, renvoie son ``image_id``.

Corps de la requête : l'image elle-même (PNG ou JPEG), pas de formulaire. Taille limitée en
lisant le flux ; format reconnu aux premiers octets ; métadonnées (GPS…) retirées avant
stockage ; photos effacées après SAWTI_DOCUMENTS_RETENTION_H heures.
Données FICTIVES uniquement pour la démo.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from mcp_servers.common import Refus
from mcp_servers.documents.images import TAILLE_MAX, DepotDocuments
from sawti.config import Settings, get_settings

routeur = APIRouter(prefix="/api/documents", tags=["documents"])


class DocumentDepose(BaseModel):
    image_id: str


def depot(settings: Annotated[Settings, Depends(get_settings)]) -> DepotDocuments:
    return DepotDocuments(Path(settings.sawti_documents_dir), settings.sawti_documents_retention_h)


@routeur.post("", status_code=201, response_model=DocumentDepose)
async def deposer(
    request: Request, depot: Annotated[DepotDocuments, Depends(depot)]
) -> DocumentDepose:
    morceaux = bytearray()
    async for m in request.stream():
        morceaux += m
        if len(morceaux) > TAILLE_MAX:
            raise HTTPException(413, f"image trop lourde (> {TAILLE_MAX // (1024 * 1024)} Mo)")
    try:
        image_id = await asyncio.to_thread(depot.deposer, bytes(morceaux))
    except Refus as e:
        raise HTTPException(415, str(e)) from e
    return DocumentDepose(image_id=image_id)
