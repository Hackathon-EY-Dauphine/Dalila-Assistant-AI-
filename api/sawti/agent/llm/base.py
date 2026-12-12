"""Interface LLM (PLAN §3.4) : tout le reste du code ne connaît que ``LLM.chat()``.

Implémentations : ``compatible.py`` (Ollama, Groq, Gemini… via l'API « compatible OpenAI »),
et plus tard ``claude.py`` (SDK officiel ``anthropic``).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol


class LLMIndisponible(RuntimeError):
    """Le LLM ne répond pas (réseau, serveur arrêté, quota…)."""


@dataclass(frozen=True)
class AppelOutil:
    id: str
    nom: str
    arguments: dict[str, Any]
    erreur_arguments: str | None = None  # arguments illisibles renvoyés par le modèle


@dataclass(frozen=True)
class Message:
    role: Literal["user", "assistant", "tool"]
    contenu: str = ""
    appels: tuple[AppelOutil, ...] = ()  # assistant : outils demandés
    appel_id: str | None = None  # tool : à quel appel ce résultat répond
    nom_outil: str | None = None


@dataclass(frozen=True)
class OutilLLM:
    nom: str
    description: str
    parametres: dict[str, Any]  # schéma JSON des arguments


@dataclass(frozen=True)
class ReponseLLM:
    texte: str
    appels: tuple[AppelOutil, ...] = ()
    raison_arret: str = ""
    duree_ms: float = 0.0
    usage: dict[str, int] = field(default_factory=dict)


class LLM(Protocol):
    nom: str

    async def chat(
        self,
        system: str,
        messages: Sequence[Message],
        outils: Sequence[OutilLLM] = (),
        schema_sortie: dict[str, Any] | None = None,
    ) -> ReponseLLM:
        """Un appel au modèle. ``schema_sortie`` impose une réponse JSON (sans outils)."""
        ...
