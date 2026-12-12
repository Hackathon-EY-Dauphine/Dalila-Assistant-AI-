"""Index local des sites officiels et recherche plein texte (BM25), sans appel réseau.

L'index est un fichier JSON écrit par ``scripts/indexer_sources.py`` : des passages de
pages prises UNIQUEMENT sur les domaines de ``content/sites_officiels.yaml``. Une question
ne quitte donc jamais la machine, et la liste blanche est garantie par le code.
"""

from __future__ import annotations

import datetime as dt
import math
import re
from collections import Counter
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from mcp_servers.rules.texte import termes_de_recherche

# Mots trop fréquents pour départager des passages (fr et darija/arabe, déjà normalisés).
_VIDES = frozenset(
    [
        "le",
        "la",
        "les",
        "de",
        "des",
        "du",
        "un",
        "une",
        "et",
        "ou",
        "a",
        "au",
        "aux",
        "en",
        "dans",
        "pour",
        "par",
        "sur",
        "avec",
        "est",
        "sont",
        "ce",
        "cette",
        "qui",
        "que",
        "quoi",
        "quel",
        "quelle",
        "comment",
        "est-ce",
        "il",
        "elle",
        "on",
        "je",
        "tu",
        "nous",
        "vous",
        "ils",
        "pas",
        "ne",
        "plus",
        "في",
        "من",
        "على",
        "عن",
        "مع",
        "هذا",
        "هذه",
        "هذي",
        "اللي",
        "الي",
        "او",
        "و",
        "يا",
        "ما",
        "شنوه",
        "كيفاش",
        "باش",
        "متاع",
        "فما",
    ]
)
TAILLE_PASSAGE = 450  # caractères


class Passage(BaseModel):
    model_config = ConfigDict(frozen=True)
    url: str
    domaine: str
    nom_site: str
    titre: str
    texte: str


class Index(BaseModel):
    cree_le: dt.datetime
    passages: list[Passage]


def termes(texte: str) -> list[str]:
    return [t for t in termes_de_recherche(texte) if len(t) >= 3 and t not in _VIDES]


def decouper(texte: str, taille: int = TAILLE_PASSAGE) -> list[str]:
    """Passages d'environ ``taille`` caractères, coupés entre deux phrases."""
    phrases = [p.strip() for p in re.split(r"(?<=[.!?؟\n])\s+", texte) if p.strip()]
    passages: list[str] = []
    courant = ""
    for p in phrases:
        if courant and len(courant) + len(p) > taille:
            passages.append(courant)
            courant = ""
        courant = f"{courant} {p}".strip()
    if courant:
        passages.append(courant)
    return [p[: taille * 2] for p in passages]


def charger_index(chemin: Path) -> Index:
    return Index.model_validate_json(chemin.read_text(encoding="utf-8"))


class Moteur:
    """BM25 sur les passages (titre de la page compris)."""

    def __init__(self, index: Index, k1: float = 1.5, b: float = 0.75) -> None:
        self.index = index
        self._k1, self._b = k1, b
        self._docs = [Counter(termes(f"{p.titre} {p.texte}")) for p in index.passages]
        self._longueurs = [sum(d.values()) for d in self._docs]
        self._moyenne = (sum(self._longueurs) / len(self._docs)) if self._docs else 1.0
        df: Counter[str] = Counter()
        for d in self._docs:
            df.update(d.keys())
        n = len(self._docs)
        self._idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def chercher(self, question: str, n: int = 3) -> list[tuple[float, int, Passage]]:
        """(score, nombre de termes de la question trouvés, passage), un passage par page."""
        q = set(termes(question))
        notes: list[tuple[float, int, int]] = []
        for i, d in enumerate(self._docs):
            s = 0.0
            for t in q & d.keys():
                tf = d[t]
                norme = 1 - self._b + self._b * self._longueurs[i] / self._moyenne
                s += self._idf[t] * tf * (self._k1 + 1) / (tf + self._k1 * norme)
            if s > 0:
                notes.append((s, len(q & d.keys()), i))
        notes.sort(reverse=True)
        sortie: list[tuple[float, int, Passage]] = []
        vues: set[str] = set()
        for s, nb, i in notes:
            p = self.index.passages[i]
            if p.url in vues:  # un passage par page
                continue
            vues.add(p.url)
            sortie.append((s, nb, p))
            if len(sortie) == n:
                break
        return sortie
