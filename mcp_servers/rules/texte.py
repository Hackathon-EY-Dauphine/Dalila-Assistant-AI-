"""Normalisation de texte (arabe et français) pour la RECHERCHE et les contrôles par liste.

Ces fonctions produisent une forme de recherche ; elles ne s'appliquent JAMAIS au texte des
articles stocké dans content/ (qui reste tel que publié). Elles ne retirent que ce qui ne
change pas le mot : voyelles brèves facultatives, tatweel, variantes graphiques d'une même
lettre, marques bidi invisibles, glyphes de présentation, chiffres arabes-indiens.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

_TASHKEEL = re.compile(r"[ً-ٰٟۖ-ۭـ]")  # voyelles, tatweel
_LATIN = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]")
_JETON = re.compile(r"[^\W_]+", re.UNICODE)

_INVISIBLES = re.compile(r"[\u200B-\u200F\u202A-\u202E\u2066-\u2069\u061C\uFEFF]")
_CHIFFRES = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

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
        "ک": "ك",  # kaf persan (claviers, PDF)
        "ی": "ي",  # ya persan
        "ۀ": "ه",
    }
)


def normaliser(texte: str) -> str:
    """Minuscules, sans accents latins, sans voyelles arabes, variantes de lettres unifiées.

    Les glyphes de présentation (« ﻟﻛ ») sont ramenés aux lettres par NFKD, avant le retrait
    des voyelles, pour que leurs voyelles soient retirées aussi."""
    texte = _INVISIBLES.sub("", texte)
    texte = unicodedata.normalize("NFKC", texte).translate(_CHIFFRES)
    texte = _TASHKEEL.sub("", texte)
    texte = texte.translate(_ARABE_EQUIV)
    texte = unicodedata.normalize("NFKD", texte.lower())
    texte = "".join(c for c in texte if not unicodedata.combining(c))
    return unicodedata.normalize("NFC", texte.replace("’", "'"))


def forme_de_recherche(texte: str) -> str:
    """Représentation de recherche d'un texte (jetons normalisés, séparés par une espace).
    Dérivée, jamais stockée à la place du texte original."""
    return " ".join(jetons(texte))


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
