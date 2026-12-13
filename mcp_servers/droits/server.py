"""Serveur MCP « droits » : règles, fiches, articles, bureaux. Aucun accès au dossier.

Lancer : python -m mcp_servers.droits.server   (SAWTI_MCP_TRANSPORT=stdio|streamable-http)
"""

from __future__ import annotations

import os

from mcp.server.mcpserver import MCPServer

from mcp_servers.common import lancer, refus_en_erreur_outil
from mcp_servers.droits.service import (
    DroitsService,
    PartieDeFiche,
    ResultatChercherArticle,
    ResultatChercherDroits,
    ResultatTrouverBureau,
)
from mcp_servers.rules import charger_catalogue
from mcp_servers.rules.models import PartieFiche, TypeBureau


def creer_serveur(service: DroitsService) -> MCPServer:
    mcp = MCPServer(
        "sawti-droits",
        instructions=(
            "Savoir juridique validé de Dalila. Ces outils sont la seule source sur les droits, "
            "les pièces, les bureaux et les articles de loi."
        ),
    )

    @mcp.tool()
    def chercher_droits(situation: dict[str, bool | int | str]) -> ResultatChercherDroits:
        """Lance le moteur de règles sur la situation confirmée.

        Renvoie pour chaque droit : eligible, non_eligible ou manque (avec les informations
        manquantes), la raison et la source, puis les informations à demander en priorité.
        """
        with refus_en_erreur_outil():
            return service.chercher_droits(situation)

    @mcp.tool()
    def lire_fiche(droit_id: str, partie: PartieFiche) -> PartieDeFiche:
        """Lit une partie d'une fiche validée, à dire telle quelle.

        Parties : c_est_quoi, es_tu_concernee, pieces, ou_aller, delai, ensuite.
        """
        with refus_en_erreur_outil():
            return service.lire_fiche(droit_id, partie)

    @mcp.tool()
    def chercher_article(question: str) -> ResultatChercherArticle:
        """Cite mot pour mot les articles de loi (Code du statut personnel…) liés à la question.

        question : quelques mots-clés EN FRANÇAIS (« garde des enfants », « pension alimentaire »).
        Ne conclut jamais sur un droit.
        """
        with refus_en_erreur_outil():
            return service.chercher_article(question)

    @mcp.tool()
    def trouver_bureau(type: TypeBureau, gouvernorat: str) -> ResultatTrouverBureau:
        """Bureaux d'un type donné (cnss, tribunal_premiere_instance, aide_judiciaire,
        action_sociale, association) dans un gouvernorat."""
        with refus_en_erreur_outil():
            return service.trouver_bureau(type, gouvernorat)

    return mcp


def main() -> None:
    demo = os.environ.get("SAWTI_ARTICLES_NON_VALIDES", "").lower() in ("1", "true", "oui")
    lancer(creer_serveur(DroitsService(charger_catalogue(), articles_non_valides=demo)))


if __name__ == "__main__":
    main()
