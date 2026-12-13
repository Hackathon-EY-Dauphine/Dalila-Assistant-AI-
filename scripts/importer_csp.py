"""Importe un texte de loi tunisien (PDF) vers content/articles/ : le CSP par défaut.

Usage :
  py -3.12 -I scripts/importer_csp.py <fichier.pdf>                 # essai : rien dans content/
  py -3.12 -I scripts/importer_csp.py <fichier.pdf> --appliquer     # fusion prudente dans content/
Options : --langue fr|ar, --ocr, --texte-id, --titre, --source, --publication, --a-jour-au,
          --fin REGEX, --sortie, --rapports DOSSIER.

Le texte des articles est recopié MOT POUR MOT depuis le PDF. Le script ne fait que :
- garder le corps du texte (avant les lois annexes, qui recommencent la numérotation) ;
- découper aux marqueurs « Article Premier : » / « Art. N : » ou « الفصل N : » (bis/مكرر…) ;
- recoller les lignes, mettre de côté les notes de bas de page (« (1) Modifié par… »,
  « (1) نقح… ») avec leur page, retirer les traits « ____ », les numéros de page et les appels
  de note « (1) » du texte (l'appel est gardé : il rattache la note à son article) ;
- prendre les mots-clés dans les titres du texte lui-même (livre, chapitre, sous-titre).

Arabe : les caractères de présentation (U+FB50–U+FEFF, glyphes « ﻟﻛ ») sont ramenés aux lettres
de base et les marques bidi invisibles retirées ; rien d'autre. Une page dont l'ordre de lecture
est douteux (extraction visuelle : « … الإعلام2 الفصل ») est REFUSÉE, jamais réparée : il faut
l'OCR (--ocr) ou une autre source.

OCR (facultatif, --ocr) : Tesseract en local (langues ara+fra), seulement sur les pages sans
texte exploitable ; jamais à la place d'un bon texte. Les articles lus par OCR sont signalés.

Sans --appliquer, le candidat, le rapport (JSON + Markdown) et les différences avec le fichier
existant vont dans data/imports/. Avec --appliquer : articles nouveaux ajoutés, textes manquants
complétés, textes non relus remplacés (l'ancien est archivé dans content/articles/historique/),
articles validés JAMAIS écrasés (signalés), articles absents du nouvel import gardés.

Chaque article sort avec ``a_valider: true`` : rien n'est servi hors mode démo
(SAWTI_ARTICLES_NON_VALIDES) tant qu'un juriste ne l'a pas relu.
"""

from __future__ import annotations

import argparse
import datetime as dt
import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unicodedata
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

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
_NUMERO_APPEL = re.compile(r"\((\d)\)")
_NOTE_ETOILE = re.compile(r"^\s*\*\s*\S")  # « * Lire : … », « *L'article 116, version arabe… »
_APPEL_ETOILE = re.compile(r"\S\*|\s\*\s*[.,;]?\s*$")  # « degré* », « immatriculés * . »
_FIN_DE_PHRASE = re.compile(r"[.;:!?»)\]]\s*$")

# --- Arabe -------------------------------------------------------------------------------
_CHIFFRES_AR = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_SUFFIXES_AR = {"مكرر": "bis", "ثالثا": "ter", "رابعا": "quater", "خامسا": "quinquies"}
_ARTICLE_AR = re.compile(
    r"^\s*الفصل\s+(?P<num>الأول|[0-9٠-٩۰-۹]+)\s*(?P<suf>مكرر|ثالثا|رابعا|خامسا)?\s*"
    r"(?P<mention>\([^()]{1,40}\))?\s*(?:[:–-]\s*(?P<corps>.*))?$"
)
_LIVRE_AR = re.compile(r"^\s*الكتاب\s")
_CHAPITRE_AR = re.compile(r"^\s*(?:الباب|العنوان|القسم|الفرع)\s")
_NOTE_AR = re.compile(r"^\s*\(\d\)\s*\S")
_LETTRE_AR = re.compile(r"[\u0621-\u064A]")
_LETTRE = re.compile(r"[^\W\d_]")
# Indices d'un ordre de lecture visuel (runs inversés) dans une ligne arabe extraite :
# « … الإعلام2 الفصل », « … بـ٣الفصل » : le numéro et l'en-tête passés en fin de ligne.
_FIN_PAR_TITRE = re.compile(r"\d.*(?<![\u0621-\u063F\u0641-\u064A])(?:الفصل|الكتاب|الباب)\s*$")
_CHIFFRE_COLLE = re.compile(r"[\u0621-\u064A]\d+(?:\s|$)")  # « الإعلام2 »
_DEBUT_PONCTUATION = re.compile(r"^\s*[.:؛،]\s")  # ponctuation finale passée en tête
# Formes de présentation arabes (glyphes) et marques bidi invisibles.
_FORMES = re.compile(r"[\uFB50-\uFDFF\uFE70-\uFEFF]")
_BIDI = re.compile(r"[\u200E\u200F\u202A-\u202E\u2066-\u2069\u061C\u200B-\u200D]")
_ILLISIBLE = re.compile(r"[\uFFFD\uE000-\uF8FF]")  # caractère de remplacement, zone privée

# Une page qui a moins de caractères visibles que ça est considérée sans texte (scan, image).
_MIN_CARACTERES_PAGE = 40
_ARTICLE_LONG = 4000  # au-delà : vérifier qu'aucun article n'a été avalé
_TITRE_DANS_CORPS = re.compile(r".\s(?:Art\.?\s*\d+\s*(?:bis|ter)?\s*:|الفصل\s+\d+\s*:)", re.I)

STATUTS_PROTEGES = ("valide", "en_verification", "obsolete")


class ExtractionInvalide(Exception):
    """Texte vide, illisible ou scanné : on n'écrit rien plutôt qu'un corpus faux."""


class OcrIndisponible(Exception):
    """Tesseract, ses langues ou le rendu des pages manquent : message d'installation."""


# ============================================================================== pages


@dataclass
class Page:
    numero: int  # à partir de 1
    texte: str
    etat: str = "texte"  # texte | vide | illisible | ordre_douteux | ocr
    formes_corrigees: int = 0
    marques_bidi: int = 0
    erreur: str | None = None


