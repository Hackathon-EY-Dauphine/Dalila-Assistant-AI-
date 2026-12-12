"""Serveur MCP « recherche » : extraits des sites officiels (liste blanche, index local).

Aucun accès au dossier, aucun appel réseau à la recherche (l'index est construit à part par
scripts/indexer_sources.py).

Lancer : python -m mcp_servers.recherche.server   (SAWTI_MCP_TRANSPORT=stdio|streamable-http)
"""

from __future__ import annotations

from pathlib import Path

from mcp.server.mcpserver import MCPServer

from mcp_servers.common import lancer, refus_en_erreur_outil
from mcp_servers.recherche.service import RechercheService, ResultatRecherche
from mcp_servers.rules import charger_catalogue
from sawti.config import get_settings


def creer_serveur(service: RechercheService) -> MCPServer:
    mcp = MCPServer(
        "sawti-recherche",
        instructions=(
            "Recherche hors catalogue sur les sites officiels tunisiens. Les extraits ne sont "
            "PAS validés par un juriste : toujours le dire, et proposer l'aide judiciaire."
        ),
    )

    @mcp.tool()
    def chercher_sources_officielles(question: str) -> ResultatRecherche:
        """Cherche dans les pages des sites officiels tunisiens (liste blanche), quand aucune
        fiche ne répond. La question, en français, ne doit contenir AUCUNE donnée personnelle
        (ni nom, ni numéro). Le résultat n'est pas validé : le dire, et proposer الإعانة العدلية.
        """
        with refus_en_erreur_outil():
            return service.chercher_sources_officielles(question)

    return mcp


def service_depuis_env() -> RechercheService:
    return RechercheService(charger_catalogue(), Path(get_settings().sawti_index_sources))


def main() -> None:
    lancer(creer_serveur(service_depuis_env()))


if __name__ == "__main__":
    main()
