"""Logique de mcp-droits : déterministe, sans base de données, sans LLM.

Ce serveur n'a accès qu'au catalogue (content/). La situation lui est transmise par la
boucle d'agent, qui la lit dans mcp-dossier.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping

from pydantic import BaseModel

from mcp_servers.common import Refus
from mcp_servers.rules import Catalogue, chercher_droits
from mcp_servers.rules.models import (
    PARTIES_FICHE,
    Statut,
    StatutValidation,
    TypeBureau,
    Valeur,
)
from mcp_servers.rules.texte import termes_de_recherche

# Mots vides ignorés par la recherche d'articles (sinon « de », « la » matchent tout).
_MOTS_VIDES = frozenset(
    "les des une dans par pour sur aux que qui est sont son ses leur leurs elle ils "  # noqa: SIM905
    "cette ces ont avec pas plus tout ou du de la le et en a au il un ne se sa".split()
)


def _racines(termes: set[str]) -> set[str]:
    """Termes de recherche sans mots vides, au singulier (« enfants » -> « enfant »)."""
    sortie = set()
    for t in termes:
        if t in _MOTS_VIDES or (len(t) < 3 and not t.isdigit()):
            continue
        if t.isascii() and len(t) > 4 and t[-1] in "sx":
            t = t[:-1]
        sortie.add(t)
    return sortie


# ----------------------------------------------------------------------------- sorties


class DroitEvalue(BaseModel):
    droit_id: str
    nom_fr: str
    nom_darija: str
    statut: Statut
    manque: list[str]
    raisons: list[str]
    source: str
    statut_reel: str
    a_valider: bool
    urgence: int


class InformationManquante(BaseModel):
    cle: str
    description: str
    nb_droits: int  # combien de droits cette réponse ferait avancer


class ResultatChercherDroits(BaseModel):
    droits: list[DroitEvalue]
    informations_manquantes: list[InformationManquante]


class PartieDeFiche(BaseModel):
    droit_id: str
    partie: str
    nom_fr: str
    nom_darija: str
    texte_fr: str
    texte_darija: str
    statut_reel: str
    a_valider: bool


class ArticleCite(BaseModel):
    id: str
    texte_de_loi: str
    reference: str
    texte_fr: str | None
    texte_ar: str | None
    source: str
    valideur: str
    a_valider: bool = False  # texte officiel importé, pas encore relu par un juriste
    statut_validation: str = "valide"  # a_valider | en_verification | valide (jamais obsolete)


class ResultatChercherArticle(BaseModel):
    articles: list[ArticleCite]
    message: str
    # Vrai si un article n'est pas encore relu : le vérificateur exige alors une réponse
    # prudente (« pas encore vérifié ») et la proposition de l'aide judiciaire.
    source_non_validee: bool = False


class BureauTrouve(BaseModel):
    id: str
    type: str
    nom_fr: str
    nom_darija: str
    adresse: str
    horaires: str
    fictif: bool


class ResultatTrouverBureau(BaseModel):
    bureaux: list[BureauTrouve]
    message: str


# ----------------------------------------------------------------------------- service


class DroitsService:
    def __init__(self, catalogue: Catalogue, articles_non_valides: bool = False) -> None:
        self.catalogue = catalogue
        # Démo seulement : sert aussi les articles importés que nul juriste n'a encore relus.
        self.articles_non_valides = articles_non_valides
        self._index = [
            (
                texte,
                a,
                _racines(termes_de_recherche(" ".join((*a.mots_cles, a.reference)))),
                _racines(termes_de_recherche(f"{a.texte_fr or ''} {a.texte_ar or ''}")),
            )
            for texte in catalogue.textes_de_loi
            for a in texte.articles
        ]
        self._frequence = Counter(t for _, _, cles, corps in self._index for t in cles | corps)
        tailles = [len(corps) for *_, corps in self._index] or [1]
        self._taille_moyenne = max(1.0, sum(tailles) / len(tailles))

    def _poids(self, terme: str) -> float:
        """Poids d'un terme : log(N / nombre d'articles qui le contiennent)."""
        return math.log(1 + len(self._index) / self._frequence[terme])

    def _valider_situation(self, situation: Mapping[str, Valeur]) -> None:
        for cle, valeur in situation.items():
            if cle not in self.catalogue.cles:
                raise Refus(f"clé de situation inconnue : '{cle}'")
            if not self.catalogue.cles[cle].accepte(valeur):
                raise Refus(f"valeur refusée pour '{cle}' : {valeur!r}")

    def chercher_droits(self, situation: Mapping[str, Valeur]) -> ResultatChercherDroits:
        self._valider_situation(situation)
        resultats = chercher_droits(self.catalogue.regles.values(), situation)
        droits = []
        for r in resultats:
            fiche = self.catalogue.fiches[r.droit_id]
            droits.append(
                DroitEvalue(
                    droit_id=r.droit_id,
                    nom_fr=fiche.nom_fr,
                    nom_darija=fiche.nom_darija,
                    statut=r.statut,
                    manque=list(r.manque),
                    raisons=list(r.raisons),
                    source=r.source,
                    statut_reel=r.statut_reel,
                    a_valider=fiche.a_valider,
                    urgence=r.urgence,
                )
            )
        compte = Counter(cle for r in resultats for cle in r.manque)
        manquantes = [
            InformationManquante(
                cle=cle, description=self.catalogue.cles[cle].description, nb_droits=n
            )
            for cle, n in sorted(compte.items(), key=lambda kv: (-kv[1], kv[0]))
        ]
        return ResultatChercherDroits(droits=droits, informations_manquantes=manquantes)

    def lire_fiche(self, droit_id: str, partie: str) -> PartieDeFiche:
        fiche = self.catalogue.fiches.get(droit_id)
        if fiche is None:
            raise Refus(f"droit inconnu : '{droit_id}'. Droits : {sorted(self.catalogue.fiches)}")
        if partie not in PARTIES_FICHE:
            raise Refus(f"partie inconnue : '{partie}'. Parties : {list(PARTIES_FICHE)}")
        texte = fiche.parties[partie]
        return PartieDeFiche(
            droit_id=droit_id,
            partie=partie,
            nom_fr=fiche.nom_fr,
            nom_darija=fiche.nom_darija,
            texte_fr=texte.fr,
            texte_darija=texte.darija,
            statut_reel=fiche.statut_reel,
            a_valider=fiche.a_valider,
        )

    def chercher_article(self, question: str, maximum: int = 4) -> ResultatChercherArticle:
        q = _racines(termes_de_recherche(question))
        notes: list[tuple[float, ArticleCite]] = []
        for texte, a, cles, corps in self._index:
            if a.a_valider and not self.articles_non_valides:
                continue
            if a.statut == StatutValidation.OBSOLETE:
                continue  # abrogé ou remplacé : jamais présenté comme le droit en vigueur
            # Un mot rare pèse plus qu'un mot fréquent ; mots-clés et référence comptent double ;
            # un long article ne gagne pas juste parce qu'il contient beaucoup de mots.
            longueur = math.sqrt(max(1.0, len(corps) / self._taille_moyenne))
            score = (
                sum(2 * self._poids(t) for t in q & cles)
                + sum(self._poids(t) for t in q & corps) / longueur
            )
            if score:
                cite = ArticleCite(
                    id=a.id,
                    texte_de_loi=texte.texte,
                    reference=a.reference,
                    texte_fr=a.texte_fr,
                    texte_ar=a.texte_ar,
                    source=texte.source,
                    valideur=a.valideur,
                    a_valider=a.a_valider,
                    statut_validation=a.statut.value,
                )
                notes.append((score, cite))
        notes.sort(key=lambda n: (-n[0], n[1].id))
        articles = [a for _, a in notes[:maximum]]
        message = (
            "Articles cités mot pour mot. Les expliquer simplement, en citant la référence ; ils "
            "ne disent pas si la personne a droit à quelque chose : seul chercher_droits le dit."
            if articles
            else "Aucun article validé ne correspond. Ne citer aucun article."
        )
        if any(a.a_valider for a in articles):
            prudence = self.catalogue.recherche.prudence
            message += (
                " Texte officiel importé, PAS ENCORE RELU par un juriste (peut-être pas à jour)."
                " Explique quand même ce que dit l'article, puis dis-le avec ces mots exacts :"
                f" « {prudence.fr[0]} » (reponse_fr) et « {prudence.darija[0]} »"
                " (reponse_darija), et propose l'aide judiciaire (الإعانة العدلية)."
            )
        return ResultatChercherArticle(
            articles=articles,
            message=message,
            source_non_validee=any(a.a_valider for a in articles),
        )

    def trouver_bureau(self, type: TypeBureau, gouvernorat: str) -> ResultatTrouverBureau:
        if gouvernorat not in self.catalogue.gouvernorats:
            raise Refus(f"gouvernorat inconnu : '{gouvernorat}'")
        bureaux = [
            BureauTrouve(**b.model_dump(exclude={"gouvernorat"}))
            for b in self.catalogue.bureaux
            if b.type == type and b.gouvernorat == gouvernorat
        ]
        if not bureaux:
            message = "Aucun bureau connu pour ce type dans ce gouvernorat. Ne rien inventer."
        elif any(b.fictif for b in bureaux):
            message = "Données fictives de démonstration."
        else:
            message = ""
        return ResultatTrouverBureau(bureaux=bureaux, message=message)
