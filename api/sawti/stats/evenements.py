"""Événements anonymes tirés des tours d'un appel.

Un événement ne contient QUE : type, droit_id, gouvernorat, tranche d'âge, jour. Aucun
téléphone, aucun identifiant de session ou d'utilisatrice, aucune heure, aucun texte.
Il ne peut donc pas être relié à un dossier, et il survit à « efface tout » (c'est un
compte, pas une donnée sur elle).

Dans un même appel, chaque fait n'est compté qu'une fois : un droit trouvé trois fois
pendant l'entretien reste un seul « droit_eligible ».
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import yaml
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session, sessionmaker

from mcp_servers.rules.loader import dossier_content_par_defaut
from sawti.dossier.models import Evenement, QuestionSansFiche

log = logging.getLogger("sawti.stats")

# ----------------------------------------------------------------------------- réglages


class TrancheAge(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    nom: str
    min: int
    max: int


class ConfigStats(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    seuil_masquage: int
    duree_max_jours: int
    tranches_age: list[TrancheAge]
    types: dict[str, str]

    def tranche(self, age: Any) -> str | None:
        if not isinstance(age, int) or isinstance(age, bool):
            return None
        return next((t.nom for t in self.tranches_age if t.min <= age <= t.max), None)


def charger_config_stats(dossier: Path | None = None) -> ConfigStats:
    chemin = (dossier or dossier_content_par_defaut()) / "stats.yaml"
    with chemin.open(encoding="utf-8") as f:
        return ConfigStats(**yaml.safe_load(f))


# ----------------------------------------------------------------------------- événements


@dataclass(frozen=True)
class EvenementAnonyme:
    type: str
    droit_id: str | None = None
    gouvernorat: str | None = None
    tranche_age: str | None = None


class TraceLike(Protocol):
    """Ce qu'on lit d'un appel d'outil (sawti.agent.outils.TraceOutil)."""

    nom: str
    arguments: dict[str, Any]
    resultat: Any
    erreur: str | None


LireSituation = Callable[[], Awaitable[Mapping[str, Any]]]

# Outils dont le résultat porte une liste « droits » [{droit_id, statut, …}].
_OUTILS_BILAN = ("chercher_droits", "deleguer_juridique")


class CollecteurAppel:
    """Traduit les tours d'UN appel en événements anonymes, sans doublon."""

    def __init__(self, config: ConfigStats) -> None:
        self._config = config
        self._deja: set[tuple[str, str | None]] = set()

    def questions_sans_fiche(self, outils: Iterable[TraceLike]) -> list[str]:
        """Questions hors catalogue de ce tour (pour les juristes), une fois par appel.

        Seules celles que mcp-recherche a acceptées : il refuse toute question qui contient
        un numéro ou un e-mail. Le texte est la reformulation de l'agent, pas sa voix.
        """
        sortie = []
        for t in outils:
            question = str(t.arguments.get("question", "")).strip()[:1000]
            cle = ("question", question)
            accepte = t.nom == "chercher_sources_officielles" and t.erreur is None
            if accepte and question and cle not in self._deja:
                self._deja.add(cle)
                sortie.append(question)
        return sortie

    def debut(self) -> list[EvenementAnonyme]:
        return self._nouveaux([("appel", None)], {})

    async def tour(
        self,
        outils: Iterable[TraceLike],
        alerte: str | None,
        lire_situation: LireSituation,
    ) -> list[EvenementAnonyme]:
        if alerte == "effacer":
            # Elle a demandé l'effacement : on ne garde que le fait, sans aucun attribut.
            return self._nouveaux([("effacement", None)], {})

        faits: list[tuple[str, str | None]] = []
        for t in outils:
            if t.erreur is not None:
                continue
            if t.nom in _OUTILS_BILAN and isinstance(t.resultat, Mapping):
                faits += [
                    ("droit_eligible", str(d["droit_id"]))
                    for d in t.resultat.get("droits", [])
                    if d.get("statut") == "eligible"
                ]
            elif t.nom == "urgence":
                faits.append(("urgence", None))
            elif t.nom == "transferer_humain":
                faits.append(("transfert_humain", None))

        faits = [f for f in dict.fromkeys(faits) if f not in self._deja]
        if not faits:
            return []
        try:
            situation = dict(await lire_situation())
        except Exception:
            log.warning("situation illisible : événements sans gouvernorat ni âge")
            situation = {}
        return self._nouveaux(faits, situation)

    def _nouveaux(
        self, faits: list[tuple[str, str | None]], situation: Mapping[str, Any]
    ) -> list[EvenementAnonyme]:
        gouvernorat = situation.get("gouvernorat")
        tranche = self._config.tranche(situation.get("age"))
        sortie = []
        for type_, droit_id in faits:
            if (type_, droit_id) in self._deja or type_ not in self._config.types:
                continue
            self._deja.add((type_, droit_id))
            sortie.append(
                EvenementAnonyme(
                    type=type_,
                    droit_id=droit_id,
                    gouvernorat=str(gouvernorat) if gouvernorat else None,
                    tranche_age=tranche,
                )
            )
        return sortie


# ----------------------------------------------------------------------------- écriture


class EcrivainStats:
    """Écrit dans stats.evenement. Une panne des statistiques ne coupe jamais un appel."""

    def __init__(
        self,
        sessions: sessionmaker[Session],
        aujourd_hui: Callable[[], dt.date] = dt.date.today,
    ) -> None:
        self._sessions = sessions
        self._aujourd_hui = aujourd_hui

    def ecrire(self, evenements: Iterable[EvenementAnonyme]) -> int:
        lignes = [
            Evenement(
                type=e.type,
                droit_id=e.droit_id,
                gouvernorat=e.gouvernorat,
                tranche_age=e.tranche_age,
                jour=self._aujourd_hui(),
            )
            for e in evenements
        ]
        if not lignes:
            return 0
        with self._sessions.begin() as s:
            s.add_all(lignes)
        return len(lignes)

    def ecrire_questions(self, questions: Iterable[str]) -> int:
        lignes = [QuestionSansFiche(question_fr=q, jour=self._aujourd_hui()) for q in questions]
        if lignes:
            with self._sessions.begin() as s:
                s.add_all(lignes)
        return len(lignes)

    async def ecrire_questions_sans_echec(self, questions: list[str]) -> None:
        if not questions:
            return
        try:
            await asyncio.to_thread(self.ecrire_questions, questions)
        except Exception:
            log.exception("questions sans fiche non écrites (l'appel continue)")

    async def ecrire_sans_echec(self, evenements: list[EvenementAnonyme]) -> None:
        if not evenements:
            return
        try:
            await asyncio.to_thread(self.ecrire, evenements)
        except Exception:
            log.exception("statistiques non écrites (l'appel continue)")
