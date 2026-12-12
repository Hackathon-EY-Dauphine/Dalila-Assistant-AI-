"""Contrôle de sécurité, appliqué par le code AVANT tout appel au LLM (< 5 ms).

- Phrase d'urgence : choisie par l'utilisatrice à l'inscription, stockée seulement en
  empreinte (HMAC de la phrase normalisée). Si elle la prononce, transfert immédiat.
- « Efface tout » : expressions listées dans content/securite.yaml.

L'urgence passe avant l'effacement.
"""

from __future__ import annotations

import hashlib
import hmac
from typing import Literal

from mcp_servers.rules.models import ConfigSecurite
from mcp_servers.rules.texte import jetons, trouver_expressions

Alerte = Literal["urgence", "effacer"] | None


def _hmac(secret: str, texte: str) -> str:
    return hmac.new(secret.encode(), texte.encode(), hashlib.sha256).hexdigest()


def empreinte_phrase(phrase: str, secret: str) -> str:
    """Empreinte stockée à l'inscription : « nombre_de_mots:hmac ». La phrase n'est jamais
    stockée en clair."""
    mots = jetons(phrase)
    if not mots:
        raise ValueError("phrase d'urgence vide")
    return f"{len(mots)}:{_hmac(secret, ' '.join(mots))}"


class ControleSecurite:
    def __init__(self, config: ConfigSecurite, secret: str) -> None:
        self._effacer = (*config.expressions_effacer.fr, *config.expressions_effacer.darija)
        self._secret = secret

    def phrase_urgence_dite(self, texte: str, empreinte: str) -> bool:
        try:
            n_str, attendu = empreinte.split(":", 1)
            n = int(n_str)
        except ValueError:
            return False
        mots = jetons(texte)
        return any(
            hmac.compare_digest(_hmac(self._secret, " ".join(mots[i : i + n])), attendu)
            for i in range(len(mots) - n + 1)
        )

    def controler(self, texte: str, empreinte_phrase_urgence: str | None = None) -> Alerte:
        if empreinte_phrase_urgence and self.phrase_urgence_dite(texte, empreinte_phrase_urgence):
            return "urgence"
        if trouver_expressions(texte, self._effacer):
            return "effacer"
        return None
