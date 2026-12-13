"""Modèles Pydantic du contenu juridique (règles, fiches, listes de contrôle).

Ces modèles décrivent la *forme* du contenu. Le contenu lui-même (droits, conditions,
textes) vit uniquement dans content/.
"""

from __future__ import annotations

import datetime as dt
import re
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# Valeur d'une information de situation : booléen, entier ou valeur d'énumération.
Valeur = bool | int | str


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --------------------------------------------------------------------------- situation


class CleSituation(_Strict):
    """Une clé de la liste fermée des informations qu'on peut noter sur une situation."""

    type: Literal["enum", "bool", "int"]
    description: str
    valeurs: tuple[str, ...] | None = None
    min: int | None = None
    max: int | None = None

    @model_validator(mode="after")
    def _coherence(self) -> CleSituation:
        if self.type == "enum" and not self.valeurs:
            raise ValueError("une clé 'enum' doit lister ses valeurs")
        if self.type != "enum" and self.valeurs is not None:
            raise ValueError("seule une clé 'enum' a des valeurs")
        if self.type != "int" and (self.min is not None or self.max is not None):
            raise ValueError("min/max réservés aux clés 'int'")
        return self

    def accepte(self, valeur: object) -> bool:
        if self.type == "bool":
            return isinstance(valeur, bool)
        if self.type == "int":
            if isinstance(valeur, bool) or not isinstance(valeur, int):
                return False
            return (self.min is None or valeur >= self.min) and (
                self.max is None or valeur <= self.max
            )
        return isinstance(valeur, str) and valeur in (self.valeurs or ())


# --------------------------------------------------------------------------- conditions


class Operateurs(_Strict):
    egal: Valeur | None = None
    min: int | None = None
    max: int | None = None
    dans: tuple[Valeur, ...] | None = None

    @model_validator(mode="after")
    def _au_moins_un(self) -> Operateurs:
        if all(v is None for v in (self.egal, self.min, self.max, self.dans)):
            raise ValueError("une condition doit avoir au moins un opérateur")
        return self


class Feuille(_Strict):
    """Condition sur une seule clé, ex. ``statut_marital: {egal: divorcee}``."""

    cle: str
    ops: Operateurs


class Tout(_Strict):
    tout: tuple[Condition, ...] = Field(min_length=1)


class UnParmi(_Strict):
    un_parmi: tuple[Condition, ...] = Field(min_length=1)


Condition = Tout | UnParmi | Feuille


def parser_condition(brut: Any) -> Condition:
    """Transforme le YAML d'une condition en arbre de modèles."""
    if isinstance(brut, Tout | UnParmi | Feuille):
        return brut
    if not isinstance(brut, dict) or len(brut) != 1:
        raise ValueError(f"condition invalide (un seul élément attendu) : {brut!r}")
    ((cle, contenu),) = brut.items()
    if cle in ("tout", "un_parmi"):
        if not isinstance(contenu, list):
            raise ValueError(f"'{cle}' attend une liste")
        enfants = tuple(parser_condition(c) for c in contenu)
        return Tout(tout=enfants) if cle == "tout" else UnParmi(un_parmi=enfants)
    if not isinstance(contenu, dict):
        raise ValueError(f"opérateurs attendus pour '{cle}'")
    return Feuille(cle=cle, ops=Operateurs(**contenu))


Tout.model_rebuild()
UnParmi.model_rebuild()


def cles_de(condition: Condition) -> set[str]:
    if isinstance(condition, Feuille):
        return {condition.cle}
    enfants = condition.tout if isinstance(condition, Tout) else condition.un_parmi
    return set().union(*(cles_de(c) for c in enfants))


def feuilles_de(condition: Condition) -> list[Feuille]:
    if isinstance(condition, Feuille):
        return [condition]
    enfants = condition.tout if isinstance(condition, Tout) else condition.un_parmi
    return [f for c in enfants for f in feuilles_de(c)]


# --------------------------------------------------------------------------- règles


class Statut(StrEnum):
    ELIGIBLE = "eligible"
    NON_ELIGIBLE = "non_eligible"
    MANQUE = "manque"


_MANQUE_RE = re.compile(r"^manque\s*\[(?P<cles>[^\]]*)\]$")


class Attendu(_Strict):
    statut: Statut
    manque: tuple[str, ...] = ()

    @classmethod
    def depuis_texte(cls, texte: str) -> Attendu:
        """Lit ``eligible``, ``non_eligible`` ou ``manque [cle1, cle2]``."""
        texte = texte.strip()
        if m := _MANQUE_RE.match(texte):
            cles = tuple(sorted(c.strip() for c in m["cles"].split(",") if c.strip()))
            if not cles:
                raise ValueError("'manque' doit lister au moins une clé")
            return cls(statut=Statut.MANQUE, manque=cles)
        return cls(statut=Statut(texte))


class CasTest(_Strict):
    situation: dict[str, Valeur]
    attendu: Attendu

    @field_validator("attendu", mode="before")
    @classmethod
    def _parser_attendu(cls, v: Any) -> Any:
        return Attendu.depuis_texte(v) if isinstance(v, str) else v


class Regle(_Strict):
    id: str
    source: str
    statut_reel: str
    version: dt.date
    valideur: str | None
    quand: Condition
    urgence: int = Field(ge=1, le=3)
    tests: tuple[CasTest, ...] = Field(min_length=1)

    @field_validator("quand", mode="before")
    @classmethod
    def _parser_quand(cls, v: Any) -> Condition:
        return parser_condition(v)


