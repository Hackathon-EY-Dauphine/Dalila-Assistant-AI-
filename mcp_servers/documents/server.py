"""Serveur MCP « documents » : lecture d'un courrier photographié. Aucun accès au dossier.

Configuration (.env, voir sawti.config) :
  SAWTI_DOCUMENTS_DIR          dossier des photos (partagé avec l'API qui les reçoit)
  SAWTI_DOCUMENTS_RETENTION_H  durée de conservation des photos, en heures (24)
  SAWTI_VISION_URL / _MODEL / _API_KEY / _EFFORT / _ATTENTE_MAX_S   modèle de vision

Lancer : python -m mcp_servers.documents.server   (SAWTI_MCP_TRANSPORT=stdio|streamable-http)
"""

from __future__ import annotations

from pathlib import Path

from mcp.server.mcpserver import MCPServer

from mcp_servers.common import lancer, refus_en_erreur_outil
from mcp_servers.documents.images import DepotDocuments
from mcp_servers.documents.service import DocumentsService, ResultatDocument
from mcp_servers.documents.vision import LecteurVision
from mcp_servers.rules import charger_catalogue
from sawti.config import get_settings


def creer_serveur(service: DocumentsService) -> MCPServer:
    mcp = MCPServer(
        "sawti-documents",
        instructions=(
            "Lecture d'un courrier photographié (jugement, convocation…). Dire l'explication "
            "telle quelle, les dates lues, et toujours l'avertissement : faire vérifier."
        ),
    )

    @mcp.tool()
    async def analyser_document(image_id: str) -> ResultatDocument:
        """Lit le courrier qu'elle vient d'envoyer en photo : type, dates, urgence.

        Dire l'explication telle quelle, puis les dates importantes, puis l'avertissement
        (« c'est ce que j'ai lu, fais-le vérifier »). Si ``urgent`` : le dire en premier.
        """
        with refus_en_erreur_outil():
            return await service.analyser_document(image_id)

    return mcp


def depot_depuis_env() -> DepotDocuments:
    s = get_settings()
    return DepotDocuments(Path(s.sawti_documents_dir), s.sawti_documents_retention_h)


def lecteur_depuis_env() -> LecteurVision:
    s = get_settings()
    return LecteurVision(
        url=s.sawti_vision_url,
        modele=s.sawti_vision_model,
        cle_api=s.sawti_vision_api_key.get_secret_value() if s.sawti_vision_api_key else None,
        effort=s.sawti_vision_effort,
        attente_max_s=s.sawti_vision_attente_max_s,
    )


def service_depuis_env() -> DocumentsService:
    return DocumentsService(charger_catalogue(), depot_depuis_env(), lecteur_depuis_env())


def main() -> None:
    lancer(creer_serveur(service_depuis_env()))


if __name__ == "__main__":
    main()
