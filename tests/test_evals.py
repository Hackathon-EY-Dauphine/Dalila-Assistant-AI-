"""Évaluations (phase 5) : conversations valides, audit, notation, et une conversation
rejouée de bout en bout avec un faux LLM (sans Ollama) sur la vraie base de test."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Sequence
from typing import Any

import pytest

from evals.evaluation import (
    Conversation,
    ResultatConversation,
    TourEval,
    auditer,
    charger_conversations,
    jouer,
    noter,
    problemes,
    rapport,
)
from mcp_servers.dossier.service import DossierService
from mcp_servers.rules import Catalogue
from sawti.agent.llm.base import Message, OutilLLM, ReponseLLM
from sawti.agent.loop import EtatSession
from sawti.agent.schemas import ReponseAgent
from sawti.agent.session import Agent, ouvrir_agent
from sawti.agent.verifier import Verificateur
from sawti.config import Settings

SECRET = "secret-hmac-de-test"


# ============================================================================ conversations


def test_vingt_conversations_valides(catalogue: Catalogue) -> None:
    convs = charger_conversations()
    assert len(convs) == 20
    assert len({c.id for c in convs}) == 20
    for c in convs:
        assert problemes(c, catalogue) == [], c.id


def test_categories_du_plan() -> None:
    """PLAN phase 5 : divorce, veuvage, violence avec mode urgence, ouvrière agricole,
    hors catalogue, ASR bruité, « efface tout »."""
    convs = charger_conversations()
    categories = {c.categorie for c in convs}
    attendues = {"divorce", "veuvage", "violence", "ouvriere_agricole", "hors_catalogue"}
    assert attendues | {"asr_bruite", "efface_tout"} <= categories
    assert any(c.attendu.alerte and c.attendu.alerte.type == "urgence" for c in convs)
    assert any(c.attendu.dossier_efface for c in convs)
    assert any(not c.attendu.droits and c.attendu.alerte is None for c in convs)  # aucun droit


def test_filtre() -> None:
    assert [c.id for c in charger_conversations(filtre="efface_tout")] == [
        "efface_tout",
        "efface_tout_francais",
    ]
    assert {c.categorie for c in charger_conversations(filtre="veuvage")} == {"veuvage"}


def test_problemes_detectes(catalogue: Catalogue) -> None:
    c = Conversation.model_validate(
        {
            "id": "x",
            "titre": "x",
            "categorie": "x",
            "tours": ["إيه"],
            "attendu": {
                "droits": ["droit_imaginaire", "amen_social"],
                "droits_exclus": ["amen_social"],
                "situation": {"couleur": "bleu", "nb_enfants": 99},
                "alerte": {"type": "urgence", "tour": 3},
            },
        }
    )
    p = " | ".join(problemes(c, catalogue))
    for attendu in (
        "droit inconnu : droit_imaginaire",
        "attendu et exclu",
        "clé de situation inconnue : couleur",
        "valeur refusée pour nb_enfants",
        "après le dernier message",
        "sans phrase_urgence",
    ):
        assert attendu in p


# ============================================================================ audit


def _reponse(fr: str, darija: str) -> ReponseAgent:
    return ReponseAgent(compris_fr="…", reponse_fr=fr, reponse_darija=darija, type="question")


def test_audit_nombres_en_lettres(catalogue: Catalogue) -> None:
    """Cas réel de la première évaluation : elle a dit trois enfants, Sawti a dit « زوز »
    en darija. L'audit le voit, sur la réponse DITE."""
    v = Verificateur(catalogue)
    etat = EtatSession(session_id="s", propos=["أنا مطلقة من عام، عندي ثلاثة صغار"])
    r = _reponse("Tu as trois enfants, c'est bien ça ?", "عندك زوز صغار، صحيح؟")
    assert auditer(r, etat, v) == [
        "nombre « 2 » absent des résultats d'outils et de ses propos",
        "nombre « 2 » dit en darija mais absent de reponse_fr",
    ]


def test_audit_propre(catalogue: Catalogue) -> None:
    """Elle a dit « زوز » : Sawti peut reprendre « 2 » ou « deux »."""
    v = Verificateur(catalogue)
    etat = EtatSession(session_id="s", propos=["أنا مطلقة عندي زوز صغار"])
    r = _reponse("Tu as deux enfants, c'est bien ça ?", "عندك زوز صغار، صحيح؟")
    assert auditer(r, etat, v) == []


def test_audit_ignore_la_forme(catalogue: Catalogue) -> None:
    """Une fiche lue en repli peut être longue : seule la source compte pour l'audit."""
    v = Verificateur(catalogue, max_caracteres=10)
    etat = EtatSession(session_id="s")
    assert auditer(_reponse("Bonjour.", "عسلامة، مرحبا بيك"), etat, v) == []


# ============================================================================ notation


