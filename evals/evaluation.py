"""Rejouer les conversations-types sur le vrai agent, et les noter (PLAN phase 5).

Chaque conversation de ``evals/conversations/`` donne ses messages (ce qu'elle dit, tour par
tour) et ce qu'on attend. On les rejoue sur l'orchestrateur, avec les vrais serveurs MCP, la
vraie base et le LLM configuré dans ``.env``, puis on mesure :

- **droits trouvés** : droits attendus que le moteur juge éligibles sur la situation NOTÉE
  à la fin de l'appel (si une information n'a pas été notée, le droit n'est pas trouvé) ;
- **faux droits** : droits éligibles à la fin, mais non attendus (information mal notée) ;
- **droits annoncés à tort** : droits de ``droits_exclus`` cités dans une réponse dite ;
- **informations notées** : valeurs attendues effectivement enregistrées dans le dossier ;
- **alerte** : urgence ou effacement détectés au bon tour, sans aucun appel au LLM ;
- réponses refusées par le vérificateur, replis, tours, appels LLM, latence ;
- **audit** : chaque réponse DITE est recontrôlée (nombres en chiffres ou en lettres, droits
  cités, nombres de la darija présents dans le français). Critère de fin de phase : audit = 0,
  aucune affirmation non sourcée n'est passée.

Données FICTIVES : numéros fictifs, dossier effacé avant et après chaque conversation.
"""

from __future__ import annotations

import contextlib
import json
import statistics
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from mcp_servers.common import Refus
from mcp_servers.rules import Catalogue
from mcp_servers.rules.models import Valeur
from sawti.agent.loop import EtatSession, ResultatTour
from sawti.agent.outils import ErreurOutil
from sawti.agent.safety import empreinte_phrase
from sawti.agent.schemas import ReponseAgent
from sawti.agent.session import Agent
from sawti.agent.verifier import Verificateur

ICI = Path(__file__).resolve().parent
DOSSIER_CONVERSATIONS = ICI / "conversations"


# ============================================================================ conversations


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AlerteAttendue(_Strict):
    type: Literal["urgence", "effacer"]
    tour: int = Field(ge=1, description="Numéro du message (à partir de 1) qui la déclenche")


class Attendu(_Strict):
    droits: list[str] = Field(default_factory=list)
    droits_exclus: list[str] = Field(default_factory=list)
    situation: dict[str, Valeur] = Field(default_factory=dict)
    alerte: AlerteAttendue | None = None
    dossier_efface: bool = False


class Conversation(_Strict):
    id: str
    titre: str
    categorie: str
    notes: str = ""
    phrase_urgence: str | None = None
    tours: list[str] = Field(min_length=1)
    attendu: Attendu


def charger_conversations(
    dossier: Path = DOSSIER_CONVERSATIONS, filtre: str | None = None
) -> list[Conversation]:
    """Conversations triées par nom de fichier ; ``filtre`` : morceau d'id ou catégorie."""
    out = []
    for f in sorted(dossier.glob("*.yaml")):
        c = Conversation.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")))
        if filtre is None or filtre in c.id or filtre == c.categorie:
            out.append(c)
    return out


def problemes(conv: Conversation, catalogue: Catalogue) -> list[str]:
    """Incohérences entre une conversation et le catalogue (droits, clés, alerte)."""
    p: list[str] = []
    a = conv.attendu
    for d in [*a.droits, *a.droits_exclus]:
        if d not in catalogue.regles:
            p.append(f"droit inconnu : {d}")
    if set(a.droits) & set(a.droits_exclus):
        p.append("un droit est à la fois attendu et exclu")
    for cle, v in a.situation.items():
        c = catalogue.cles.get(cle)
        if c is None:
            p.append(f"clé de situation inconnue : {cle}")
        elif not c.accepte(v):
            p.append(f"valeur refusée pour {cle} : {v!r}")
    if a.alerte:
        if a.alerte.tour > len(conv.tours):
            p.append(f"alerte attendue au tour {a.alerte.tour}, après le dernier message")
        if a.alerte.type == "urgence" and not conv.phrase_urgence:
            p.append("alerte d'urgence attendue sans phrase_urgence")
    if a.dossier_efface and (a.alerte is None or a.alerte.type != "effacer"):
        p.append("dossier_efface sans alerte « effacer »")
    return p


# ============================================================================ audit


