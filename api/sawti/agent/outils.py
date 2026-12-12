"""Pont entre le LLM et les serveurs MCP.

Ce que le LLM voit et ce qu'il ne voit pas :
- ``session_id`` : jamais dans les schémas montrés au LLM, injecté ici.
- ``chercher_droits`` : le LLM l'appelle sans argument ; la situation CONFIRMÉE est lue dans
  mcp-dossier et transmise à mcp-droits.
- ``lire_situation`` et ``effacer_dossier`` : pas exposés au LLM. L'effacement n'est déclenché
  que par le contrôle de sécurité (code).
"""

from __future__ import annotations

import copy
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from mcp.client.client import Client

from sawti.agent.llm.base import AppelOutil, OutilLLM

# Outils MCP montrés au LLM : (serveur, nom).
_EXPOSES_DOSSIER = ("enregistrer_situation", "programmer_rappel", "transferer_humain", "urgence")
_EXPOSES_DROITS = ("chercher_droits", "lire_fiche", "chercher_article", "trouver_bureau")
_INJECTES = ("session_id", "situation")
# Outils qui modifient le dossier : exécutés avant les lectures d'un même tour.
OUTILS_ECRITURE = frozenset(_EXPOSES_DOSSIER)


class ErreurOutil(Exception):
    pass


@dataclass
class TraceOutil:
    nom: str
    arguments: dict[str, Any]
    resultat: Any
    erreur: str | None
    duree_ms: float


def _schema_sans(schema: dict[str, Any], champs: tuple[str, ...]) -> dict[str, Any]:
    s = copy.deepcopy(schema)
    for c in champs:
        s.get("properties", {}).pop(c, None)
        if c in s.get("required", []):
            s["required"] = [r for r in s["required"] if r != c]
    s.pop("title", None)
    return s


async def appeler_mcp(client: Client, nom: str, arguments: dict[str, Any]) -> Any:
    r = await client.call_tool(nom, arguments)
    if r.is_error:
        texte = " ".join(getattr(c, "text", "") for c in r.content)
        raise ErreurOutil(texte.replace(f"Error executing tool {nom}: ", ""))
    return r.structured_content


OutilLocal = Callable[[dict[str, Any]], Awaitable[Any]]


class BoiteOutils:
    def __init__(self, dossier: Client, droits: Client, session_id: str) -> None:
        self.dossier = dossier
        self.droits = droits
        self.session_id = session_id
        self._specs: dict[str, OutilLLM] = {}
        self._serveur: dict[str, Client] = {}
        self._locaux: dict[str, OutilLocal] = {}

    async def preparer(self) -> None:
        for client, noms in ((self.dossier, _EXPOSES_DOSSIER), (self.droits, _EXPOSES_DROITS)):
            for t in (await client.list_tools()).tools:
                if t.name in noms:
                    self._serveur[t.name] = client
                    self._specs[t.name] = OutilLLM(
                        nom=t.name,
                        description=(t.description or "").strip(),
                        parametres=_schema_sans(dict(t.input_schema), _INJECTES),
                    )

    def ajouter_outil_local(self, spec: OutilLLM, fonction: OutilLocal) -> None:
        """Outil exécuté dans la boucle elle-même (ex. deleguer_juridique)."""
        self._specs[spec.nom] = spec
        self._locaux[spec.nom] = fonction

    def specs(self, noms: tuple[str, ...] | None = None) -> list[OutilLLM]:
        return [s for n, s in self._specs.items() if noms is None or n in noms]

    # -- appels directs (hors LLM) ---------------------------------------------------

    async def situation(self) -> dict[str, Any]:
        r = await appeler_mcp(self.dossier, "lire_situation", {"session_id": self.session_id})
        return dict(r["situation"])

    async def urgence(self) -> Any:
        return await appeler_mcp(self.dossier, "urgence", {"session_id": self.session_id})

    async def effacer(self) -> Any:
        return await appeler_mcp(self.dossier, "effacer_dossier", {"session_id": self.session_id})

    async def chercher_droits(self) -> Any:
        situation = await self.situation()
        return await appeler_mcp(self.droits, "chercher_droits", {"situation": situation})

    # -- appel demandé par le LLM ----------------------------------------------------

    async def executer(self, appel: AppelOutil) -> TraceOutil:
        debut = time.perf_counter()
        resultat: Any = None
        erreur: str | None = None
        try:
            if appel.erreur_arguments:
                raise ErreurOutil(appel.erreur_arguments)
            if appel.nom in self._locaux:
                resultat = await self._locaux[appel.nom](appel.arguments)
            elif appel.nom == "chercher_droits":
                resultat = await self.chercher_droits()
            elif appel.nom in self._serveur:
                args = {k: v for k, v in appel.arguments.items() if k not in _INJECTES}
                if appel.nom in _EXPOSES_DOSSIER:
                    args["session_id"] = self.session_id
                resultat = await appeler_mcp(self._serveur[appel.nom], appel.nom, args)
            else:
                raise ErreurOutil(f"outil inconnu : '{appel.nom}'")
        except ErreurOutil as e:
            erreur = str(e)
        return TraceOutil(
            nom=appel.nom,
            arguments=appel.arguments,
            resultat=resultat,
            erreur=erreur,
            duree_ms=(time.perf_counter() - debut) * 1000,
        )


def contenu_pour_llm(trace: TraceOutil) -> str:
    if trace.erreur:
        return json.dumps({"erreur": trace.erreur}, ensure_ascii=False)
    return json.dumps(trace.resultat, ensure_ascii=False)
