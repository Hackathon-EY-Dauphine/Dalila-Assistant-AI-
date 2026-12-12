"""Normalisation de texte (arabe et français) pour les contrôles par liste.

Sert aux tests du contenu, et plus tard au vérificateur et au contrôle de sécurité.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

_TASHKEEL = re.compile(r"[ً-ٰٟۖ-ۭـ]")  # voyelles, tatweel
_LATIN = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]")
_JETON = re.compile(r"[^\W_]+", re.UNICODE)

_ARABE_EQUIV = str.maketrans(
    {
        "أ": "ا",
        "إ": "ا",
        "آ": "ا",
        "ٱ": "ا",
        "ى": "ي",
        "ئ": "ي",
        "ؤ": "و",
        "ة": "ه",
        "پ": "ب",
        "ڨ": "ق",
        "ڤ": "ف",
    }
)


def normaliser(texte: str) -> str:
    """Minuscules, sans accents latins, sans voyelles arabes, variantes de lettres unifiées."""
    texte = _TASHKEEL.sub("", texte)
    texte = texte.translate(_ARABE_EQUIV)
    texte = unicodedata.normalize("NFKD", texte.lower())
    texte = "".join(c for c in texte if not unicodedata.combining(c))
    return unicodedata.normalize("NFC", texte.replace("’", "'"))


def jetons(texte: str) -> list[str]:
    return _JETON.findall(normaliser(texte))


_PREFIXES = ("وال", "بال", "كال", "فال", "لل", "ال")


def sans_prefixe(jeton: str) -> str:
    """Retire l'article et les prépositions collées (النفقة -> نفقه) pour la recherche."""
    for p in _PREFIXES:
        if jeton.startswith(p) and len(jeton) - len(p) >= 2:
            return jeton[len(p) :]
    return jeton


def termes_de_recherche(texte: str) -> set[str]:
    return {sans_prefixe(j) for j in jetons(texte)}


_MOT = re.compile(r"[^\W\d_]+")


def en_chiffres(texte: str, table: dict[str, int]) -> str:
    """Remplace les nombres écrits en lettres par des chiffres (« زوز » -> « 2 »).

    ``table`` : mot normalisé sans article -> valeur (content/nombres_en_lettres.yaml).
    """

    def remplacer(m: re.Match[str]) -> str:
        mot = normaliser(m.group(0))
        candidats = [mot, sans_prefixe(mot)]
        if mot.startswith("و") and len(mot) > 3:  # « وزوز » : et deux
            candidats.append(sans_prefixe(mot[1:]))
        for c in candidats:
            if c in table:
                return str(table[c])
        return m.group(0)

    return _MOT.sub(remplacer, texte) if table else texte


def contient_latin(texte: str) -> bool:
    return bool(_LATIN.search(texte))


def trouver_expressions(
    texte: str, expressions: Iterable[str], *, sans_prefixes: bool = False
) -> list[str]:
    """Expressions présentes dans le texte, mot pour mot (suite de jetons entiers).

    ``sans_prefixes`` : ignore l'article et les prépositions collées (الدوسي = دوسي).
    """

    def decouper(s: str) -> list[str]:
        mots = jetons(s)
        return [sans_prefixe(m) for m in mots] if sans_prefixes else mots

    j = decouper(texte)
    trouvees: list[str] = []
    for expr in expressions:
        e = decouper(expr)
        if e and any(j[i : i + len(e)] == e for i in range(len(j) - len(e) + 1)):
            trouvees.append(expr)
    return trouvees