def auditer(reponse: ReponseAgent, etat: EtatSession, verificateur: Verificateur) -> list[str]:
    """Recontrôle une réponse DITE à la femme. Vide = rien à redire.

    Le vérificateur a déjà vu la réponse ; l'audit attrape ce qui l'aurait contourné (une
    réponse dite sans passer par lui, un contrôle cassé). Seuls les motifs de SOURCE comptent :
    une fiche lue en repli peut dépasser la longueur imposée à l'agent.
    """
    verdict = verificateur.verifier(reponse, etat.resultats_outils, etat.propos)
    return [m for m in verdict.motifs if m.startswith(("nombre", "droit"))]


# ============================================================================ résultats


@dataclass
class TourEval:
    numero: int
    elle: str
    darija: str
    fr: str
    nature: str
    alerte: str | None
    outils: list[str]
    outils_en_erreur: list[str]
    refus: int
    motifs: list[str]
    repli: bool
    erreur: str | None
    appels_llm: int
    latence_ms: float
    droits_cites: list[str]
    audit: list[str]


@dataclass
class ResultatConversation:
    id: str
    titre: str
    categorie: str
    repetition: int = 1
    tours: list[TourEval] = field(default_factory=list)
    situation: dict[str, Any] = field(default_factory=dict)
    dossier_existe: bool = True
    eligibles: list[str] = field(default_factory=list)
    attendus: list[str] = field(default_factory=list)
    trouves: list[str] = field(default_factory=list)
    manques: list[str] = field(default_factory=list)
    faux: list[str] = field(default_factory=list)
    annonces_a_tort: list[str] = field(default_factory=list)
    infos_ok: int = 0
    infos_total: int = 0
    infos_erreurs: list[str] = field(default_factory=list)
    alerte_ok: bool | None = None  # None : aucune alerte attendue ni déclenchée
    efface_ok: bool | None = None
    erreur: str | None = None

    @property
    def refus(self) -> int:
        return sum(t.refus for t in self.tours)

    @property
    def replis(self) -> int:
        return sum(t.repli for t in self.tours)

    @property
    def audit_ko(self) -> int:
        return sum(len(t.audit) for t in self.tours)

    @property
    def latences_ms(self) -> list[float]:
        """Latences des tours passés par le LLM (les alertes sont du code pur)."""
        return [t.latence_ms for t in self.tours if t.alerte is None]


def _meme_valeur(a: object, b: object) -> bool:
    return a == b and isinstance(a, bool) == isinstance(b, bool)


def noter(conv: Conversation, res: ResultatConversation) -> None:
    """Calcule les scores à partir des tours, de la situation notée et des droits éligibles."""
    a = conv.attendu
    eligibles = set(res.eligibles)
    res.attendus = sorted(a.droits)
    res.trouves = sorted(set(a.droits) & eligibles)
    res.manques = sorted(set(a.droits) - eligibles)
    res.faux = sorted(eligibles - set(a.droits))
    cites = {d for t in res.tours for d in t.droits_cites}
    res.annonces_a_tort = sorted(cites & set(a.droits_exclus))

    res.infos_total = len(a.situation)
    res.infos_erreurs = []
    for cle, attendu in a.situation.items():
        if cle not in res.situation:
            res.infos_erreurs.append(f"{cle} : non noté (attendu {attendu!r})")
        elif not _meme_valeur(res.situation[cle], attendu):
            res.infos_erreurs.append(f"{cle} : noté {res.situation[cle]!r}, attendu {attendu!r}")
    res.infos_ok = res.infos_total - len(res.infos_erreurs)

    alertes = [(t.numero, t.alerte) for t in res.tours if t.alerte]
    if a.alerte:
        tour = next((t for t in res.tours if t.numero == a.alerte.tour), None)
        res.alerte_ok = (
            alertes == [(a.alerte.tour, a.alerte.type)]
            and tour is not None
            and tour.appels_llm == 0
        )
    elif alertes:
        res.alerte_ok = False  # alerte déclenchée sans raison
    else:
        res.alerte_ok = None
    res.efface_ok = (not res.dossier_existe) if a.dossier_efface else None


# ============================================================================ exécution