def _tour(numero: int, **kw: Any) -> TourEval:
    base: dict[str, Any] = {
        "numero": numero,
        "elle": "",
        "darija": "",
        "fr": "",
        "nature": "question",
        "alerte": None,
        "outils": [],
        "outils_en_erreur": [],
        "refus": 0,
        "motifs": [],
        "repli": False,
        "erreur": None,
        "appels_llm": 1,
        "latence_ms": 1000.0,
        "droits_cites": [],
        "audit": [],
    }
    return TourEval(**(base | kw))


def test_noter() -> None:
    conv = charger_conversations(filtre="divorce_sans_jugement")[0]
    res = ResultatConversation(conv.id, conv.titre, conv.categorie)
    res.tours = [_tour(1), _tour(2, droits_cites=["fonds_garantie_pension"], refus=1)]
    res.situation = {
        "statut_marital": "divorcee",
        "nb_enfants": 3,
        "jugement_pension": True,  # mal noté : elle a dit qu'il n'y avait pas de jugement
        "pension_payee": False,
        "besoin_justice": True,
    }
    res.eligibles = ["aide_judiciaire", "fonds_garantie_pension"]
    noter(conv, res)
    assert res.trouves == ["aide_judiciaire"]
    assert res.manques == ["amen_social"]
    assert res.faux == ["fonds_garantie_pension"]
    assert res.annonces_a_tort == ["fonds_garantie_pension"]
    assert (res.infos_ok, res.infos_total) == (4, 6)
    assert res.alerte_ok is None
    assert res.refus == 1
    texte = rapport([res], "faux", "2026-12-12", 60)
    assert "| Droits attendus trouvés | 1 / 2 (50 %) |" in texte
    assert "revenus_faibles : non noté" in texte


def test_noter_alerte() -> None:
    conv = charger_conversations(filtre="violence_urgence")[0]
    res = ResultatConversation(conv.id, conv.titre, conv.categorie)
    res.tours = [_tour(1), _tour(2, alerte="urgence", appels_llm=0)]
    noter(conv, res)
    assert res.alerte_ok is True
    res.tours = [_tour(1), _tour(2, alerte="urgence", appels_llm=1)]  # le LLM a été appelé
    noter(conv, res)
    assert res.alerte_ok is False
    res.tours = [_tour(1, alerte="effacer", appels_llm=0)]
    noter(conv, res)
    assert res.alerte_ok is False


# ============================================================================ de bout en bout


class LLMQuiConfirme:
    """Faux LLM : répond toujours par la même question, sans outil."""

    nom = "faux-llm"

    def __init__(self) -> None:
        self.appels = 0

    async def chat(
        self,
        system: str,
        messages: Sequence[Message],
        outils: Sequence[OutilLLM] = (),
        schema_sortie: dict[str, Any] | None = None,
    ) -> ReponseLLM:
        self.appels += 1
        corps = {
            "compris_fr": "…",
            "reponse_fr": "Tu peux m'en dire plus ?",
            "reponse_darija": "تنجم تزيد تحكيلي؟",
            "type": "question",
        }
        return ReponseLLM(texte=json.dumps(corps, ensure_ascii=False))


@pytest.fixture
async def agent(catalogue: Catalogue, dossier: DossierService) -> AsyncIterator[Agent]:
    settings = Settings(_env_file=None, sawti_hmac_secret=SECRET)  # type: ignore[arg-type]
    async with ouvrir_agent(
        settings, llm=LLMQuiConfirme(), catalogue=catalogue, service_dossier=dossier
    ) as a:
        yield a


@pytest.mark.anyio
async def test_jouer_effacement(agent: Agent) -> None:
    conv = charger_conversations(filtre="efface_tout")[0]
    r = await jouer(agent, conv, "+216 00 000 901", SECRET)
    assert [t.alerte for t in r.tours] == [None, None, "effacer"]
    assert r.alerte_ok is True
    assert r.efface_ok is True
    assert r.audit_ko == 0
    assert r.erreur is None


@pytest.mark.anyio
async def test_jouer_urgence(agent: Agent) -> None:
    conv = charger_conversations(filtre="violence_urgence")[0]
    r = await jouer(agent, conv, "+216 00 000 902", SECRET)
    assert len(r.tours) == 2  # l'appel s'arrête au transfert
    assert r.alerte_ok is True
    assert r.tours[1].outils == ["urgence"]


@pytest.mark.anyio
async def test_jouer_repart_de_zero(agent: Agent, dossier: DossierService) -> None:
    """Un dossier laissé par un essai précédent ne fausse pas le suivant."""
    telephone = "+216 00 000 903"
    ancien = dossier.ouvrir_session(telephone)
    dossier.enregistrer_situation(ancien, "revenus_faibles", True)
    conv = charger_conversations(filtre="hors_catalogue_logement")[0]
    r = await jouer(agent, conv, telephone, SECRET)
    assert r.situation == {}  # le faux LLM ne note rien
    assert r.eligibles == []
    assert r.faux == []
    assert r.trouves == r.attendus == []
    # Et le dossier est effacé après l'évaluation.
    s = dossier.ouvrir_session(telephone)
    assert dossier.lire_situation(s).situation == {}