def _ramener_formes(texte: str) -> tuple[str, int]:
    """Glyphes de présentation arabes -> lettres de base (NFKC sur ces seuls caractères)."""
    n = 0

    def base(m: re.Match[str]) -> str:
        nonlocal n
        n += 1
        return unicodedata.normalize("NFKC", m.group(0))

    return _FORMES.sub(base, texte), n


def ordre_douteux(texte: str) -> list[str]:
    """Lignes arabes dont l'ordre de lecture semble visuel (runs inversés) : à ne pas croire."""
    douteuses = []
    for ligne in texte.splitlines():
        if not _LETTRE_AR.search(ligne):
            continue
        if (
            _FIN_PAR_TITRE.search(ligne)
            or _CHIFFRE_COLLE.search(ligne)
            or _DEBUT_PONCTUATION.match(ligne)
        ):
            douteuses.append(ligne.strip())
    return douteuses


def analyser_page(numero: int, brut: str) -> Page:
    """Nettoie l'encodage (contrôles, glyphes, bidi) et classe la page."""
    # Le PDF code certains espaces en caractères de contrôle (U+0001) : on les rend en espaces.
    texte = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", brut)
    texte, formes = _ramener_formes(texte)
    texte, bidi = _BIDI.subn("", texte)
    page = Page(numero, texte, formes_corrigees=formes, marques_bidi=bidi)
    visibles = "".join(texte.split())
    if len(visibles) < _MIN_CARACTERES_PAGE:
        page.etat = "vide"
    elif len(_ILLISIBLE.findall(texte)) > max(3, len(visibles) // 50):
        page.etat = "illisible"
        page.erreur = "caractères illisibles (U+FFFD ou zone privée) : police mal encodée"
    elif douteuses := ordre_douteux(texte):
        page.etat = "ordre_douteux"
        page.erreur = f"ordre de lecture arabe douteux, ex. « {douteuses[0][:60]} »"
    return page


def extraire_pages(pdf: Path) -> list[str]:
    """Texte brut de chaque page (contrôles rendus en espaces). Compatibilité."""
    return [analyser_page(i, t).texte for i, t in enumerate(_lire_brut(pdf), 1)]


def _lire_brut(pdf: Path) -> list[str]:
    from pypdf import PdfReader

    textes = []
    for page in PdfReader(str(pdf)).pages:
        try:
            textes.append(page.extract_text() or "")
        except Exception as e:  # une page corrompue ne doit pas tout arrêter : elle est signalée
            textes.append("\ufffd" * 100 + f" [{e.__class__.__name__}]")
    return textes


def verifier_extraction(pages: list[str]) -> list[int]:
    """Lève ExtractionInvalide si le PDF n'a pas de texte exploitable ; renvoie les numéros
    (à partir de 1) des pages sans texte, à signaler (pages scannées : OCR nécessaire)."""
    if not pages:
        raise ExtractionInvalide("PDF sans aucune page")
    vides = [i for i, p in enumerate(pages, 1) if len("".join(p.split())) < _MIN_CARACTERES_PAGE]
    if len(vides) * 2 > len(pages):
        raise ExtractionInvalide(
            f"{len(vides)} pages sur {len(pages)} sans texte : PDF scanné ? OCR nécessaire "
            "(relancer avec --ocr)"
        )
    texte = "".join(pages)
    illisibles = texte.count("\ufffd")
    if illisibles > max(5, len(texte) // 1000):
        raise ExtractionInvalide(f"{illisibles} caractères illisibles (U+FFFD) : encodage cassé")
    return vides


def extraire_texte(pdf: Path) -> str:
    return "\n".join(extraire_pages(pdf))


# ============================================================================== OCR

MESSAGE_TESSERACT = (
    "OCR impossible : Tesseract introuvable. Installer Tesseract (Windows : "
    "https://github.com/UB-Mannheim/tesseract/wiki) avec les langues « ara » et « fra », ou "
    "indiquer son chemin dans SAWTI_TESSERACT."
)


def trouver_tesseract() -> str | None:
    candidats = [
        os.environ.get("SAWTI_TESSERACT"),
        shutil.which("tesseract"),
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    ]
    return next((c for c in candidats if c and Path(c).is_file()), None)


class Ocr:
    """Tesseract en ligne de commande, en local. Aucune donnée ne quitte la machine."""

    def __init__(self, langues: str = "ara+fra", executable: str | None = None) -> None:
        exe = executable or trouver_tesseract()
        if not exe:
            raise OcrIndisponible(MESSAGE_TESSERACT)
        self.exe, self.langues = exe, langues
        sortie = subprocess.run(
            [exe, "--list-langs"], capture_output=True, text=True, timeout=30, check=False
        )
        dispo = set((sortie.stdout + sortie.stderr).split())
        manquantes = [lg for lg in langues.split("+") if lg not in dispo]
        if manquantes:
            raise OcrIndisponible(
                f"OCR impossible : langue(s) Tesseract absente(s) : {', '.join(manquantes)}. "
                "Ajouter les fichiers .traineddata (tessdata) correspondants."
            )
        version = subprocess.run(
            [exe, "--version"], capture_output=True, text=True, timeout=30, check=False
        )
        premiere = (version.stdout or version.stderr).splitlines()
        self.version = premiere[0].strip() if premiere else "tesseract"

    def lire(self, pdf: Path, indice: int) -> str:
        """Texte OCR de la page ``indice`` (0-based). Lève OcrIndisponible si la page n'a pas
        d'image et que pypdfium2 (rendu des pages vectorielles) n'est pas installé."""
        image = _image_de_page(pdf, indice)
        with tempfile.TemporaryDirectory() as dossier:
            chemin = Path(dossier) / "page.png"
            image.save(chemin)
            r = subprocess.run(
                [self.exe, str(chemin), "stdout", "-l", self.langues, "--psm", "4"],
                capture_output=True,
                timeout=300,
                check=False,
            )
        if r.returncode != 0:
            raise RuntimeError(r.stderr.decode("utf-8", "replace").strip()[:200] or "échec")
        return r.stdout.decode("utf-8", "replace")


def _image_de_page(pdf: Path, indice: int) -> Any:
    from pypdf import PdfReader

    page = PdfReader(str(pdf)).pages[indice]
    try:
        images = [i.image for i in page.images if i.image is not None]
    except Exception:  # filtre d'image non pris en charge : on tente le rendu
        images = []
    if images:
        return max(images, key=lambda im: im.width * im.height)
    try:
        import pypdfium2 as pdfium  # type: ignore[import-not-found]
    except ImportError as e:
        raise OcrIndisponible(
            "page sans image (texte vectoriel) : son rendu pour l'OCR demande pypdfium2 "
            "(pip install pypdfium2), non installé."
        ) from e
    return pdfium.PdfDocument(str(pdf))[indice].render(scale=300 / 72).to_pil()


def ocr_rendu_possible() -> bool:
    """Vrai si pypdfium2 peut rendre une page vectorielle en image."""
    import importlib.util

    return importlib.util.find_spec("pypdfium2") is not None


@dataclass
class Lecture:
    pages: list[Page]
    outil: str
    ocr: str | None = None  # version de Tesseract si utilisé
    erreurs_ocr: dict[int, str] = field(default_factory=dict)


def lire_pdf(pdf: Path, ocr: Ocr | None = None) -> Lecture:
    """Pages analysées ; l'OCR ne touche QUE les pages vides, illisibles ou à l'ordre douteux."""
    import pypdf

    pages = [analyser_page(i, t) for i, t in enumerate(_lire_brut(pdf), 1)]
    lecture = Lecture(pages, f"pypdf {pypdf.__version__}")
    if ocr is None:
        return lecture
    lecture.ocr = ocr.version
    for p in pages:
        if p.etat == "texte":
            continue  # jamais remplacer un bon texte par de l'OCR
        try:
            lu = analyser_page(p.numero, ocr.lire(pdf, p.numero - 1))
        except (OcrIndisponible, RuntimeError, subprocess.TimeoutExpired) as e:
            if p.etat != "vide" or not isinstance(e, OcrIndisponible) or ocr_rendu_possible():
                lecture.erreurs_ocr[p.numero] = str(e)
            continue  # page vide sans image : page blanche, elle reste « vide »
        if lu.etat == "vide" and p.etat == "vide":
            continue  # page blanche : elle reste « vide » (signalée en avertissement)
        if lu.etat != "texte":
            lecture.erreurs_ocr[p.numero] = f"OCR inexploitable ({lu.etat})"
            continue
        p.texte, p.etat, p.erreur = lu.texte, "ocr", None
    return lecture


# ============================================================================== découpage


@dataclass
class _Article:
    numero: str  # « 1 », « 53bis »…
    titres: list[str]
    lignes: list[str] = field(default_factory=list)
    pages: list[int] = field(default_factory=list)
    mention: str | None = None  # « (جديد) » : mention de l'en-tête, gardée telle quelle
    ocr: bool = False


@dataclass
class Note:
    page: int | None
    appel: str | None
    texte: str
    contexte: str | None = None  # où est l'appel quand ce n'est pas un article (titre…)


@dataclass
class Decoupage:
    articles: list[_Article]
    notes: list[Note]  # toutes, dans l'ordre
    rattachements: dict[int, list[Note]]  # indice d'article -> notes
    notes_libres: list[Note]  # appel introuvable, ou appel sur un titre
    avertissements: list[str]


def _nettoyer(lignes: list[str]) -> str:
    texte = " ".join(ligne.strip() for ligne in lignes if ligne.strip())
    texte = _APPEL.sub(" ", texte)
    texte = re.sub(r"\s+([.,;:])", r"\1", texte)  # « (1) . » -> « . »
    texte = re.sub(r"\s{2,}", " ", texte).strip()
    return texte


def _nouvelle_note(page: int, ligne: str) -> Note:
    texte = ligne.strip()
    appel = _NUMERO_APPEL.match(texte)
    return Note(page, appel.group(1) if appel else ("*" if texte.startswith("*") else None), texte)


def _marquer(
    marqueurs: list[tuple[int, str, int | str]], page: int, ligne: str, cible: int
) -> None:
    """Appels de note d'une ligne d'article : « (1) » et « * »."""
    marqueurs += [(page, a, cible) for a in _NUMERO_APPEL.findall(ligne)]
    if _APPEL_ETOILE.search(ligne):
        marqueurs.append((page, "*", cible))


def _numero_ar(num: str, suffixe: str | None) -> str:
    n = "1" if num == "الأول" else str(int(num.translate(_CHIFFRES_AR)))
    return n + (_SUFFIXES_AR[suffixe] if suffixe else "")


def decouper(
    texte: str | Sequence[str], langue: str = "fr", fin: re.Pattern[str] | None = _FIN_DU_CODE
) -> list[_Article]:
    """Découpe le texte extrait en articles (corps du texte seulement). Compatibilité."""
    return decouper_detail(texte, langue, fin).articles


def decouper_detail(
    source: str | Sequence[str],
    langue: str = "fr",
    fin: re.Pattern[str] | None = _FIN_DU_CODE,
    pages_ocr: frozenset[int] = frozenset(),
) -> Decoupage:
    """Découpe page par page. ``source`` : tout le texte (une seule page) ou une liste de pages."""
    pages = [source] if isinstance(source, str) else list(source)
    articles: list[_Article] = []
    notes: list[Note] = []
    marqueurs: list[tuple[int, str, int | str]] = []  # (page, appel, article ou titre), en ordre
    avertissements: list[str] = []
    livre = ""
    sous_titres: list[str] = []
    attendre_titre = 0  # lignes de titre qui suivent « LIVRE … » / « CHAPITRE … »
    dernier_entete = ""
    dans_note = False
    note: Note | None = None
    arabe = langue == "ar"
    termine = False

    for num_page, contenu in enumerate(pages, 1):
        if termine:
            break
        dans_note, note = False, None  # une note ne déborde pas sur la page suivante
        for brute in contenu.splitlines():
            if fin is not None and fin.match(brute):
                termine = True
                break
            ligne = brute.rstrip()
            if not ligne.strip():
                continue
            if _TRAIT.match(ligne):
                dans_note = True
                continue
            etoile = bool(_NOTE_ETOILE.match(ligne))
            m_note = _NOTE.match(ligne.strip()) or (arabe and _NOTE_AR.match(ligne)) or etoile
            if dans_note:
                if m_note:
                    note = _nouvelle_note(num_page, ligne)
                    notes.append(note)
                    continue
                entete = _ARTICLE_AR.match(ligne) if arabe else _ARTICLE.match(ligne)
                inachevee = note is not None and not _FIN_DE_PHRASE.search(note.texte)
                suite = not entete and (
                    inachevee
                    or (
                        bool(_SUITE_NOTE.search(ligne.strip()))
                        if not arabe
                        else not (_LIVRE_AR.match(ligne) or _CHAPITRE_AR.match(ligne))
                    )
                )
                if suite:
                    if note is not None:
                        note.texte = f"{note.texte} {ligne.strip()}"
                    else:
                        note = _nouvelle_note(num_page, ligne)
                        notes.append(note)
                    continue
                dans_note, note = False, None
            if m_note:
                note = _nouvelle_note(num_page, ligne)
                notes.append(note)
                if etoile:
                    dans_note = True  # une note « * » peut continuer à la ligne suivante
                continue
            if _APPEL_SEUL.match(ligne):
                if articles:
                    appel = _NUMERO_APPEL.search(ligne).group(1)  # type: ignore[union-attr]
                    marqueurs.append((num_page, appel, len(articles) - 1))
                continue
            if _PAGE.match(ligne):
                continue
            if _LIVRE.match(ligne) or (arabe and _LIVRE_AR.match(ligne)):
                livre = _APPEL.sub(" ", ligne).strip()
                for a in _NUMERO_APPEL.findall(ligne):
                    marqueurs.append((num_page, a, f"titre : {livre}"))
                sous_titres, attendre_titre, dernier_entete = [], 2, "livre"
                continue
            if _CHAPITRE.match(ligne) or (arabe and _CHAPITRE_AR.match(ligne)):
                sous_titres, attendre_titre, dernier_entete = [], 1, "chapitre"
                if arabe:
                    sous_titres.append(ligne.strip())
                continue
            if _SOUS_TITRE.match(ligne):
                sous_titres = [re.sub(r"^\d{1,2}\)\s*", "", ligne).strip()]
                attendre_titre = 0
                continue
            m = _ARTICLE_AR.match(ligne) if arabe else _ARTICLE.match(ligne)
            if m:
                attendre_titre = 0
                if arabe:
                    numero = _numero_ar(m.group("num"), m.group("suf"))
                    corps, mention = m.group("corps") or "", m.group("mention")
                else:
                    numero = "1" if m.group(1) is None else m.group(1) + (m.group(2) or "").lower()
                    corps, mention = m.group(3), None
                art = _Article(numero, [livre, *sous_titres], [corps], [num_page])
                art.ocr = num_page in pages_ocr
                articles.append(art)
                if mention and re.fullmatch(r"\(\d\)", mention):
                    marqueurs.append((num_page, mention[1], len(articles) - 1))
                elif mention:
                    art.mention = mention
                _marquer(marqueurs, num_page, corps, len(articles) - 1)
                continue
            if attendre_titre and (not articles or ligne == ligne.lstrip() or arabe):
                # Titre de livre ou de chapitre (« Des successibles »), jamais indenté.
                if arabe and dernier_entete == "livre" and not sous_titres:
                    livre = f"{livre} {ligne.strip()}"  # « الكتاب الأول » + « في الزواج »
                elif not sous_titres and ligne.strip().isupper():
                    # « LIVRE ONZE (1) » puis « DU TESTAMENT… » : titre du livre à la ligne.
                    livre = f"{livre} {ligne.strip()}"
                else:
                    sous_titres.append(ligne.strip())
                attendre_titre -= 1
                continue
            if articles:
                articles[-1].lignes.append(ligne)
                if num_page not in articles[-1].pages:
                    articles[-1].pages.append(num_page)
                articles[-1].ocr |= num_page in pages_ocr
                _marquer(marqueurs, num_page, ligne, len(articles) - 1)

    # Rattachement, dans l'ordre du document : le k-ième appel « (n) » (ou « * ») d'une page
    # va à la k-ième note « (n) » de cette page. Un appel porté par un titre garde sa note
    # au niveau du texte, avec le titre en contexte.
    rattachements: dict[int, list[Note]] = {}
    libres: list[Note] = []
    disponibles: dict[tuple[int | None, str | None], list[Note]] = {}
    for n in notes:
        disponibles.setdefault((n.page, n.appel), []).append(n)
    for page, appel, cible in marqueurs:
        file = disponibles.get((page, appel))
        if not file:
            continue
        n = file.pop(0)
        if isinstance(cible, int):
            rattachements.setdefault(cible, []).append(n)
        else:
            n.contexte = cible
            libres.append(n)
    libres += [n for file in disponibles.values() for n in file]
    libres.sort(key=lambda n: (n.page or 0, n.appel or ""))
    if libres:
        avertissements.append(f"{len(libres)} note(s) de bas de page non rattachée(s) à un article")
    return Decoupage(articles, notes, rattachements, libres, avertissements)


def _mots_cles(titres: list[str]) -> list[str]:
    mots: list[str] = []
    for t in titres:
        t = re.sub(r"^LIVRE\s+\S+\s*", "", t).strip()  # « LIVRE CINQ LA GARDE » -> « LA GARDE »
        t = re.sub(r"^(?:الكتاب|الباب|العنوان|القسم|الفرع)\s+\S+\s*", "", t).strip()
        t = t.lower().strip(" .")
        if t and t not in mots and not re.fullmatch(r"\(\d\)", t):
            mots.append(t)
    return mots


# ============================================================================== rapport


@dataclass
class Rapport:
    """Ce que l'import n'a pas pu faire proprement : à lire avant toute relecture juridique.

    ``erreurs`` : fatales (rien n'est écrit dans content/). ``avertissements`` : à lire."""

    articles: int = 0
    doublons: list[str] = field(default_factory=list)  # numéro vu deux fois (1re gardée)
    vides: list[str] = field(default_factory=list)  # marqueur d'article sans texte
    numeros_manquants: list[int] = field(default_factory=list)  # trous dans 1..max
    pages_sans_texte: list[int] = field(default_factory=list)
    fichier: str = ""
    sha256: str = ""
    date_import: str = ""
    langue: str = "fr"
    texte_id: str = ""
    outil: str = ""
    pages: int = 0
    pages_extraites: int = 0
    pages_ocr: list[int] = field(default_factory=list)
    pages_illisibles: list[int] = field(default_factory=list)
    pages_ordre_douteux: list[int] = field(default_factory=list)
    formes_corrigees: int = 0
    marques_bidi_retirees: int = 0
    articles_detectes: int = 0
    notes: int = 0
    notes_rattachees: int = 0
    deja_importe: bool = False
    a_revoir: list[str] = field(default_factory=list)  # « csp_12 : motif »
    avertissements: list[str] = field(default_factory=list)
    erreurs: list[str] = field(default_factory=list)
    differences: dict[str, list[str]] = field(default_factory=dict)

    def lignes(self) -> list[str]:
        sortie = [f"{self.articles} articles écrits"]
        for titre, liste in (
            ("numéros en double (première occurrence gardée)", self.doublons),
            ("articles sans texte (ignorés)", self.vides),
            ("numéros absents de la suite", self.numeros_manquants),
            ("pages sans texte (OCR ?)", self.pages_sans_texte),
        ):
            if liste:
                sortie.append(f"ATTENTION {titre} : {', '.join(map(str, liste))}")
        sortie += [f"AVERTISSEMENT {a}" for a in self.avertissements]
        sortie += [f"À REVOIR {a}" for a in self.a_revoir[:20]]
        if len(self.a_revoir) > 20:
            sortie.append(f"À REVOIR … {len(self.a_revoir) - 20} de plus (voir le rapport)")
        sortie += [f"ERREUR {e}" for e in self.erreurs]
        return sortie

    def markdown(self) -> str:
        lignes = [
            f"# Rapport d'import : {self.texte_id} ({self.langue})",
            "",
            f"- Fichier : {self.fichier} (sha256 {self.sha256})",
            f"- Date : {self.date_import} ; extraction : {self.outil}",
            f"- Pages : {self.pages} ; avec texte : {self.pages_extraites} ; "
            f"OCR : {self.pages_ocr or 'aucune'} ; vides : {self.pages_sans_texte or 'aucune'}",
            f"- Pages illisibles : {self.pages_illisibles or 'aucune'} ; ordre douteux : "
            f"{self.pages_ordre_douteux or 'aucune'}",
            f"- Glyphes arabes ramenés aux lettres de base : {self.formes_corrigees} ; marques "
            f"bidi retirées : {self.marques_bidi_retirees}",
            f"- Articles détectés : {self.articles_detectes} ; importés : {self.articles}",
            f"- Notes de bas de page : {self.notes} (rattachées : {self.notes_rattachees})",
            f"- Déjà importé (même empreinte) : {'oui' if self.deja_importe else 'non'}",
            "",
            "## Erreurs (fatales)",
            *([f"- {e}" for e in self.erreurs] or ["- aucune"]),
            "",
            "## Avertissements",
            *([f"- {a}" for a in self.avertissements] or ["- aucun"]),
            f"- Doublons : {self.doublons or 'aucun'} ; vides : {self.vides or 'aucun'} ; "
            f"numéros manquants : {self.numeros_manquants or 'aucun'}",
            "",
            "## Articles à revoir à la main",
            *([f"- {a}" for a in self.a_revoir] or ["- aucun"]),
            "",
            "## Différences avec le fichier existant",
        ]
        for nature, ids in self.differences.items():
            lignes.append(f"- {nature} : {len(ids)}" + (f" ({', '.join(ids[:30])})" if ids else ""))
        return "\n".join(lignes) + "\n"


def _controler(decoupage: Decoupage, rapport: Rapport, prefixe: str) -> None:
    """Frontières d'articles suspectes : signalées, jamais corrigées en silence."""
    precedent = 0
    textes: dict[str, str] = {}
    for a in decoupage.articles:
        entier = int(re.match(r"\d+", a.numero).group(0))  # type: ignore[union-attr]
        ident = f"{prefixe}_{a.numero}"
        texte = _nettoyer(a.lignes)
        if entier < precedent:
            rapport.a_revoir.append(f"{ident} : numéro {a.numero} après {precedent} (ordre)")
        precedent = max(precedent, entier)
        if a.numero in textes and textes[a.numero] != texte:
            rapport.a_revoir.append(f"{ident} : deux textes différents pour le même numéro")
        textes.setdefault(a.numero, texte)
        if _TITRE_DANS_CORPS.search(texte):
            rapport.a_revoir.append(f"{ident} : un en-tête d'article dans le texte (fusion ?)")
        if len(texte) > _ARTICLE_LONG:
            rapport.a_revoir.append(f"{ident} : très long ({len(texte)} car.), vérifier la fin")
        if a.ocr:
            rapport.a_revoir.append(f"{ident} : lu par OCR, à comparer au document")


# ============================================================================== YAML


@dataclass(frozen=True)
class Profil:
    """Métadonnées du texte importé."""

    texte_id: str
    titre: str
    source: str
    publication: str | None = None
    a_jour_au: str | None = None
    officiel: bool = False


def profil_csp_fr(empreinte: str) -> Profil:
    return Profil(
        texte_id="csp",
        titre="Code du statut personnel",
        source=(
            "Code du statut personnel, décret du 13 août 1956 (JORT n°104 du 28 décembre 1956), "
            "texte français consolidé jusqu'à la loi n° 93-74 du 12 juillet 1993 : NON À JOUR. "
            "PDF observatoire-enfance.tn (« code du statut personnel_fr.pdf », "
            f"sha256 {empreinte[:16]}…). Import automatique, démo seulement."
        ),
        publication="Décret du 13 août 1956, JORT n°104 du 28 décembre 1956",
        a_jour_au="1993-07-12",
        officiel=False,
    )


def _note_yaml(n: Note) -> dict[str, object]:
    sortie: dict[str, object] = {"texte": n.texte}
    if n.page is not None:
        sortie["page"] = n.page
    if n.appel is not None:
        sortie["appel"] = n.appel
    if n.contexte:
        sortie["contexte"] = n.contexte
    return sortie


def vers_yaml(
    articles: list[_Article],
    source: str,
    aujourd_hui: dt.date,
    rapport: Rapport | None = None,
    *,
    profil: Profil | None = None,
    langue: str = "fr",
    decoupage: Decoupage | None = None,
    import_source: dict[str, object] | None = None,
) -> dict[str, object]:
    rapport = rapport if rapport is not None else Rapport()
    profil = profil or Profil(
        "csp",
        "Code du statut personnel",
        source,
        "Décret du 13 août 1956, JORT n°104 du 28 décembre 1956",
        "1993-07-12",
    )
    champ = "texte_ar" if langue == "ar" else "texte_fr"
    rattachements = decoupage.rattachements if decoupage else {}
    vus: set[str] = set()
    sortie: list[dict[str, object]] = []
    for i, a in enumerate(articles):
        ident = f"{profil.texte_id}_{a.numero}"
        texte = _nettoyer(a.lignes)
        if ident in vus:
            rapport.doublons.append(a.numero)  # doublon d'extraction : on garde la première
            continue
        if not texte:
            rapport.vides.append(a.numero)
            continue
        vus.add(ident)
        num = a.numero
        suffixe = re.sub(r"^\d+", "", num)
        reference = (
            f"{profil.titre}, article premier"
            if num == "1"
            else f"{profil.titre}, article {re.match(r'\d+', num).group(0)}"  # type: ignore[union-attr]
            + (f" {suffixe}" if suffixe else "")
        )
        livre, *sous_titres = a.titres or [""]
        enregistrement: dict[str, object] = {
            "id": ident,
            "reference": reference,
            champ: texte,
            "mots_cles": _mots_cles(a.titres),
            "valideur": "À VALIDER (import automatique, non relu par un juriste)",
            "version": aujourd_hui.isoformat(),
            "a_valider": True,
            "statut_validation": "a_valider",
            "numero": num,
        }
        if livre.strip():
            enregistrement["chapitre"] = " ".join(livre.split())
        if sous_titres:
            enregistrement["section"] = " / ".join(" ".join(t.split()) for t in sous_titres)
        if decoupage is not None:
            enregistrement["pages"] = sorted(set(a.pages))
            if a.mention:
                enregistrement["mention"] = a.mention
            if rattachees := rattachements.get(i):
                enregistrement["notes"] = [_note_yaml(n) for n in rattachees]
            if a.ocr:
                enregistrement["ocr"] = True
        sortie.append(enregistrement)
    entiers = {int(re.match(r"\d+", a.numero).group(0)) for a in articles}  # type: ignore[union-attr]
    if entiers:
        rapport.numeros_manquants = sorted(set(range(1, max(entiers) + 1)) - entiers)
    rapport.articles = len(sortie)
    donnees: dict[str, object] = {
        "id": profil.texte_id,
        "texte": profil.titre,
        "source": profil.source,
    }
    if profil.publication:
        donnees["publication"] = profil.publication
    if profil.a_jour_au:
        donnees["a_jour_au"] = profil.a_jour_au
    donnees["officiel"] = profil.officiel
    if decoupage is not None and decoupage.notes_libres:
        donnees["notes"] = [_note_yaml(n) for n in decoupage.notes_libres]
    if import_source:
        donnees["imports"] = [import_source]
    donnees["articles"] = sortie
    return donnees


# ============================================================================== fusion


@dataclass
class Fusion:
    donnees: dict[str, Any]
    archives: list[dict[str, object]] = field(default_factory=list)
    differences: dict[str, list[str]] = field(default_factory=dict)
    extraits: list[str] = field(default_factory=list)  # diffs lisibles, pour le rapport
    erreurs: list[str] = field(default_factory=list)


def _protege(article: dict[str, Any]) -> bool:
    return article.get("a_valider") is False or article.get("statut_validation") in (
        STATUTS_PROTEGES
    )


def _diff(ancien: str, nouveau: str) -> list[str]:
    a = textwrap.wrap(ancien, 90) or [""]
    b = textwrap.wrap(nouveau, 90) or [""]
    return list(difflib.unified_diff(a, b, "existant", "nouvel import", lineterm="", n=1))


_CHAMPS_IMPORT = ("numero", "chapitre", "section", "pages", "notes", "mention", "ocr")


def fusionner(existant: dict[str, Any] | None, nouveau: dict[str, Any], langue: str) -> Fusion:
    """Fusion prudente du nouvel import dans le fichier existant (même texte, même version).

    - article nouveau : ajouté ; texte de la langue absent : complété ;
    - texte identique : on ne garde que l'existant, en complétant les champs d'import absents ;
    - texte différent : article non relu -> remplacé, l'ancien archivé ; article validé (ou en
      vérification, ou obsolète) -> JAMAIS écrasé, signalé ;
    - article existant absent du nouvel import : gardé, signalé (jamais supprimé).
    """
    champ = "texte_ar" if langue == "ar" else "texte_fr"
    diffs: dict[str, list[str]] = {
        k: []
        for k in ("ajoutes", "completes", "identiques", "remplaces", "conflits_valides", "absents")
    }
    if existant is None:
        diffs["ajoutes"] = [a["id"] for a in nouveau["articles"]]
        return Fusion(nouveau, differences=diffs)
    fusion = Fusion(dict(existant), differences=diffs)
    if existant.get("id") not in (None, nouveau.get("id")):
        fusion.erreurs.append(f"texte « {existant.get('id')} » ≠ « {nouveau.get('id')} »")
    if existant.get("a_jour_au") and str(existant["a_jour_au"]) != str(nouveau.get("a_jour_au")):
        fusion.erreurs.append(
            f"version différente (existant à jour au {existant['a_jour_au']}, nouvel import au "
            f"{nouveau.get('a_jour_au')}) : importer sous un autre --texte-id et --sortie, "
            "jamais mélanger deux versions dans un même article"
        )
    if fusion.erreurs:
        return fusion
    anciens = {a["id"]: a for a in existant.get("articles", [])}
    resultat: list[dict[str, Any]] = [dict(a) for a in anciens.values()]
    index = {a["id"]: i for i, a in enumerate(resultat)}
    for neuf in nouveau["articles"]:
        ident = neuf["id"]
        if ident not in index:
            resultat.append(neuf)
            diffs["ajoutes"].append(ident)
            continue
        actuel = resultat[index[ident]]
        for cle in _CHAMPS_IMPORT:
            if cle in neuf and cle not in actuel:
                actuel[cle] = neuf[cle]
        if not actuel.get(champ):
            actuel[champ] = neuf[champ]
            diffs["completes"].append(ident)
        elif actuel[champ] == neuf[champ]:
            diffs["identiques"].append(ident)
        elif _protege(actuel):
            diffs["conflits_valides"].append(ident)
            fusion.extraits += [
                f"### {ident} (VALIDÉ : non modifié)",
                *_diff(actuel[champ], neuf[champ]),
            ]
        else:
            fusion.archives.append(
                {
                    "id": ident,
                    "champ": champ,
                    "texte": actuel[champ],
                    "version": actuel.get("version"),
                }
            )
            actuel[champ] = neuf[champ]
            for cle in ("pages", "notes", "mention", "ocr"):
                if cle in neuf:
                    actuel[cle] = neuf[cle]
                else:
                    actuel.pop(cle, None)
            diffs["remplaces"].append(ident)
            fusion.extraits += [
                f"### {ident} (remplacé, ancien archivé)",
                *_diff(fusion.archives[-1]["texte"], neuf[champ]),
            ]  # type: ignore[arg-type]
    nouveaux_ids = {a["id"] for a in nouveau["articles"]}
    diffs["absents"] = [i for i in anciens if i not in nouveaux_ids]
    fusion.donnees["articles"] = resultat
    for cle in ("publication", "officiel"):
        if cle in nouveau and cle not in fusion.donnees:
            fusion.donnees[cle] = nouveau[cle]
    fusion.donnees.setdefault("id", nouveau["id"])
    fusion.donnees.setdefault("a_jour_au", nouveau.get("a_jour_au"))
    notes = list(fusion.donnees.get("notes") or [])
    notes += [n for n in nouveau.get("notes") or [] if n not in notes]
    if notes:
        fusion.donnees["notes"] = notes
    imports = list(fusion.donnees.get("imports") or [])
    for i in nouveau.get("imports") or []:
        if not any(
            x.get("sha256") == i.get("sha256") and x.get("langue") == i.get("langue")
            for x in imports
        ):
            imports.append(i)
    if imports:
        fusion.donnees["imports"] = imports
    # L'ordre des clés reste lisible : métadonnées puis articles.
    articles = fusion.donnees.pop("articles")
    fusion.donnees["articles"] = articles
    return fusion


def deja_importe(existant: dict[str, Any] | None, empreinte: str, langue: str) -> bool:
    if not existant:
        return False
    if any(
        i.get("sha256") == empreinte and i.get("langue", "fr") == langue
        for i in existant.get("imports") or []
    ):
        return True
    return empreinte[:16] in str(existant.get("source", ""))  # imports d'avant ce champ


# ============================================================================== commande

ENTETE = (
    "# GÉNÉRÉ par scripts/importer_csp.py : ne pas modifier le texte des articles à la main.\n"
    "# Texte recopié mot pour mot du PDF ; NON RELU par un juriste (voir statut_validation).\n"
    "# a_valider: true -> servi seulement en démo (SAWTI_ARTICLES_NON_VALIDES=true).\n"
)


def _dump(donnees: object) -> str:
    return yaml.safe_dump(donnees, allow_unicode=True, sort_keys=False, width=100)


def importer(
    pdf: Path,
    sortie: Path,
    *,
    langue: str = "fr",
    profil: Profil | None = None,
    ocr: Ocr | None = None,
    appliquer: bool = False,
    dossier_rapports: Path | None = None,
    fin: re.Pattern[str] | None = _FIN_DU_CODE,
    aujourd_hui: dt.date | None = None,
) -> Rapport:
    """Lit, découpe, contrôle, compare ; écrit dans content/ seulement si ``appliquer`` et sans
    erreur fatale. Renvoie le rapport (écrit aussi en JSON et Markdown)."""
    aujourd_hui = aujourd_hui or dt.date.today()
    contenu = pdf.read_bytes()
    empreinte = hashlib.sha256(contenu).hexdigest()
    profil = profil or profil_csp_fr(empreinte)
    rapport = Rapport(
        fichier=pdf.name,
        sha256=empreinte,
        date_import=aujourd_hui.isoformat(),
        langue=langue,
        texte_id=profil.texte_id,
    )
    dossier_rapports = dossier_rapports or RACINE / "data" / "imports"
    base = dossier_rapports / f"{profil.texte_id}_{langue}_{empreinte[:8]}"

    def terminer() -> Rapport:
        dossier_rapports.mkdir(parents=True, exist_ok=True)
        base.with_suffix(".rapport.json").write_text(
            json.dumps(asdict(rapport), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        base.with_suffix(".rapport.md").write_text(rapport.markdown(), encoding="utf-8")
        return rapport

    try:
        lecture = lire_pdf(pdf, ocr)
    except Exception as e:  # PDF corrompu : erreur fatale, rapport quand même
        rapport.erreurs.append(f"lecture du PDF impossible : {e.__class__.__name__} {e}")
        return terminer()
    pages = lecture.pages
    rapport.outil = lecture.outil + (f" + {lecture.ocr}" if lecture.ocr else "")
    rapport.pages = len(pages)
    rapport.pages_extraites = sum(p.etat in ("texte", "ocr") for p in pages)
    rapport.pages_ocr = [p.numero for p in pages if p.etat == "ocr"]
    rapport.pages_sans_texte = [p.numero for p in pages if p.etat == "vide"]
    rapport.pages_illisibles = [p.numero for p in pages if p.etat == "illisible"]
    rapport.pages_ordre_douteux = [p.numero for p in pages if p.etat == "ordre_douteux"]
    rapport.formes_corrigees = sum(p.formes_corrigees for p in pages)
    rapport.marques_bidi_retirees = sum(p.marques_bidi for p in pages)
    for numero, erreur in lecture.erreurs_ocr.items():
        rapport.erreurs.append(f"page {numero} : OCR en échec ({erreur})")
    if not pages:
        rapport.erreurs.append("PDF sans aucune page")
    elif len(rapport.pages_sans_texte) * 2 > len(pages):
        rapport.erreurs.append(
            f"{len(rapport.pages_sans_texte)} pages sur {len(pages)} sans texte : PDF scanné ? "
            + ("OCR en échec" if ocr else "relancer avec --ocr")
        )
    elif rapport.pages_sans_texte:
        rapport.avertissements.append(
            f"pages sans texte (blanches ou scannées) : {rapport.pages_sans_texte}"
        )
    for p in pages:
        if p.etat in ("illisible", "ordre_douteux") and p.numero not in lecture.erreurs_ocr:
            rapport.erreurs.append(
                f"page {p.numero} : {p.erreur}" + ("" if ocr else " ; relancer avec --ocr")
            )
    if rapport.formes_corrigees:
        rapport.avertissements.append(
            f"{rapport.formes_corrigees} glyphes arabes ramenés aux lettres de base (NFKC)"
        )
    utiles = [p.texte if p.etat in ("texte", "ocr") else "" for p in pages]
    autre = _ARTICLE_AR if langue == "fr" else _ARTICLE
    if sum(bool(autre.match(ligne)) for t in utiles for ligne in t.splitlines()) >= 3:
        rapport.avertissements.append(
            "en-têtes d'articles dans l'autre langue : document bilingue ? importer chaque "
            "langue séparément (--langue)"
        )
    decoupage = decouper_detail(utiles, langue, fin, frozenset(rapport.pages_ocr))
    rapport.articles_detectes = len(decoupage.articles)
    rapport.notes = len(decoupage.notes)
    rapport.notes_rattachees = sum(len(v) for v in decoupage.rattachements.values())
    rapport.avertissements += decoupage.avertissements
    _controler(decoupage, rapport, profil.texte_id)
    import_source: dict[str, object] = {
        "fichier": pdf.name,
        "sha256": empreinte,
        "date": aujourd_hui.isoformat(),
        "langue": langue,
        "pages": len(pages),
        "pages_ocr": rapport.pages_ocr,
        "outil": rapport.outil,
    }
    nouveau = vers_yaml(
        decoupage.articles,
        profil.source,
        aujourd_hui,
        rapport,
        profil=profil,
        langue=langue,
        decoupage=decoupage,
        import_source=import_source,
    )
    if not rapport.articles:
        rapport.erreurs.append("aucun article reconnu")
    existant = yaml.safe_load(sortie.read_text(encoding="utf-8")) if sortie.is_file() else None
    rapport.deja_importe = deja_importe(existant, empreinte, langue)
    if rapport.deja_importe:
        rapport.avertissements.append("ce fichier (même sha256) a déjà été importé")
    fusion = fusionner(existant, nouveau, langue)
    rapport.erreurs += fusion.erreurs
    rapport.differences = fusion.differences
    if fusion.differences.get("conflits_valides"):
        rapport.a_revoir += [
            f"{i} : article validé, le nouvel import diffère (non écrasé)"
            for i in fusion.differences["conflits_valides"]
        ]
    if fusion.differences.get("absents") and existant is not None:
        rapport.avertissements.append(
            f"{len(fusion.differences['absents'])} article(s) existant(s) absent(s) du nouvel "
            "import : gardés"
        )
    dossier_rapports.mkdir(parents=True, exist_ok=True)
    base.with_suffix(".candidat.yaml").write_text(ENTETE + _dump(fusion.donnees), encoding="utf-8")
    if fusion.extraits:
        base.with_suffix(".diff.md").write_text("\n".join(fusion.extraits) + "\n", encoding="utf-8")
    if appliquer and not rapport.erreurs:
        if fusion.archives:
            historique = sortie.parent / "historique" / f"{profil.texte_id}.yaml"
            historique.parent.mkdir(parents=True, exist_ok=True)
            anciens = (
                yaml.safe_load(historique.read_text(encoding="utf-8")) or []
                if historique.is_file()
                else []
            )
            for a in fusion.archives:
                a["archive_le"] = aujourd_hui.isoformat()
                a["remplace_par_import"] = empreinte[:16]
            historique.write_text(
                "# Anciennes versions remplacées par un import (jamais supprimées).\n"
                + _dump(anciens + fusion.archives),
                encoding="utf-8",
            )
        sortie.parent.mkdir(parents=True, exist_ok=True)
        sortie.write_text(ENTETE + _dump(fusion.donnees), encoding="utf-8")
    return terminer()


def main() -> int:
    # Console Windows (cp1252) : l'arabe s'affiche « ? » au lieu de planter ; les rapports
    # écrits sur disque restent en UTF-8 complet.
    for flux in (sys.stdout, sys.stderr):
        if hasattr(flux, "reconfigure"):
            flux.reconfigure(errors="replace")
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("pdf", type=Path)
    p.add_argument("--sortie", type=Path, default=None)
    p.add_argument("--langue", choices=("fr", "ar"), default="fr")
    p.add_argument("--ocr", action="store_true", help="OCR Tesseract des pages sans texte")
    p.add_argument("--appliquer", action="store_true", help="écrire dans content/ (sinon essai)")
    p.add_argument("--texte-id", default="csp")
    p.add_argument("--titre", default=None, help="ex. « Code du travail »")
    p.add_argument(
        "--source", default=None, help="provenance exacte du PDF (obligatoire hors CSP fr)"
    )
    p.add_argument("--publication", default=None)
    p.add_argument("--a-jour-au", default=None, help="date de la dernière modification incluse")
    p.add_argument("--fin", default=None, help="regex de la ligne où s'arrête le texte")
    p.add_argument("--rapports", type=Path, default=None)
    args = p.parse_args()

    empreinte = hashlib.sha256(args.pdf.read_bytes()).hexdigest()
    if args.texte_id == "csp" and args.langue == "fr" and not args.source:
        profil = profil_csp_fr(empreinte)
    else:
        if not (args.source and args.titre and args.a_jour_au):
            print("ERREUR : --source, --titre et --a-jour-au sont obligatoires.", file=sys.stderr)
            return 2
        profil = Profil(
            args.texte_id, args.titre, args.source, args.publication, args.a_jour_au, False
        )
    fin = re.compile(args.fin) if args.fin else (_FIN_DU_CODE if args.texte_id == "csp" else None)
    sortie = args.sortie or RACINE / "content" / "articles" / f"{args.texte_id}.yaml"
    ocr = None
    if args.ocr:
        try:
            ocr = Ocr("ara+fra" if args.langue == "ar" else "fra+ara")
        except OcrIndisponible as e:
            print(f"ERREUR : {e}", file=sys.stderr)
            return 2
    rapport = importer(
        args.pdf,
        sortie,
        langue=args.langue,
        profil=profil,
        ocr=ocr,
        appliquer=args.appliquer,
        dossier_rapports=args.rapports,
        fin=fin,
    )
    print(f"Sortie : {sortie}")
    print("\n".join(rapport.lignes()))
    dossier = args.rapports or RACINE / "data" / "imports"
    print(f"Rapport : {dossier / f'{profil.texte_id}_{args.langue}_{empreinte[:8]}.rapport.md'}")
    if rapport.erreurs:
        print("Rien n'a été écrit dans content/ (erreurs fatales).", file=sys.stderr)
        return 2
    if not args.appliquer:
        print("Essai seulement : relancer avec --appliquer pour écrire dans content/.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
