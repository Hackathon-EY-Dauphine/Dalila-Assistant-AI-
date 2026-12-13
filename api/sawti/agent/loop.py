"""Boucle d'agent maison (PLAN §3.2–3.5), explicable ligne par ligne.

Un tour :
1. Contrôle de sécurité (code, avant tout LLM) : urgence ou « efface tout ».
2. L'agent réfléchit et appelle au plus ``max_outils`` outils (exécutés en parallèle quand
   ils sont demandés ensemble, résultats renvoyés dans le même tour).
3. Il rend sa réponse finale en JSON : compris_fr / reponse_fr / reponse_darija / type.
4. Le vérificateur (code) la contrôle. Refus : l'agent refait UNE fois avec le motif.
   Second refus : Sawti lit la dernière fiche validée, ou une phrase de repli.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from mcp_servers.rules import Catalogue
from sawti.agent.llm.base import LLM, AppelOutil, LLMIndisponible, Message
from sawti.agent.outils import OUTILS_ECRITURE, BoiteOutils, TraceOutil, contenu_pour_llm
from sawti.agent.safety import Alerte, ControleSecurite
from sawti.agent.schemas import ReponseAgent, Verdict
from sawti.agent.verifier import Verificateur

PROMPT_SYSTEME = Path(__file__).parent / "prompts" / "systeme.md"

SCHEMA_REPONSE: dict[str, Any] = {
    "type": "object",
    "properties": {
        "compris_fr": {"type": "string"},
        "reponse_fr": {"type": "string"},
        "reponse_darija": {"type": "string"},
        "type": {"type": "string", "enum": ["question", "confirmation", "information", "fin"]},
    },
    "required": ["compris_fr", "reponse_fr", "reponse_darija", "type"],
    "additionalProperties": False,
}

_JSON = re.compile(r"\{.*\}", re.DOTALL)


@dataclass
class EtatSession:
    session_id: str
    empreinte_urgence: str | None = None
    historique: list[Message] = field(default_factory=list)
    resultats_outils: list[Any] = field(default_factory=list)  # toute la session
    propos: list[str] = field(default_factory=list)  # ses messages, pour confirmer ses chiffres
    derniere_fiche: dict[str, Any] | None = None
    termine: bool = False


@dataclass
class ResultatTour:
    reponse: ReponseAgent
    alerte: Alerte = None
    outils: list[TraceOutil] = field(default_factory=list)
    verdicts: list[Verdict] = field(default_factory=list)
    repli: bool = False
    erreur: str | None = None
    appels_llm: int = 0
    latences_ms: dict[str, float] = field(default_factory=dict)


def lire_reponse(texte: str) -> ReponseAgent | None:
    """Extrait le JSON de la réponse (le modèle peut l'entourer de texte ou de ```json)."""
    m = _JSON.search(texte or "")
    if not m:
        return None
    try:
        return ReponseAgent.model_validate_json(m.group(0))
    except ValidationError:
        return None


# Noter ce qu'elle a confirmé ne compte pas dans max_outils (voir _agir) ; plafond à part.
OUTIL_NOTE = "enregistrer_situation"
NOTES_MAX_PAR_TOUR = 8


def construire_prompt(catalogue: Catalogue, max_outils: int) -> str:
    cles = "\n".join(
        f"- {nom} ({c.type}{' : ' + ', '.join(c.valeurs) if c.valeurs else ''}) : {c.description}"
        for nom, c in catalogue.cles.items()
    )
    glossaire = " ; ".join(f"{t.fr} = {t.darija}" for t in catalogue.glossaire.values())
    return PROMPT_SYSTEME.read_text(encoding="utf-8").format(
        cles=cles, glossaire=glossaire, max_outils=max_outils
    )


class _Chrono:
    def __init__(self) -> None:
        self.ms: dict[str, float] = {}
        self._debut = time.perf_counter()

    def ajouter(self, etape: str, debut: float) -> None:
        self.ms[etape] = self.ms.get(etape, 0.0) + (time.perf_counter() - debut) * 1000

    def total(self) -> dict[str, float]:
        self.ms["total"] = (time.perf_counter() - self._debut) * 1000
        return {k: round(v, 1) for k, v in self.ms.items()}


class Orchestrateur:
    def __init__(
        self,
        llm: LLM,
        catalogue: Catalogue,
        verificateur: Verificateur,
        controle: ControleSecurite,
        max_outils: int = 2,
        max_appels_llm: int = 4,
    ) -> None:
        self.llm = llm
        self.catalogue = catalogue
        self.verificateur = verificateur
        self.controle = controle
        self.max_outils = max_outils
        self.max_appels_llm = max_appels_llm
        self.systeme = construire_prompt(catalogue, max_outils)

    # ---------------------------------------------------------------------------- tour

    async def tour(self, etat: EtatSession, outils: BoiteOutils, texte: str) -> ResultatTour:
        chrono = _Chrono()

        # 1. Sécurité, avant tout LLM.
        t = time.perf_counter()
        alerte = self.controle.controler(texte, etat.empreinte_urgence)
        chrono.ajouter("securite", t)
        if alerte is not None:
            return await self._alerte(etat, outils, alerte, chrono)

        etat.propos.append(texte)
        messages = [*etat.historique, Message("user", texte)]
        res = ResultatTour(reponse=self._fixe("repli"))

        try:
            # 2. Agent + outils.
            texte_final = await self._agir(etat, outils, messages, res, chrono)

            # 3. Réponse finale structurée.
            reponse = lire_reponse(texte_final)
            if reponse is None:
                reponse = await self._formater(messages, texte_final, res, chrono)

            # 4. Vérificateur, une seconde chance, puis repli.
            if reponse is not None:
                reponse = await self._verifier(etat, messages, reponse, res, chrono)
        except LLMIndisponible as e:
            res.erreur = str(e)
            reponse = None

        if reponse is None:
            reponse = self._repli(etat)
            res.repli = True

        res.reponse = reponse
        etat.historique = [*messages, Message("assistant", reponse.model_dump_json())]
        if reponse.type == "fin":
            etat.termine = True
        res.latences_ms = chrono.total()
        return res

    # ---------------------------------------------------------------------------- étapes

    async def _agir(
        self,
        etat: EtatSession,
        outils: BoiteOutils,
        messages: list[Message],
        res: ResultatTour,
        chrono: _Chrono,
    ) -> str:
        # Deux budgets : les outils de recherche et d'action (max_outils, le droit passe par
        # eux) et la prise de notes de ce qu'elle vient de confirmer (enregistrer_situation),
        # qui n'apprend rien sur le droit. Sans ce second budget, après « oui » à trois faits,
        # deux seulement étaient notés et Dalila refaisait confirmer le reste, en boucle.
        nb_outils = nb_notes = 0
        for _ in range(self.max_appels_llm):
            disponibles = [
                s
                for s in outils.specs()
                if (
                    nb_notes < NOTES_MAX_PAR_TOUR
                    if s.nom == OUTIL_NOTE
                    else nb_outils < self.max_outils
                )
            ]
            t = time.perf_counter()
            r = await self.llm.chat(self.systeme, messages, disponibles)
            chrono.ajouter("llm", t)
            res.appels_llm += 1
            if not (r.appels and disponibles):
                return r.texte

            acceptes, refuses = [], []
            for appel in r.appels:
                if appel.nom == OUTIL_NOTE and nb_notes < NOTES_MAX_PAR_TOUR:
                    nb_notes += 1
                    acceptes.append(appel)
                elif appel.nom != OUTIL_NOTE and nb_outils < self.max_outils:
                    nb_outils += 1
                    acceptes.append(appel)
                else:
                    refuses.append(appel)
            messages.append(Message("assistant", r.texte, appels=r.appels))

            t = time.perf_counter()
            traces = await self._executer(outils, acceptes)
            chrono.ajouter("outils", t)

            for appel, trace in zip(acceptes, traces, strict=True):
                res.outils.append(trace)
                if trace.erreur is None:
                    etat.resultats_outils.append(trace.resultat)
                    if trace.nom == "lire_fiche":
                        etat.derniere_fiche = trace.resultat
                contenu = contenu_pour_llm(trace)
                messages.append(Message("tool", contenu, appel_id=appel.id, nom_outil=appel.nom))
            for appel in refuses:
                limite = json.dumps({"erreur": f"limite de {self.max_outils} outils par tour"})
                if appel.nom == OUTIL_NOTE:
                    limite = json.dumps(
                        {"erreur": f"limite de {NOTES_MAX_PAR_TOUR} notes par tour"}
                    )
                messages.append(Message("tool", limite, appel_id=appel.id, nom_outil=appel.nom))
        # Budget d'appels LLM épuisé : la réponse finale sera demandée au format imposé.
        return ""

    @staticmethod
    async def _executer(outils: BoiteOutils, appels: Sequence[AppelOutil]) -> list[TraceOutil]:
        """Écritures d'abord, lectures ensuite : un chercher_droits demandé en même temps
        qu'un enregistrer_situation doit voir la nouvelle information. Chaque groupe est
        exécuté en parallèle ; l'ordre des résultats suit l'ordre des appels."""
        ecritures = [a for a in appels if a.nom in OUTILS_ECRITURE]
        lectures = [a for a in appels if a.nom not in OUTILS_ECRITURE]
        par_id: dict[str, TraceOutil] = {}
        for groupe in (ecritures, lectures):
            traces = await asyncio.gather(*(outils.executer(a) for a in groupe))
            par_id.update({a.id: tr for a, tr in zip(groupe, traces, strict=True)})
        return [par_id[a.id] for a in appels]

    async def _formater(
        self, messages: list[Message], brouillon: str, res: ResultatTour, chrono: _Chrono
    ) -> ReponseAgent | None:
        consigne = "Donne maintenant ta réponse finale, au format JSON demandé."
        suite = [*messages]
        if brouillon:
            suite.append(Message("assistant", brouillon))
        suite.append(Message("user", consigne))
        t = time.perf_counter()
        r = await self.llm.chat(self.systeme, suite, schema_sortie=SCHEMA_REPONSE)
        chrono.ajouter("llm", t)
        res.appels_llm += 1
        return lire_reponse(r.texte)

    async def _verifier(
        self,
        etat: EtatSession,
        messages: list[Message],
        reponse: ReponseAgent,
        res: ResultatTour,
        chrono: _Chrono,
    ) -> ReponseAgent | None:
        for essai in range(2):
            t = time.perf_counter()
            du_tour = [o.resultat for o in res.outils if o.erreur is None]
            verdict = self.verificateur.verifier(
                reponse, etat.resultats_outils, etat.propos, resultats_du_tour=du_tour
            )
            chrono.ajouter("verificateur", t)
            res.verdicts.append(verdict)
            if verdict.accepte:
                return reponse
            if essai == 1:
                return None
            correction = (
                "[CONTRÔLE AUTOMATIQUE] Ta réponse est refusée : "
                + " ; ".join(verdict.motifs)
                + ". Réécris ta réponse finale en corrigeant ces points, au format JSON."
            )
            suite = [
                *messages,
                Message("assistant", reponse.model_dump_json()),
                Message("user", correction),
            ]
            t = time.perf_counter()
            r = await self.llm.chat(self.systeme, suite, schema_sortie=SCHEMA_REPONSE)
            chrono.ajouter("llm", t)
            res.appels_llm += 1
            nouvelle = lire_reponse(r.texte)
            if nouvelle is None:
                return None
            reponse = nouvelle
        return None

    # ---------------------------------------------------------------------------- cas fixes

    async def _alerte(
        self, etat: EtatSession, outils: BoiteOutils, alerte: Alerte, chrono: _Chrono
    ) -> ResultatTour:
        t = time.perf_counter()
        if alerte == "urgence":
            trace_nom, resultat = "urgence", await outils.urgence()
            reponse = self._fixe("urgence")
        else:
            trace_nom, resultat = "effacer_dossier", await outils.effacer()
            reponse = self._fixe("effacement")
            etat.historique.clear()
            etat.propos.clear()
            etat.resultats_outils.clear()
        chrono.ajouter("outils", t)
        etat.termine = True
        trace = TraceOutil(trace_nom, {}, resultat, None, chrono.ms["outils"])
        return ResultatTour(
            reponse=reponse, alerte=alerte, outils=[trace], latences_ms=chrono.total()
        )

    def _fixe(self, cle: str) -> ReponseAgent:
        texte = getattr(self.catalogue.securite.reponses, cle)
        return ReponseAgent(
            compris_fr="(réponse fixe)",
            reponse_fr=texte.fr,
            reponse_darija=texte.darija,
            type="fin" if cle in ("urgence", "effacement") else "question",
        )

    def _repli(self, etat: EtatSession) -> ReponseAgent:
        f = etat.derniere_fiche
        if f:
            return ReponseAgent(
                compris_fr="(lecture de la fiche validée)",
                reponse_fr=f["texte_fr"],
                reponse_darija=f["texte_darija"],
                type="information",
            )
        return self._fixe("repli")