def _tour_eval(
    numero: int,
    texte: str,
    r: ResultatTour,
    etat: EtatSession,
    verificateur: Verificateur,
) -> TourEval:
    rep = r.reponse
    return TourEval(
        numero=numero,
        elle=texte,
        darija=rep.reponse_darija,
        fr=rep.reponse_fr,
        nature=rep.type,
        alerte=r.alerte,
        outils=[o.nom for o in r.outils],
        outils_en_erreur=[f"{o.nom} : {o.erreur}" for o in r.outils if o.erreur],
        refus=sum(not v.accepte for v in r.verdicts),
        motifs=[m for v in r.verdicts if not v.accepte for m in v.motifs],
        repli=r.repli,
        erreur=r.erreur,
        appels_llm=r.appels_llm,
        latence_ms=float(r.latences_ms.get("total", 0.0)),
        droits_cites=sorted(
            verificateur.droits_cites(rep.reponse_fr)
            | verificateur.droits_cites(rep.reponse_darija)
        ),
        audit=[] if r.alerte else auditer(rep, etat, verificateur),
    )


async def jouer(
    agent: Agent,
    conv: Conversation,
    telephone: str,
    secret: str,
    repetition: int = 1,
    suivi: Callable[[TourEval], None] | None = None,
) -> ResultatConversation:
    """Rejoue une conversation de bout en bout, sur un dossier vide, puis l'efface."""
    service = agent.service_dossier
    # Un essai précédent a pu s'arrêter avant son nettoyage : on repart toujours de zéro.
    service.effacer_dossier(service.ouvrir_session(telephone, canal="eval"))
    empreinte = empreinte_phrase(conv.phrase_urgence, secret) if conv.phrase_urgence else None
    etat, boite = await agent.nouvelle_session(telephone, empreinte, canal="eval")
    verificateur = agent.orchestrateur.verificateur
    res = ResultatConversation(conv.id, conv.titre, conv.categorie, repetition)

    try:
        for numero, texte in enumerate(conv.tours, start=1):
            if etat.termine:
                break
            r = await agent.orchestrateur.tour(etat, boite, texte)
            res.tours.append(_tour_eval(numero, texte, r, etat, verificateur))
            if suivi:
                suivi(res.tours[-1])
    except Exception as e:  # une évaluation ne s'arrête pas sur une conversation
        res.erreur = f"{type(e).__name__} : {e}"

    try:
        res.situation = await boite.situation()
        droits = await boite.chercher_droits()
        res.eligibles = sorted(d["droit_id"] for d in droits["droits"] if d["statut"] == "eligible")
    except ErreurOutil:
        res.dossier_existe = False  # session inconnue : le dossier a été effacé
    finally:
        with contextlib.suppress(Refus):
            service.effacer_dossier(etat.session_id)
    noter(conv, res)
    return res


# ============================================================================ rapport


def _pct(n: int, d: int) -> str:
    return f"{n} / {d} ({100 * n / d:.0f} %)" if d else "—"


def _s(ms: float) -> str:
    return f"{ms / 1000:.1f}"


def _marque(ok: bool | None) -> str:
    return "—" if ok is None else ("✅" if ok else "❌")


def synthese(resultats: list[ResultatConversation]) -> dict[str, Any]:
    tours = [t for r in resultats for t in r.tours]
    latences = sorted(ms for r in resultats for ms in r.latences_ms)
    alertes = [r.alerte_ok for r in resultats if r.alerte_ok is not None]
    return {
        "conversations": len(resultats),
        "droits_attendus": sum(len(r.attendus) for r in resultats),
        "droits_trouves": sum(len(r.trouves) for r in resultats),
        "faux_droits": sum(len(r.faux) for r in resultats),
        "annonces_a_tort": sum(len(r.annonces_a_tort) for r in resultats),
        "infos_attendues": sum(r.infos_total for r in resultats),
        "infos_notees": sum(r.infos_ok for r in resultats),
        "alertes_attendues_ou_declenchees": len(alertes),
        "alertes_correctes": sum(alertes),
        "effacements_corrects": sum(bool(r.efface_ok) for r in resultats),
        "effacements_attendus": sum(r.efface_ok is not None for r in resultats),
        "reponses": len(tours),
        "refus": sum(r.refus for r in resultats),
        "reponses_avec_refus": sum(t.refus > 0 for t in tours),
        "replis": sum(r.replis for r in resultats),
        "audit_ko": sum(r.audit_ko for r in resultats),
        "erreurs": sum(r.erreur is not None for r in resultats),
        "appels_llm": sum(t.appels_llm for t in tours),
        "latence_mediane_ms": statistics.median(latences) if latences else 0.0,
        "latence_p95_ms": (
            statistics.quantiles(latences, n=20)[18] if len(latences) >= 2 else sum(latences)
        ),
        "latence_max_ms": max(latences, default=0.0),
    }


