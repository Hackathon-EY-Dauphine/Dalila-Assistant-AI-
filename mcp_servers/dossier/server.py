"""Serveur MCP « dossier » : la seule porte d'écriture vers le dossier de l'utilisatrice.

Lancer : python -m mcp_servers.dossier.server   (SAWTI_MCP_TRANSPORT=stdio|streamable-http)
"""

from __future__ import annotations

import datetime as dt

from mcp.server.mcpserver import MCPServer

from mcp_servers.common import lancer, refus_en_erreur_outil
from mcp_servers.dossier.service import (
    DossierEfface,
    DossierService,
    RappelProgramme,
    SituationActuelle,
    SituationEnregistree,
    TransfertDemande,
    UrgenceDeclenchee,
)
from mcp_servers.rules import charger_catalogue
from sawti.config import get_settings
from sawti.dossier.crypto import Chiffreur
from sawti.dossier.db import fabrique_sessions


def creer_serveur(service: DossierService) -> MCPServer:
    mcp = MCPServer(
        "sawti-dossier",
        instructions="Dossier de l'utilisatrice. Le session_id est fourni par la boucle d'agent.",
    )

    @mcp.tool()
    def enregistrer_situation(
        session_id: str, cle: str, valeur: bool | int | str
    ) -> SituationEnregistree:
        """Note une information que l'utilisatrice a CONFIRMÉE. Clés et valeurs d'une liste
        fermée (statut_marital, nb_enfants, pension_payee, jugement_pension, …)."""
        with refus_en_erreur_outil():
            return service.enregistrer_situation(session_id, cle, valeur)

    @mcp.tool()
    def lire_situation(session_id: str) -> SituationActuelle:
        """Renvoie la situation confirmée de l'utilisatrice."""
        with refus_en_erreur_outil():
            return service.lire_situation(session_id)

    @mcp.tool()
    def programmer_rappel(session_id: str, date: dt.date, motif: str) -> RappelProgramme:
        """Programme un rappel téléphonique à une date (AAAA-MM-JJ, dans l'année à venir)."""
        with refus_en_erreur_outil():
            return service.programmer_rappel(session_id, date, motif)

    @mcp.tool()
    def transferer_humain(session_id: str, motif: str) -> TransfertDemande:
        """Passe la main à une personne. Toujours disponible."""
        with refus_en_erreur_outil():
            return service.transferer_humain(session_id, motif)

    @mcp.tool()
    def urgence(session_id: str) -> UrgenceDeclenchee:
        """Danger immédiat : transfert vers le numéro d'urgence. Ne pas changer de ton."""
        with refus_en_erreur_outil():
            return service.urgence(session_id)

    @mcp.tool()
    def effacer_dossier(session_id: str) -> DossierEfface:
        """« Efface tout » : supprime tout le dossier. Irréversible."""
        with refus_en_erreur_outil():
            return service.effacer_dossier(session_id)

    return mcp


def service_depuis_env() -> DossierService:
    s = get_settings()
    if not s.database_url:
        raise RuntimeError("DATABASE_URL n'est pas défini")
    return DossierService(
        sessions=fabrique_sessions(s.database_url),
        chiffreur=Chiffreur(
            s.sawti_db_encryption_key.get_secret_value() if s.sawti_db_encryption_key else None
        ),
        hmac_secret=s.sawti_hmac_secret.get_secret_value() if s.sawti_hmac_secret else None,
        catalogue=charger_catalogue(),
        essais_code_max=s.sawti_code_essais_max,
        blocage_code=dt.timedelta(minutes=s.sawti_code_blocage_min),
    )


def main() -> None:
    lancer(creer_serveur(service_depuis_env()))


if __name__ == "__main__":
    main()
