"""Logique de mcp-droits : déterministe, sans base de données, sans LLM.

Ce serveur n'a accès qu'au catalogue (content/). La situation lui est transmise par la
boucle d'agent, qui la lit dans mcp-dossier.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping

from pydantic import BaseModel

from mcp_servers.common import Refus
from mcp_servers.rules import Catalogue, chercher_droits
from mcp_servers.rules.models import PARTIES_FICHE, Statut, TypeBureau, Valeur
from mcp_servers.rules.texte import termes_de_recherche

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


class ResultatChercherArticle(BaseModel):
    articles: list[ArticleCite]
    message: str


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
    def __init__(self, catalogue: Catalogue) -> None:
        self.catalogue = catalogue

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

    def chercher_article(self, question: str, maximum: int = 3) -> ResultatChercherArticle:
        q = termes_de_recherche(question)
        notes: list[tuple[int, ArticleCite]] = []
        for texte in self.catalogue.textes_de_loi:
            for a in texte.articles:
                vocabulaire = termes_de_recherche(" ".join((*a.mots_cles, a.reference)))
                score = len(q & vocabulaire)
                if score:
                    cite = ArticleCite(
                        id=a.id,
                        texte_de_loi=texte.texte,
                        reference=a.reference,
                        texte_fr=a.texte_fr,
                        texte_ar=a.texte_ar,
                        source=texte.source,
                        valideur=a.valideur,
                    )
                    notes.append((score, cite))
        notes.sort(key=lambda n: (-n[0], n[1].id))
        articles = [a for _, a in notes[:maximum]]
        message = (
            "Articles cités mot pour mot. Ils ne disent pas si la personne a droit à quelque "
            "chose : seul chercher_droits le dit."
            if articles
            else "Aucun article validé ne correspond. Ne citer aucun article."
        )
        return ResultatChercherArticle(articles=articles, message=message)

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
