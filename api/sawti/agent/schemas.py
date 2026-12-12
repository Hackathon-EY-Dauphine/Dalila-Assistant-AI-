"""Contrats partagés de l'agent (voir docs/AVANCEMENT.md §5)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ReponseAgent(BaseModel):
    """Sortie structurée de l'orchestrateur à chaque tour (PLAN §3.5)."""

    compris_fr: str = Field(description="Ce que tu as compris de son message, en français.")
    reponse_fr: str = Field(description="Ta réponse, en français (pour le vérificateur).")
    reponse_darija: str = Field(
        description="La même réponse en darija tunisienne, graphie arabe, sans mot français."
    )
    type: Literal["question", "confirmation", "information", "fin"]


class Verdict(BaseModel):
    accepte: bool
    motifs: list[str] = Field(default_factory=list)
