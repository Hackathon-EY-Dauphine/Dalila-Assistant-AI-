"""Chargement et validation croisée du dossier content/.

Toute incohérence (clé inconnue, valeur hors liste, fiche absente…) fait échouer le
chargement avec la liste complète des erreurs : un catalogue invalide ne démarre jamais.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from mcp_servers.rules.models import (
    Bureau,
    CleSituation,
    ConfigDocuments,
    ConfigRecherche,
    ConfigSecurite,
    ConfigUrgence,
    Fiche,
    MotFrancais,
    PromessesInterdites,
    Regle,
    SiteOfficiel,
    TermeGlossaire,
    TexteDeLoi,
    feuilles_de,
)
from mcp_servers.rules.texte import normaliser, sans_prefixe


class CatalogueError(Exception):
    def __init__(self, erreurs: list[str]) -> None:
        self.erreurs = erreurs
        super().__init__("catalogue invalide :\n- " + "\n- ".join(erreurs))


@dataclass(frozen=True)
class Catalogue:
    cles: dict[str, CleSituation]
    regles: dict[str, Regle]
    fiches: dict[str, Fiche]
    glossaire: dict[str, TermeGlossaire]
    mots_francais: tuple[MotFrancais, ...]
    promesses: PromessesInterdites
    sites: tuple[SiteOfficiel, ...]
    bureaux: tuple[Bureau, ...]
    urgence: ConfigUrgence
    securite: ConfigSecurite
    textes_de_loi: tuple[TexteDeLoi, ...]
    recherche: ConfigRecherche
    documents: ConfigDocuments
    # Mot normalisé sans article -> valeur, pour lire « زوز » comme « 2 ».
    nombres_en_lettres: dict[str, int] = field(default_factory=dict)

    @property
    def gouvernorats(self) -> tuple[str, ...]:
        return self.cles["gouvernorat"].valeurs or ()


def dossier_content_par_defaut() -> Path:
    env = os.environ.get("SAWTI_CONTENT_DIR")
    return Path(env) if env else Path(__file__).resolve().parents[2] / "content"


def _lire(chemin: Path) -> Any:
    with chemin.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def _charger_par_fichier[T](dossier: Path, modele: type[T], erreurs: list[str]) -> dict[str, T]:
    objets: dict[str, T] = {}
    for chemin in sorted(dossier.glob("*.yaml")):
        try:
            obj = modele(**_lire(chemin))
        except (ValidationError, TypeError, ValueError) as e:
            erreurs.append(f"{chemin.name} : {e}")
            continue
        obj_id = getattr(obj, "id")  # noqa: B009
        if obj_id != chemin.stem:
            erreurs.append(f"{chemin.name} : id '{obj_id}' différent du nom de fichier")
        objets[obj_id] = obj
    return objets


def _verifier_valeur(
    cles: dict[str, CleSituation], cle: str, valeur: object, ou: str, erreurs: list[str]
) -> None:
    if cle not in cles:
        erreurs.append(f"{ou} : clé inconnue '{cle}' (absente de situation_cles.yaml)")
    elif not cles[cle].accepte(valeur):
        erreurs.append(f"{ou} : valeur {valeur!r} refusée pour '{cle}'")


def _verifier_regle(regle: Regle, cles: dict[str, CleSituation], erreurs: list[str]) -> None:
    ou = f"règle {regle.id}"
    for f in feuilles_de(regle.quand):
        if f.cle not in cles:
            erreurs.append(f"{ou} : clé inconnue '{f.cle}'")
            continue
        cle = cles[f.cle]
        if f.ops.egal is not None:
            _verifier_valeur(cles, f.cle, f.ops.egal, ou, erreurs)
        for v in f.ops.dans or ():
            _verifier_valeur(cles, f.cle, v, ou, erreurs)
        if (f.ops.min is not None or f.ops.max is not None) and cle.type != "int":
            erreurs.append(f"{ou} : min/max sur la clé non entière '{f.cle}'")
    for i, cas in enumerate(regle.tests, start=1):
        for k, v in cas.situation.items():
            _verifier_valeur(cles, k, v, f"{ou}, test {i}", erreurs)
        for k in cas.attendu.manque:
            if k not in cles:
                erreurs.append(f"{ou}, test {i} : clé manquante inconnue '{k}'")


def charger_catalogue(dossier: Path | None = None) -> Catalogue:
    racine = dossier or dossier_content_par_defaut()
    erreurs: list[str] = []

    cles = {k: CleSituation(**v) for k, v in _lire(racine / "situation_cles.yaml").items()}
    if "gouvernorat" not in cles:
        erreurs.append("situation_cles.yaml : la clé 'gouvernorat' est obligatoire")

    regles = _charger_par_fichier(racine / "regles", Regle, erreurs)
    fiches = _charger_par_fichier(racine / "droits", Fiche, erreurs)

    for regle in regles.values():
        _verifier_regle(regle, cles, erreurs)
        if regle.id not in fiches:
            erreurs.append(f"règle {regle.id} : aucune fiche content/droits/{regle.id}.yaml")

    glossaire_brut = _lire(racine / "glossaire.yaml")["termes"]
    glossaire = {t["notion"]: TermeGlossaire(**t) for t in glossaire_brut}
    if len(glossaire) != len(glossaire_brut):
        erreurs.append("glossaire.yaml : notions en double")

    mots = tuple(MotFrancais(**m) for m in _lire(racine / "mots_francais_interdits.yaml")["mots"])
    for m in mots:
        if m.remplacer_par and m.remplacer_par not in glossaire:
            erreurs.append(f"mot interdit '{m.fr}' : notion '{m.remplacer_par}' hors glossaire")

    promesses = PromessesInterdites(**_lire(racine / "promesses_interdites.yaml"))
    sites = tuple(SiteOfficiel(**s) for s in _lire(racine / "sites_officiels.yaml")["sites"])

    bureaux: list[Bureau] = []
    gouvernorats = (cles["gouvernorat"].valeurs or ()) if "gouvernorat" in cles else ()
    for chemin in sorted((racine / "bureaux").glob("*.yaml")):
        donnees = _lire(chemin)
        gouv = donnees["gouvernorat"]
        if gouv not in gouvernorats:
            erreurs.append(f"bureaux/{chemin.name} : gouvernorat inconnu '{gouv}'")
        for b in donnees["bureaux"]:
            bureaux.append(Bureau(gouvernorat=gouv, fictif=donnees["fictif"], **b))
    ids_bureaux = [b.id for b in bureaux]
    if len(set(ids_bureaux)) != len(ids_bureaux):
        erreurs.append("bureaux : identifiants en double")

    urgence = ConfigUrgence(**_lire(racine / "urgence.yaml"))
    securite = ConfigSecurite(**_lire(racine / "securite.yaml"))
    recherche = ConfigRecherche(**_lire(racine / "recherche.yaml"))
    if recherche.droit_a_proposer not in fiches:
        erreurs.append(f"recherche.yaml : droit_a_proposer inconnu '{recherche.droit_a_proposer}'")
    documents = ConfigDocuments(**_lire(racine / "documents" / "types.yaml"))
    ids_types = [t.id for t in documents.types]
    if len(set(ids_types)) != len(ids_types) or "inconnu" in ids_types:
        erreurs.append("documents/types.yaml : identifiants en double ou réservé ('inconnu')")
    for t in documents.types:
        for d in t.droits_lies:
            if d not in fiches:
                erreurs.append(f"documents/types.yaml : {t.id} lié au droit inconnu '{d}'")
        if t.urgence and t.urgence.role not in t.roles_dates:
            erreurs.append(f"documents/types.yaml : {t.id}, urgence sur une date non lue")

    textes: list[TexteDeLoi] = []
    dossier_articles = racine / "articles"
    if dossier_articles.is_dir():
        for chemin in sorted(dossier_articles.glob("*.yaml")):
            try:
                textes.append(TexteDeLoi(**_lire(chemin)))
            except (ValidationError, TypeError) as e:
                erreurs.append(f"articles/{chemin.name} : {e}")
    ids_articles = [a.id for t in textes for a in t.articles]
    if len(set(ids_articles)) != len(ids_articles):
        erreurs.append("articles : identifiants en double")
    ids_textes = [t.id for t in textes if t.id]
    if len(set(ids_textes)) != len(ids_textes):
        erreurs.append("articles : deux textes de loi avec le même id")

    nombres_en_lettres: dict[str, int] = {}
    chemin_nombres = racine / "nombres_en_lettres.yaml"
    if chemin_nombres.is_file():
        for langue, liste in _lire(chemin_nombres).items():
            for mot, valeur in liste.items():
                if not isinstance(valeur, int) or isinstance(valeur, bool):
                    erreurs.append(f"nombres_en_lettres.yaml : « {mot} » ({langue}) pas un entier")
                    continue
                nombres_en_lettres[sans_prefixe(normaliser(str(mot)))] = valeur

    if erreurs:
        raise CatalogueError(erreurs)

    return Catalogue(
        cles=cles,
        regles=regles,
        fiches=fiches,
        glossaire=glossaire,
        mots_francais=mots,
        promesses=promesses,
        sites=sites,
        bureaux=tuple(bureaux),
        urgence=urgence,
        securite=securite,
        textes_de_loi=tuple(textes),
        recherche=recherche,
        documents=documents,
        nombres_en_lettres=nombres_en_lettres,
    )
