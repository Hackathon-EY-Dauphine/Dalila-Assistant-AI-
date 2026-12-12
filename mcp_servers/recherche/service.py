"""Recherche hors catalogue : extraits de pages officielles, jamais une réponse validée.

Garde-fous (code, pas LLM) :
- la question ne doit contenir aucune donnée personnelle reconnaissable (numéro, e-mail) ;
- seuls les passages de l'index local (liste blanche) sont renvoyés ;
- le résultat porte ``source_non_validee`` : le vérificateur exige alors une réponse
  prudente (formule de prudence + aide judiciaire gratuite).
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from mcp_servers.common import Refus
from mcp_servers.recherche.index import Index, Moteur, charger_index, termes
from mcp_servers.rules import Catalogue

MAX_QUESTION = 300
_CHIFFRES = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_PERSONNEL = (
    (re.compile(r"(?:\d[\s.-]?){8,}"), "un numéro (téléphone, carte d'identité…)"),
    (re.compile(r"\S+@\S+\.\S+"), "une adresse e-mail"),
    (re.compile(r"\+\s?216"), "un numéro de téléphone"),
)


def donnee_personnelle(question: str) -> str | None:
    """Nature de la donnée personnelle repérée dans la question, ou None."""
    q = question.translate(_CHIFFRES)
    return next((nature for motif, nature in _PERSONNEL if motif.search(q)), None)


class Source(BaseModel):
    titre: str
    url: str
    nom_site: str
    extrait: str


class AvertissementRecherche(BaseModel):
    fr: str
    darija: str


class ResultatRecherche(BaseModel):
    statut: Literal["trouve", "rien"]
    sources: list[Source]
    # True : information NON validée par un juriste -> réponse prudente obligatoire.
    source_non_validee: bool
    avertissement: AvertissementRecherche
    index_du: dt.date


class RechercheService:
    def __init__(self, catalogue: Catalogue, chemin_index: Path) -> None:
        self.catalogue = catalogue
        self.chemin_index = chemin_index
        self._moteur: Moteur | None = None
        self._date_fichier: float | None = None

    def _moteur_a_jour(self) -> Moteur:
        if not self.chemin_index.is_file():
            raise Refus("index des sources officielles absent : lancer scripts/indexer_sources.py")
        date = self.chemin_index.stat().st_mtime
        if self._moteur is None or date != self._date_fichier:
            index: Index = charger_index(self.chemin_index)
            # Défense en profondeur : un passage hors liste blanche n'est jamais servi.
            index.passages = [
                p
                for p in index.passages
                if any(s.domaine == p.domaine for s in self.catalogue.sites)
            ]
            self._moteur, self._date_fichier = Moteur(index), date
        return self._moteur

    def chercher_sources_officielles(self, question: str) -> ResultatRecherche:
        question = question.strip()
        if not question:
            raise Refus("question vide")
        if len(question) > MAX_QUESTION:
            raise Refus(f"question trop longue (> {MAX_QUESTION} caractères) : la résumer")
        if nature := donnee_personnelle(question):
            raise Refus(
                f"la question contient {nature} : la reformuler sans aucune donnée personnelle"
            )
        moteur = self._moteur_a_jour()
        nb_termes = len(set(termes(question)))
        minimum = min(2, nb_termes)
        sources = [
            Source(titre=p.titre, url=p.url, nom_site=p.nom_site, extrait=p.texte)
            for _, nb, p in moteur.chercher(question)
            if nb >= minimum
        ]
        av = self.catalogue.recherche.avertissement
        return ResultatRecherche(
            statut="trouve" if sources else "rien",
            sources=sources,
            source_non_validee=bool(sources),
            avertissement=AvertissementRecherche(fr=av.fr, darija=av.darija),
            index_du=moteur.index.cree_le.date(),
        )