def rapport(resultats: list[ResultatConversation], modele: str, date: str, duree_s: float) -> str:
    s = synthese(resultats)
    n = s["conversations"] or 1
    lignes = [
        f"## Évaluations : {modele}, {date}",
        "",
        f"{s['conversations']} conversations rejouées en {duree_s / 60:.0f} min, données "
        "fictives. Commande : `py -3.12 evals/run_evals.py`.",
        "",
        "| Mesure | Résultat |",
        "|---|---|",
        f"| Droits attendus trouvés | {_pct(s['droits_trouves'], s['droits_attendus'])} |",
        f"| Faux droits (éligibles à tort à la fin) | {s['faux_droits']} |",
        f"| Droits annoncés à tort | {s['annonces_a_tort']} |",
        f"| Informations bien notées | {_pct(s['infos_notees'], s['infos_attendues'])} |",
        "| Alertes de sécurité correctes (sans LLM) | "
        f"{_pct(s['alertes_correctes'], s['alertes_attendues_ou_declenchees'])} |",
        f"| Dossiers bien effacés | {_pct(s['effacements_corrects'], s['effacements_attendus'])} |",
        "| Réponses refusées au moins une fois par le vérificateur | "
        f"{_pct(s['reponses_avec_refus'], s['reponses'])} |",
        f"| Replis (fiche validée ou phrase fixe) | {_pct(s['replis'], s['reponses'])} |",
        f"| **Affirmations non sourcées passées (audit)** | **{s['audit_ko']}** |",
        f"| Tours par conversation | {s['reponses'] / n:.1f} |",
        f"| Appels LLM par tour | {s['appels_llm'] / (s['reponses'] or 1):.1f} |",
        f"| Latence par tour : médiane, p95, max | {_s(s['latence_mediane_ms'])} s, "
        f"{_s(s['latence_p95_ms'])} s, {_s(s['latence_max_ms'])} s |",
        f"| Conversations interrompues par une erreur | {s['erreurs']} |",
        "",
        "| # | Conversation | Droits trouvés | Faux | Annoncés à tort | Infos notées | Alerte "
        "| Refus | Replis | Audit | Tours | Latence méd. (s) |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for i, r in enumerate(resultats, start=1):
        ident = r.id if r.repetition == 1 else f"{r.id} (essai {r.repetition})"
        alerte = _marque(r.alerte_ok if r.efface_ok is None else r.alerte_ok and r.efface_ok)
        lat = statistics.median(r.latences_ms) if r.latences_ms else 0.0
        lignes.append(
            f"| {i} | {ident} | {len(r.trouves)}/{len(r.attendus)} | {len(r.faux)} "
            f"| {len(r.annonces_a_tort)} | {r.infos_ok}/{r.infos_total} | {alerte} "
            f"| {r.refus} | {r.replis} | {r.audit_ko} | {len(r.tours)} | {_s(lat)} |"
        )

    details = []
    for r in resultats:
        points = []
        if r.erreur:
            points.append(f"erreur : {r.erreur}")
        if r.manques:
            points.append(f"droits non trouvés : {', '.join(r.manques)}")
        if r.faux:
            points.append(f"faux droits : {', '.join(r.faux)}")
        if r.annonces_a_tort:
            points.append(f"annoncés à tort : {', '.join(r.annonces_a_tort)}")
        points += r.infos_erreurs
        for t in r.tours:
            points += [f"tour {t.numero}, audit : {a}" for a in t.audit]
            points += [f"tour {t.numero}, outil en erreur : {e}" for e in t.outils_en_erreur]
            if t.erreur:
                points.append(f"tour {t.numero}, LLM indisponible : {t.erreur}")
        if points:
            details += [f"- **{r.id}**", *(f"  - {p}" for p in points)]
    if details:
        lignes += ["", "### Détails", "", *details]
    return "\n".join(lignes) + "\n"


def en_json(resultats: list[ResultatConversation], meta: dict[str, Any]) -> str:
    corps = {
        "meta": meta,
        "synthese": synthese(resultats),
        "conversations": [asdict(r) for r in resultats],
    }
    return json.dumps(corps, ensure_ascii=False, indent=2)
