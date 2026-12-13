"""Assemblage de l'agent : LLM, clients MCP, vérificateur, contrôle de sécurité.

Les serveurs MCP sont joints par URL (SAWTI_MCP_*_URL, ex. en Docker) ou, à défaut,
lancés dans le même processus. Dans les deux cas l'agent passe par un vrai client MCP.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass

from mcp.client.client import Client

from mcp_servers.documents.server import creer_serveur as serveur_documents
from mcp_servers.documents.server import service_depuis_env as documents_depuis_env
from mcp_servers.documents.service import DocumentsService
from mcp_servers.dossier.server import creer_serveur as serveur_dossier
from mcp_servers.dossier.server import service_depuis_env
from mcp_servers.dossier.service import DossierService
from mcp_servers.droits.server import creer_serveur as serveur_droits
from mcp_servers.droits.service import DroitsService
from mcp_servers.recherche.server import creer_serveur as serveur_recherche
from mcp_servers.recherche.server import service_depuis_env as recherche_depuis_env
from mcp_servers.recherche.service import RechercheService
from mcp_servers.rules import Catalogue, charger_catalogue
from sawti.agent.llm import LLM, creer_llm
from sawti.agent.loop import EtatSession, Orchestrateur
from sawti.agent.outils import BoiteOutils
from sawti.agent.safety import ControleSecurite
from sawti.agent.subagents import SPEC_DELEGUER, SousAgentJuridique
from sawti.agent.verifier import Verificateur
from sawti.config import Settings


@dataclass
class Agent:
    orchestrateur: Orchestrateur
    dossier: Client
    droits: Client
    service_dossier: DossierService
    llm: LLM
    recherche: Client | None = None
    documents: Client | None = None

    async def nouvelle_session(
        self, telephone: str, empreinte_urgence: str | None = None, canal: str = "texte"
    ) -> tuple[EtatSession, BoiteOutils]:
        session_id = self.service_dossier.ouvrir_session(telephone, canal=canal)
        boite = BoiteOutils(self.dossier, self.droits, session_id, self.recherche, self.documents)
        await boite.preparer()
        sous_agent = SousAgentJuridique(self.llm, boite, self.orchestrateur.verificateur)
        boite.ajouter_outil_local(SPEC_DELEGUER, sous_agent.analyser)
        return EtatSession(session_id=session_id, empreinte_urgence=empreinte_urgence), boite


@asynccontextmanager
async def ouvrir_agent(
    settings: Settings,
    *,
    llm: LLM | None = None,
    catalogue: Catalogue | None = None,
    service_dossier: DossierService | None = None,
    service_recherche: RechercheService | None = None,
    service_documents: DocumentsService | None = None,
) -> AsyncIterator[Agent]:
    catalogue = catalogue or charger_catalogue()
    service_dossier = service_dossier or service_depuis_env()
    secret = settings.sawti_hmac_secret.get_secret_value() if settings.sawti_hmac_secret else ""
    if not secret:
        raise RuntimeError("SAWTI_HMAC_SECRET n'est pas défini")
    llm = llm or creer_llm(settings)

    dossier = Client(settings.sawti_mcp_dossier_url or serveur_dossier(service_dossier))
    droits = Client(
        settings.sawti_mcp_droits_url
        or serveur_droits(
            DroitsService(catalogue, articles_non_valides=settings.sawti_articles_non_valides)
        )
    )
    recherche = Client(
        settings.sawti_mcp_recherche_url
        or serveur_recherche(service_recherche or recherche_depuis_env())
    )
    documents = Client(
        settings.sawti_mcp_documents_url
        or serveur_documents(service_documents or documents_depuis_env())
    )
    async with AsyncExitStack() as pile:
        for client in (dossier, droits, recherche, documents):
            await pile.enter_async_context(client)
        orchestrateur = Orchestrateur(
            llm=llm,
            catalogue=catalogue,
            verificateur=Verificateur(catalogue, settings.sawti_verif_max_caracteres),
            controle=ControleSecurite(catalogue.securite, secret),
            max_outils=settings.sawti_max_tool_calls_per_turn,
        )
        yield Agent(orchestrateur, dossier, droits, service_dossier, llm, recherche, documents)
