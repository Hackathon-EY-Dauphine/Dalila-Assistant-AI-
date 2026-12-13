"""Importe le Code du statut personnel (texte français) d'un PDF officiel vers content/articles/.

Usage : py -3.12 -I scripts/importer_csp.py <csp_fr.pdf> [--sortie content/articles/csp.yaml]

Le texte des articles est recopié MOT POUR MOT depuis le PDF. Le script ne fait que :
- garder le corps du Code (avant les lois annexes, qui recommencent la numérotation) ;
- découper aux marqueurs « Article Premier : » / « Art. N : » ;
- recoller les lignes, retirer les notes de bas de page (« (1) Modifié par… »), les traits
  « ____ », les numéros de page et les appels de note « (1) » ;
- prendre les mots-clés dans les titres du texte lui-même (livre, chapitre, sous-titre).

Chaque article sort avec ``a_valider: true`` : rien n'est servi hors mode démo
(SAWTI_ARTICLES_NON_VALIDES) tant qu'un juriste ne l'a pas relu et n'a pas retiré ce drapeau.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import yaml

RACINE = Path(__file__).resolve().parents[1]

# Fin du corps du Code : les lois annexes du PDF recommencent à l'article 1.
_FIN_DU_CODE = re.compile(r"^\s*Loi n°\s*57\s*-?\s*3\b")
_ARTICLE = re.compile(
    r"^\s*(?:Article\s+Premier|Art\.?\s*(\d+)\s*(bis|ter|quater|quinquies)?)\s*[:–-]\s*(.*)$",
    re.IGNORECASE,
)
_LIVRE = re.compile(r"^LIVRE\b")
_CHAPITRE = re.compile(r"^\s*CHAPITRE\b")
_SOUS_TITRE = re.compile(r"^\d{1,2}\)\s+\S")  # « 2) Du mariage » en colonne 0 ; listes indentées
_TRAIT = re.compile(r"^_{3,}\s*$")
_NOTE = re.compile(r"^\(\d\)\s*(Modifi|Ajout|Abrog|Compl|Rectifi|Nouveau|Remplac|Ratifi)", re.I)
_SUITE_NOTE = re.compile(r"^(du|de la|ratifi|et|par)\b|loi n°", re.I)
_PAGE = re.compile(r"^\s*\d{1,3}\s*$")
_APPEL = re.compile(r"\s*\(\d\)\s*")
_APPEL_SEUL = re.compile(r"^\s*\(\d\)\s*\.?\s*$")


@dataclass
class _Article:
    numero: str  # « 1 », « 53bis »…
    titres: list[str]
    lignes: list[str] = field(default_factory=list)


def extraire_texte(pdf: Path) -> str:
    from pypdf import PdfReader

    texte = "\n".join(page.extract_text() or "" for page in PdfReader(str(pdf)).pages)
    # Le PDF code certains espaces en caractères de contrôle (U+0001) : on les rend en espaces.
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", texte)


def _nettoyer(lignes: list[str]) -> str:
    texte = " ".join(ligne.strip() for ligne in lignes if ligne.strip())
    texte = _APPEL.sub(" ", texte)
    texte = re.sub(r"\s+([.,;:])", r"\1", texte)  # « (1) . » -> « . »
    texte = re.sub(r"\s{2,}", " ", texte).strip()
    return texte


def decouper(texte: str) -> list[_Article]:
    """Découpe le texte extrait en articles (corps du Code seulement)."""
    articles: list[_Article] = []
    livre = ""
    sous_titres: list[str] = []
    attendre_titre = 0  # lignes de titre qui suivent « LIVRE … » / « CHAPITRE … »
    dans_note = False
    for brute in texte.splitlines():
        if _FIN_DU_CODE.match(brute):
            break
        ligne = brute.rstrip()
        if not ligne.strip():
            continue
        if _TRAIT.match(ligne):
            dans_note = True
            continue
        if dans_note:
            if _NOTE.match(ligne.strip()):
                continue
            if _SUITE_NOTE.search(ligne.strip()) and not _ARTICLE.match(ligne):
                continue
            dans_note = False
        if _NOTE.match(ligne.strip()) or _APPEL_SEUL.match(ligne) or _PAGE.match(ligne):
            continue
        if _LIVRE.match(ligne):
            livre = _APPEL.sub(" ", ligne).strip()
            sous_titres = []
            attendre_titre = 2
            continue
        if _CHAPITRE.match(ligne):
            sous_titres = []
            attendre_titre = 1
            continue
        if _SOUS_TITRE.match(ligne):
            sous_titres = [re.sub(r"^\d{1,2}\)\s*", "", ligne).strip()]
            attendre_titre = 0
            continue
        m = _ARTICLE.match(ligne)
        if m:
            attendre_titre = 0
            numero = "1" if m.group(1) is None else m.group(1) + (m.group(2) or "").lower()
            articles.append(_Article(numero, [livre, *sous_titres], [m.group(3)]))
            continue
        if attendre_titre and (not articles or ligne == ligne.lstrip()):
            # Titre de livre ou de chapitre (« Des successibles »), jamais indenté.
            if not sous_titres and ligne.strip().isupper():
                # « LIVRE ONZE (1) » puis « DU TESTAMENT… » : titre du livre à la ligne.
                livre = f"{livre} {ligne.strip()}"
            else:
                sous_titres.append(ligne.strip())
            attendre_titre -= 1
            continue
        if articles:
            articles[-1].lignes.append(ligne)
    return articles


def _mots_cles(titres: list[str]) -> list[str]:
    mots: list[str] = []
    for t in titres:
        t = re.sub(r"^LIVRE\s+\S+\s*", "", t).strip()  # « LIVRE CINQ LA GARDE » -> « LA GARDE »
        t = t.lower().strip(" .")
        if t and t not in mots and not re.fullmatch(r"\(\d\)", t):
            mots.append(t)
    return mots


def vers_yaml(articles: list[_Article], source: str, aujourd_hui: dt.date) -> dict[str, object]:
    vus: set[str] = set()
    sortie: list[dict[str, object]] = []
    for a in articles:
        ident = f"csp_{a.numero}"
        texte = _nettoyer(a.lignes)
        if ident in vus or not texte:
            continue  # doublon d'extraction : on garde la première occurrence
        vus.add(ident)
        num = a.numero
        suffixe = re.sub(r"^\d+", "", num)
        reference = (
            "Code du statut personnel, article premier"
            if num == "1"
            else f"Code du statut personnel, article {re.match(r'\d+', num).group(0)}"  # type: ignore[union-attr]
            + (f" {suffixe}" if suffixe else "")
        )
        sortie.append(
            {
                "id": ident,
                "reference": reference,
                "texte_fr": texte,
                "mots_cles": _mots_cles(a.titres),
                "valideur": "À VALIDER (import automatique, non relu par un juriste)",
                "version": aujourd_hui.isoformat(),
                "a_valider": True,
            }
        )
    return {"texte": "Code du statut personnel", "source": source, "articles": sortie}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("pdf", type=Path)
    p.add_argument("--sortie", type=Path, default=RACINE / "content" / "articles" / "csp.yaml")
    args = p.parse_args()
    empreinte = hashlib.sha256(args.pdf.read_bytes()).hexdigest()
    source = (
        "Code du statut personnel, décret du 13 août 1956 (JORT n°104 du 28 décembre 1956), "
        "texte français consolidé jusqu'à la loi n° 93-74 du 12 juillet 1993 : NON À JOUR. "
        "PDF observatoire-enfance.tn (« code du statut personnel_fr.pdf », "
        f"sha256 {empreinte[:16]}…). Import automatique, démo seulement."
    )
    articles = decouper(extraire_texte(args.pdf))
    donnees = vers_yaml(articles, source, dt.date.today())
    entete = (
        "# GÉNÉRÉ par scripts/importer_csp.py : ne pas modifier à la main, relancer le script.\n"
        "# Texte recopié mot pour mot du PDF ; NON À JOUR (1993) et NON RELU par un juriste.\n"
        "# a_valider: true -> servi seulement en démo (SAWTI_ARTICLES_NON_VALIDES=true).\n"
    )
    args.sortie.write_text(
        entete + yaml.safe_dump(donnees, allow_unicode=True, sort_keys=False, width=100),
        encoding="utf-8",
    )
    print(f"{len(donnees['articles'])} articles écrits dans {args.sortie}")  # type: ignore[arg-type]
    return 0


if __name__ == "__main__":
    sys.exit(main())
