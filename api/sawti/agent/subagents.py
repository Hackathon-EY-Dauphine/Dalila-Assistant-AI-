"""Sous-agent juridique (PLAN §3.3), appelé par l'orchestrateur via ``deleguer_juridique``.

Il travaille dans son propre contexte et ne renvoie qu'un résumé court et structuré.
Garde-fou : la partie « droits » du résumé vient du moteur de règles (déterministe) ;
seule l'explication est rédigée par le LLM, et elle est écartée si elle contient un nombre
ou un droit que le moteur n'a pas renvoyé.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError

from sawti.agent.llm.base import LLM, LLMIndisponible, Message, OutilLLM
from sawti.agent.outils import BoiteOutils
from sawti.agent.verifier import Verificateur, nombres

SPEC_DELEGUER = OutilLLM(
    nom="deleguer_juridique",
    description=(
        "Demande au sous-agent juridique un bilan de la situation confirmée : quels droits "
        "sont possibles, lesquels sont exclus, et quelles informations demander ensuite."
    ),
    parametres={"type": "object", "properties": {}, "required": []},
)

_SYSTEME = (
    "Tu es le sous-agent juridique de Dalila. On te donne le résultat du moteur de règles. "
    "Écris en français, en 2 phrases au plus, ce qui est possible et quelle information "
    "demander en priorité. N'ajoute AUCUN droit, nombre, montant ou délai absent du résultat. "
    'Réponds en JSON : {"explication_fr": "..."}'
)


class _Explication(BaseModel):
    # extra=forbid -> additionalProperties: false, exigé par les schémas stricts (Groq).
    model_config = ConfigDict(extra="forbid")
    explication_fr: str


class SousAgentJuridique:
    def __init__(self, llm: LLM, outils: BoiteOutils, verificateur: Verificateur) -> None:
        self._llm = llm
        self._outils = outils
        self._verificateur = verificateur

    async def analyser(self, _arguments: dict[str, Any]) -> dict[str, Any]:
        resultat = await self._outils.chercher_droits()
        bilan: dict[str, Any] = {
            "droits": [
                {"droit_id": d["droit_id"], "nom_fr": d["nom_fr"], "statut": d["statut"]}
                for d in resultat["droits"]
            ],
            "a_demander": [i["cle"] for i in resultat["informations_manquantes"]][:3],
        }
        explication = await self._expliquer(resultat)
        if explication:
            bilan["explication_fr"] = explication
        return bilan

    async def _expliquer(self, resultat: dict[str, Any]) -> str | None:
        donnees = json.dumps(resultat, ensure_ascii=False)
        try:
            r = await self._llm.chat(
                _SYSTEME,
                [Message("user", donnees)],
                schema_sortie=_Explication.model_json_schema(),
            )
            texte = _Explication.model_validate_json(r.texte).explication_fr.strip()
        except (LLMIndisponible, ValidationError, ValueError):
            return None
        # L'explication ne doit rien ajouter au résultat du moteur.
        if self._verificateur.nombres_cites(texte) - nombres(donnees):
            return None
        ids = {d["droit_id"] for d in resultat["droits"]}
        cites = self._verificateur.droits_cites(texte)
        if cites - ids:
            return None
        return texte
