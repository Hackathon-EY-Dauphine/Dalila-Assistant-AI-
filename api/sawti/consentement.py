"""Consentement oral (point INPDP) : lu par le code, réponse comprise par le code, sans LLM.

Tant qu'elle n'a pas accepté la version courante de ``content/consentement.yaml``, aucun
propos n'est passé à l'agent. Le contrôle de sécurité (urgence, « efface tout ») reste
prioritaire : il est appliqué avant cette étape.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict

from mcp_servers.rules.loader import dossier_content_par_defaut
from mcp_servers.rules.models import ExpressionsFrDarija, Texte
from mcp_servers.rules.texte import trouver_expressions

Decision = Literal["oui", "non"] | None


class ConfigConsentement(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: str
    texte: Texte
    accepte: ExpressionsFrDarija
    refuse: ExpressionsFrDarija
    touche_oui: str
    touche_non: str
    merci: Texte
    refus: Texte
    redemander: Texte

    def decider(self, texte: str, touches: dict[str, str] | None = None) -> Decision:
        """« non » l'emporte sur « oui » (« لا، موش موافقة » contient « موافقة »)."""
        touches = touches or {}
        if texte == touches.get(self.touche_non):
            return "non"
        if texte == touches.get(self.touche_oui):
            return "oui"
        if trouver_expressions(texte, (*self.refuse.fr, *self.refuse.darija)):
            return "non"
        if trouver_expressions(texte, (*self.accepte.fr, *self.accepte.darija)):
            return "oui"
        return None


def charger_consentement(dossier: Path | None = None) -> ConfigConsentement:
    chemin = (dossier or dossier_content_par_defaut()) / "consentement.yaml"
    with chemin.open(encoding="utf-8") as f:
        return ConfigConsentement(**yaml.safe_load(f))