class ResultatDroit(_Strict):
    """Ce que le moteur renvoie pour un droit."""

    droit_id: str
    statut: Statut
    manque: tuple[str, ...] = ()
    raisons: tuple[str, ...] = ()
    source: str
    statut_reel: str
    regle_version: dt.date
    urgence: int


# --------------------------------------------------------------------------- fiches

PartieFiche = Literal["c_est_quoi", "es_tu_concernee", "pieces", "ou_aller", "delai", "ensuite"]
PARTIES_FICHE: tuple[PartieFiche, ...] = (
    "c_est_quoi",
    "es_tu_concernee",
    "pieces",
    "ou_aller",
    "delai",
    "ensuite",
)


class Texte(_Strict):
    fr: str = Field(min_length=1)
    darija: str = Field(min_length=1)


class Fiche(_Strict):
    id: str
    nom_fr: str
    nom_darija: str
    statut_reel: str
    version: dt.date
    valideur: str | None
    a_valider: bool
    parties: dict[PartieFiche, Texte]

    @model_validator(mode="after")
    def _toutes_les_parties(self) -> Fiche:
        manquantes = [p for p in PARTIES_FICHE if p not in self.parties]
        if manquantes:
            raise ValueError(f"parties manquantes : {manquantes}")
        if self.valideur is None and not self.a_valider:
            raise ValueError("une fiche sans valideur doit être marquée a_valider: true")
        return self


# --------------------------------------------------------------------------- listes


class TermeGlossaire(_Strict):
    notion: str
    fr: str
    darija: str
    a_eviter: tuple[str, ...] = ()
    # Terme technique : si reponse_fr le cite, reponse_darija doit utiliser ce mot-là.
    obligatoire: bool = False


class MotFrancais(_Strict):
    darija: str
    fr: str
    remplacer_par: str | None = None  # notion du glossaire


class PromessesInterdites(_Strict):
    fr: tuple[str, ...]
    darija: tuple[str, ...]


class SiteOfficiel(_Strict):
    domaine: str = Field(pattern=r"^[a-z0-9.-]+\.[a-z]{2,}$")
    nom: str
    a_verifier: bool = False
    # Pages d'où part l'indexation (scripts/indexer_sources.py) ; défaut : page d'accueil.
    pages_depart: tuple[str, ...] = ()

    def couvre(self, hote: str) -> bool:
        """L'hôte (« www.social.gov.tn ») appartient-il à ce site ?"""
        hote = hote.lower().rstrip(".")
        return hote == self.domaine or hote.endswith("." + self.domaine)


class ConfigRecherche(_Strict):
    droit_a_proposer: str  # id d'une fiche (aide judiciaire), proposée avec toute réponse prudente
    prudence: ExpressionsFrDarija  # au moins une, si la réponse s'appuie sur une recherche
    avertissement: Texte


class ExpressionsFrDarija(_Strict):
    fr: tuple[str, ...]
    darija: tuple[str, ...]


class ReponsesFixes(_Strict):
    urgence: Texte
    effacement: Texte
    repli: Texte


class ConfigSecurite(_Strict):
    expressions_effacer: ExpressionsFrDarija
    reponses: ReponsesFixes


RoleDate = Literal[
    "date_jugement", "date_debut_paiement", "date_audience", "date_courrier", "autre"
]


class UrgenceDocument(_Strict):
    role: RoleDate
    jours: int = Field(ge=1, le=365)


class TypeDocument(_Strict):
    id: str = Field(pattern=r"^[a-z_]+$")
    nom_fr: str
    nom_darija: str
    description_lecture: str  # pour le modèle de vision : à quoi reconnaître ce courrier
    explication: Texte
    roles_dates: tuple[RoleDate, ...]
    urgence: UrgenceDocument | None = None
    droits_lies: tuple[str, ...] = ()


class ConfigDocuments(_Strict):
    avertissement: Texte
    inconnu: Texte
    types: tuple[TypeDocument, ...]


class ConfigUrgence(_Strict):
    numero: str = Field(pattern=r"^\d{3,15}$")
    libelle_fr: str
    libelle_darija: str
    a_valider: bool


class Article(_Strict):
    """Article de loi cité mot pour mot, validé par un juriste.

    ``a_valider`` : importé du texte officiel par script, pas encore relu par un juriste.
    Servi seulement en mode démo (SAWTI_ARTICLES_NON_VALIDES), et signalé comme tel.
    """

    id: str
    reference: str
    texte_fr: str | None = None
    texte_ar: str | None = None
    mots_cles: tuple[str, ...] = ()
    valideur: str
    version: dt.date
    a_valider: bool = False

    @model_validator(mode="after")
    def _un_texte(self) -> Article:
        if not (self.texte_fr or self.texte_ar):
            raise ValueError("un article doit avoir son texte (fr ou ar)")
        return self


class TexteDeLoi(_Strict):
    texte: str
    source: str
    articles: tuple[Article, ...] = ()


TypeBureau = Literal[
    "cnss", "tribunal_premiere_instance", "aide_judiciaire", "action_sociale", "association"
]


class Bureau(_Strict):
    id: str
    type: TypeBureau
    gouvernorat: str
    nom_fr: str
    nom_darija: str
    adresse: str
    horaires: str
    fictif: bool
