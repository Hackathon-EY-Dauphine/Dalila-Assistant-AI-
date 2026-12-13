"""Boucle d'agent, testée avec un FAUX LLM scripté (sans Ollama), sur les vrais serveurs MCP
et la vraie base de test."""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import AsyncIterator, Callable, Sequence
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from mcp_servers.documents.images import DepotDocuments
from mcp_servers.documents.service import DocumentsService
from mcp_servers.dossier.service import DossierService
from mcp_servers.recherche.index import Index, Passage
from mcp_servers.recherche.service import RechercheService
from mcp_servers.rules import Catalogue
from mcp_servers.rules.models import TypeDocument
from sawti.agent.llm.base import AppelOutil, LLMIndisponible, Message, OutilLLM, ReponseLLM
from sawti.agent.loop import EtatSession
from sawti.agent.outils import BoiteOutils
from sawti.agent.safety import empreinte_phrase
from sawti.agent.session import Agent, ouvrir_agent
from sawti.config import Settings
from sawti.dossier.models import Situation, Transfert, Utilisatrice
from tests.conftest import AUJOURD_HUI

pytestmark = pytest.mark.anyio

SECRET = "secret-hmac-de-test"
Script = ReponseLLM | Callable[[str, Sequence[Message], Sequence[OutilLLM], Any], ReponseLLM]


class FauxLLM:
    """Rejoue des réponses écrites à l'avance et note chaque appel."""

    nom = "faux-llm"

    def __init__(self) -> None:
        self.script: list[Script] = []
        self.appels: list[dict[str, Any]] = []

    async def chat(
        self,
        system: str,
        messages: Sequence[Message],
        outils: Sequence[OutilLLM] = (),
        schema_sortie: dict[str, Any] | None = None,
    ) -> ReponseLLM:
        self.appels.append(
            {
                "system": system,
                "messages": list(messages),
                "outils": list(outils),
                "schema": schema_sortie,
            }
        )
        if not self.script:
            raise AssertionError("appel LLM non prévu")
        suivant = self.script.pop(0)
        return suivant(system, messages, outils, schema_sortie) if callable(suivant) else suivant


def final(fr: str, darija: str, type: str = "question") -> ReponseLLM:
    corps = {"compris_fr": "…", "reponse_fr": fr, "reponse_darija": darija, "type": type}
    return ReponseLLM(texte=json.dumps(corps, ensure_ascii=False))


def outils(*appels: tuple[str, dict[str, Any]]) -> ReponseLLM:
    return ReponseLLM(
        texte="",
        appels=tuple(AppelOutil(id=f"a{i}", nom=n, arguments=a) for i, (n, a) in enumerate(appels)),
    )


@pytest.fixture
def faux() -> FauxLLM:
    return FauxLLM()


class FauxLecteur:
    """Ce que le modèle de vision « lirait » sur la convocation fictive."""

    async def lire(self, image: bytes, mime: str, types: Sequence[TypeDocument]) -> dict[str, Any]:
        return {
            "lisible": True,
            "type_document": "convocation_audience",
            "dates": [{"date": "2026-12-22", "role": "date_audience"}],
        }


@pytest.fixture
def depot(tmp_path: Path) -> DepotDocuments:
    return DepotDocuments(tmp_path / "documents")


@pytest.fixture
async def agent(
    faux: FauxLLM,
    catalogue: Catalogue,
    dossier: DossierService,
    depot: DepotDocuments,
    tmp_path: Path,
) -> AsyncIterator[Agent]:
    settings = Settings(_env_file=None, sawti_hmac_secret=SECRET)  # type: ignore[arg-type]
    index = Index(
        cree_le=dt.datetime(2026, 12, 12, tzinfo=dt.UTC),
        passages=[
            Passage(
                url="https://www.social.gov.tn/logement",
                domaine="social.gov.tn",
                nom_site="Ministère des Affaires sociales",
                titre="Logement social",
                texte="Le logement social est attribué aux familles par les services régionaux.",
            )
        ],
    )
    chemin = tmp_path / "index.json"
    chemin.write_text(index.model_dump_json(), encoding="utf-8")
    async with ouvrir_agent(
        settings,
        llm=faux,
        catalogue=catalogue,
        service_dossier=dossier,
        service_recherche=RechercheService(catalogue, chemin),
        service_documents=DocumentsService(
            catalogue, depot, FauxLecteur(), aujourd_hui=lambda: AUJOURD_HUI
        ),
    ) as a:
        yield a


@pytest.fixture
async def session(agent: Agent) -> tuple[EtatSession, BoiteOutils]:
    return await agent.nouvelle_session(
        "+216 20 111 222", empreinte_urgence=empreinte_phrase("الياسمين فاح", SECRET)
    )


# ============================================================================ scénario de référence


async def test_scenario_reference(
    agent: Agent,
    faux: FauxLLM,
    session: tuple[EtatSession, BoiteOutils],
    sessions: sessionmaker[Session],
) -> None:
    """Divorcée, 2 enfants, pension impayée depuis 8 mois -> fonds de garantie, puis revenus."""
    etat, boite = session
    o = agent.orchestrateur

    # Tour 1 : elle raconte ; Sawti fait confirmer en reprenant SES chiffres (8 mois).
    faux.script = [
        final(
            "Tu es divorcée, tu as 2 enfants et il ne paie plus depuis 8 mois. C'est bien ça ?",
            "انتي مطلقة، عندك 2 صغار، وما عادش يخلّص من 8 شهور. صحيح؟",
            "confirmation",
        )
    ]
    r1 = await o.tour(etat, boite, "أنا مطلقة عندي 2 صغار وبوهم ما خلصش النفقة من 8 شهور")
    assert r1.verdicts[-1].accepte, r1.verdicts

    # Tour 2 : elle confirme ; les deux faits sont notés en parallèle.
    faux.script = [
        outils(
            ("enregistrer_situation", {"cle": "statut_marital", "valeur": "divorcee"}),
            ("enregistrer_situation", {"cle": "nb_enfants", "valeur": 2}),
        ),
        final("Et la pension, elle n'est pas payée, c'est ça ?", "والنفقة ما تتخلّصش، صحيح؟"),
    ]
    r2 = await o.tour(etat, boite, "إيه صحيح")
    assert [t.nom for t in r2.outils] == ["enregistrer_situation"] * 2
    # Noter ne consomme pas le budget de recherche : chercher_droits reste proposé.
    assert "chercher_droits" in [o.nom for o in faux.appels[-1]["outils"]]

    # Tour 3 : pension impayée notée, puis chercher_droits ; Sawti cite le fonds de garantie.
    faux.script = [
        outils(("enregistrer_situation", {"cle": "pension_payee", "valeur": False})),
        outils(("chercher_droits", {})),
        final(
            "Il existe un fonds de garantie de la pension alimentaire. Un juge a-t-il fixé "
            "la pension dans un jugement ?",
            "فما صندوق ضمان النفقة وجراية الطلاق. القاضي عمل حكم فيه النفقة؟",
        ),
    ]
    r3 = await o.tour(etat, boite, "إيه ما يخلصش")
    assert r3.verdicts[-1].accepte, r3.verdicts
    droits = {d["droit_id"]: d for d in r3.outils[1].resultat["droits"]}
    assert droits["fonds_garantie_pension"]["manque"] == ["jugement_pension"]

    # Tour 4 : jugement + besoin de justice -> fonds éligible ; Sawti demande les revenus.
    faux.script = [
        outils(
            ("enregistrer_situation", {"cle": "jugement_pension", "valeur": True}),
            ("enregistrer_situation", {"cle": "besoin_justice", "valeur": True}),
        ),
        outils(("chercher_droits", {})),  # accepté : noter ne consomme pas le budget
        final(
            "Le fonds de garantie de la pension alimentaire et l'aide judiciaire sont possibles. "
            "Est-ce que ta famille a des revenus faibles ?",
            "صندوق ضمان النفقة وجراية الطلاق والإعانة العدلية ممكنين. العايلة عندها دخل ضعيف؟",
        ),
    ]
    r4 = await o.tour(etat, boite, "إيه عندي حكم ونحب نمشي للمحكمة")
    assert [t.nom for t in r4.outils] == ["enregistrer_situation"] * 2 + ["chercher_droits"]
    # Accepté : les deux droits cités ont été renvoyés par chercher_droits (tour 3).
    assert r4.verdicts[-1].accepte, r4.verdicts

    # Tour 5 : revenus faibles -> le moteur rend les 3 droits éligibles.
    faux.script = [
        outils(
            ("enregistrer_situation", {"cle": "revenus_faibles", "valeur": True}),
            ("chercher_droits", {}),
        ),
        final(
            "Amen social est aussi possible. Tu veux savoir où aller ?",
            "الأمان الاجتماعي زادة ممكن. تحب تعرف وين تمشي؟",
        ),
    ]
    r5 = await o.tour(etat, boite, "إيه ما عندناش دخل")
    assert r5.verdicts[-1].accepte, r5.verdicts
    statuts = {d["droit_id"]: d["statut"] for d in r5.outils[1].resultat["droits"]}
    assert statuts == {
        "fonds_garantie_pension": "eligible",
        "aide_judiciaire": "eligible",
        "amen_social": "eligible",
    }

    with sessions() as db:
        cles = set(db.scalars(select(Situation.cle)))
    assert cles == {
        "statut_marital",
        "nb_enfants",
        "pension_payee",
        "jugement_pension",
        "besoin_justice",
        "revenus_faibles",
    }


# ============================================================================ sécurité avant le LLM


async def test_urgence_sans_llm(
    agent: Agent,
    faux: FauxLLM,
    session: tuple[EtatSession, BoiteOutils],
    sessions: sessionmaker[Session],
) -> None:
    etat, boite = session
    r = await agent.orchestrateur.tour(etat, boite, "والله الياسمين فاح اليوم")
    assert r.alerte == "urgence"
    assert faux.appels == []  # le LLM n'a jamais été appelé
    assert r.reponse.reponse_darija == "باهي، لحظة برك."
    assert etat.termine
    with sessions() as db:
        assert db.scalars(select(Transfert.type)).all() == ["urgence"]


async def test_efface_tout_sans_llm(
    agent: Agent,
    faux: FauxLLM,
    session: tuple[EtatSession, BoiteOutils],
    sessions: sessionmaker[Session],
) -> None:
    etat, boite = session
    agent.service_dossier.enregistrer_situation(etat.session_id, "statut_marital", "veuve")
    r = await agent.orchestrateur.tour(etat, boite, "امسح كل شي")
    assert r.alerte == "effacer"
    assert faux.appels == []
    with sessions() as db:
        assert db.scalars(select(Utilisatrice)).all() == []


# ============================================================================ outils


async def test_le_llm_ne_voit_ni_session_ni_situation(
    agent: Agent, faux: FauxLLM, session: tuple[EtatSession, BoiteOutils]
) -> None:
    etat, boite = session
    faux.script = [final("D'accord.", "باهي.", "information")]
    await agent.orchestrateur.tour(etat, boite, "أهلا")
    specs = {o.nom: o for o in faux.appels[0]["outils"]}
    assert "lire_situation" not in specs
    assert "effacer_dossier" not in specs
    assert "deleguer_juridique" in specs
    for o in specs.values():
        assert "session_id" not in o.parametres.get("properties", {})
        assert "situation" not in o.parametres.get("properties", {})


async def test_noter_tout_ce_quelle_a_confirme(
    agent: Agent, faux: FauxLLM, session: tuple[EtatSession, BoiteOutils]
) -> None:
    """Après « oui » à trois faits, les trois sont notés dans le même tour (plus de boucle de
    confirmation), et il reste les deux outils de recherche pour chercher_droits."""
    etat, boite = session
    faux.script = [
        outils(
            ("enregistrer_situation", {"cle": "statut_marital", "valeur": "divorcee"}),
            ("enregistrer_situation", {"cle": "nb_enfants", "valeur": 1}),
            ("enregistrer_situation", {"cle": "pension_payee", "valeur": False}),
            ("chercher_droits", {}),
        ),
        final("D'accord.", "باهي.", "information"),
    ]
    r = await agent.orchestrateur.tour(etat, boite, "إيه")
    assert [o.nom for o in r.outils].count("enregistrer_situation") == 3
    assert "chercher_droits" in [o.nom for o in r.outils]
    assert (await boite.situation()) == {
        "statut_marital": "divorcee",
        "nb_enfants": 1,
        "pension_payee": False,
    }


async def test_limite_de_deux_outils(
    agent: Agent, faux: FauxLLM, session: tuple[EtatSession, BoiteOutils]
) -> None:
    """La limite tient pour les outils de recherche (ceux qui touchent au droit)."""
    etat, boite = session
    faux.script = [
        outils(
            ("chercher_article", {"question": "garde enfant"}),
            ("chercher_article", {"question": "pension alimentaire"}),
            ("chercher_article", {"question": "logement"}),
        ),
        final("D'accord.", "باهي.", "information"),
    ]
    r = await agent.orchestrateur.tour(etat, boite, "شكون ياخذ الصغار؟")
    assert len(r.outils) == 2
    messages_outils = [m for m in faux.appels[1]["messages"] if m.role == "tool"]
    assert len(messages_outils) == 3  # chaque appel reçoit une réponse…
    assert "limite" in messages_outils[2].contenu  # …le 3e : refusé


async def test_erreur_d_outil_renvoyee_au_modele(
    agent: Agent, faux: FauxLLM, session: tuple[EtatSession, BoiteOutils]
) -> None:
    etat, boite = session
    faux.script = [
        outils(("enregistrer_situation", {"cle": "salaire", "valeur": 300})),
        final("Combien d'enfants as-tu ?", "قدّاش عندك من صغار؟"),
    ]
    r = await agent.orchestrateur.tour(etat, boite, "نخلص 300 دينار")
    assert r.outils[0].erreur and "clé inconnue" in r.outils[0].erreur
    assert "clé inconnue" in faux.appels[1]["messages"][-1].contenu


# ============================================================================ vérificateur


async def test_refus_puis_correction(
    agent: Agent, faux: FauxLLM, session: tuple[EtatSession, BoiteOutils]
) -> None:
    etat, boite = session
    faux.script = [
        final("Tu recevras 300 dinars, c'est sûr.", "مضمون، باش تاخذ 300 دينار.", "information"),
        final(
            "Je ne connais pas de montant. Tu veux parler à une personne ?",
            "ما نعرفش المبلغ. تحب تحكي مع إنسان؟",
        ),
    ]
    r = await agent.orchestrateur.tour(etat, boite, "قداش باش ناخذ؟")
    assert [v.accepte for v in r.verdicts] == [False, True]
    assert faux.appels[1]["schema"] is not None  # la correction est demandée au format imposé
    assert "refusée" in faux.appels[1]["messages"][-1].contenu
    assert not r.repli


async def test_double_refus_lit_la_fiche(
    agent: Agent, faux: FauxLLM, session: tuple[EtatSession, BoiteOutils]
) -> None:
    etat, boite = session
    mauvais = final("Tu auras 300 dinars.", "باش تاخذ 300 دينار.", "information")
    faux.script = [
        outils(("lire_fiche", {"droit_id": "aide_judiciaire", "partie": "c_est_quoi"})),
        mauvais,
        mauvais,
    ]
    r = await agent.orchestrateur.tour(etat, boite, "شنية الإعانة العدلية؟")
    assert r.repli
    assert [v.accepte for v in r.verdicts] == [False, False]
    fiche = agent.orchestrateur.catalogue.fiches["aide_judiciaire"].parties["c_est_quoi"]
    assert r.reponse.reponse_darija == fiche.darija


async def test_json_invalide_puis_format_impose(
    agent: Agent, faux: FauxLLM, session: tuple[EtatSession, BoiteOutils]
) -> None:
    etat, boite = session
    faux.script = [
        ReponseLLM(texte="أهلا بيك، كيفاش نعاونك؟"),  # pas de JSON
        final("Comment puis-je t'aider ?", "كيفاش نعاونك؟"),
    ]
    r = await agent.orchestrateur.tour(etat, boite, "أهلا")
    assert r.reponse.reponse_darija == "كيفاش نعاونك؟"
    assert faux.appels[1]["schema"] is not None
    assert faux.appels[1]["outils"] == []


async def test_llm_indisponible(
    agent: Agent, faux: FauxLLM, session: tuple[EtatSession, BoiteOutils]
) -> None:
    etat, boite = session

    def panne(*_: Any) -> ReponseLLM:
        raise LLMIndisponible("Ollama arrêté")

    faux.script = [panne]
    r = await agent.orchestrateur.tour(etat, boite, "أهلا")
    assert r.repli
    assert r.erreur and "Ollama" in r.erreur
    assert r.reponse.reponse_darija == agent.orchestrateur.catalogue.securite.reponses.repli.darija


# ============================================================================ sous-agent juridique


async def test_sous_agent_juridique_borne_au_moteur(
    agent: Agent, faux: FauxLLM, session: tuple[EtatSession, BoiteOutils]
) -> None:
    etat, boite = session
    agent.service_dossier.enregistrer_situation(etat.session_id, "revenus_faibles", True)

    def sous_agent(system: str, *_: Any) -> ReponseLLM:
        assert system.startswith("Tu es le sous-agent juridique")
        # Il invente un montant : son explication doit être écartée.
        return ReponseLLM(texte=json.dumps({"explication_fr": "Amen social donne 180 dinars."}))

    faux.script = [
        outils(("deleguer_juridique", {})),
        sous_agent,
        final("D'accord.", "باهي.", "information"),
    ]
    r = await agent.orchestrateur.tour(etat, boite, "إيه")
    bilan = r.outils[0].resultat
    statuts = {d["droit_id"]: d["statut"] for d in bilan["droits"]}
    assert statuts["amen_social"] == "eligible"
    assert "explication_fr" not in bilan  # écartée : « 180 » ne vient pas du moteur


# ============================================================================ phase 7

PNG = Path(__file__).resolve().parents[1] / "content/documents/exemples/convocation_fictif.png"


async def test_photo_analysee_avec_identifiant_injecte(
    agent: Agent, faux: FauxLLM, session: tuple[EtatSession, BoiteOutils], depot: DepotDocuments
) -> None:
    etat, boite = session
    faux.script = [final("Bonjour.", "عسلامة.", "information")]
    await agent.orchestrateur.tour(etat, boite, "أهلا")
    assert "analyser_document" not in {o.nom for o in faux.appels[0]["outils"]}

    image_id = depot.deposer(PNG.read_bytes())
    boite.joindre_document(image_id)
    faux.script = [
        outils(("analyser_document", {"image_id": "../../.env"})),  # ignoré : injecté par le code
        final(
            "C'est une convocation. Le tribunal te demande de venir le jour de l'audience. "
            "Elle est dans 10 jours.",
            "هذا استدعاء. المحكمة تطلب منك تحضر نهار الجلسة. باقي 10 أيام.",
            "information",
        ),
    ]
    r = await agent.orchestrateur.tour(
        etat, boite, "[Elle vient d'envoyer la photo d'un courrier.]"
    )
    specs = {o.nom: o for o in faux.appels[1]["outils"]}
    assert "image_id" not in specs["analyser_document"].parametres.get("properties", {})
    assert r.outils[0].erreur is None
    assert r.outils[0].resultat["urgent"] is True
    assert r.verdicts[-1].accepte  # « 10 » vient de l'outil (jours_restants)


async def test_question_hors_catalogue_reponse_prudente(
    agent: Agent, faux: FauxLLM, session: tuple[EtatSession, BoiteOutils]
) -> None:
    etat, boite = session
    faux.script = [
        outils(("chercher_sources_officielles", {"question": "logement social familles"})),
        final("Le logement social est pour toi.", "السكن الاجتماعي ليك.", "information"),
        final(
            "D'après social.gov.tn, le logement social est attribué par les services régionaux, "
            "mais ce n'est pas encore vérifié. L'aide judiciaire peut t'aider.",
            "لقيت في موقع رسمي معلومة على السكن الاجتماعي، أما مازالت ما تثبتتش. "
            "الإعانة العدلية تنجم تعاونك.",
            "information",
        ),
    ]
    r = await agent.orchestrateur.tour(etat, boite, "نحب نعرف على السكن الاجتماعي")
    assert r.outils[0].resultat["statut"] == "trouve"
    assert [v.accepte for v in r.verdicts] == [False, True]
    assert any("pas vérifié" in m for m in r.verdicts[0].motifs)


def test_prompt_annonce_le_vrai_budget_doutils(catalogue: Catalogue) -> None:
    """Le prompt ne demande jamais plus d'appels que la boucle n'en permet."""
    from sawti.agent.loop import construire_prompt

    for n in (1, 2, 3):
        prompt = construire_prompt(catalogue, n)
        assert f"au plus {n} appels d'outils dans ce tour" in prompt
        assert "{max_outils}" not in prompt


@pytest.mark.xfail(
    strict=True,
    reason="FAILLE CONNUE (docs/SECURITE.md §2) : ses propos partent tels quels au LLM (Groq)",
)
async def test_donnees_personnelles_dites_ne_partent_pas_au_llm(
    agent: Agent, faux: FauxLLM, session: tuple[EtatSession, BoiteOutils]
) -> None:
    """Propriété voulue à terme : un numéro qu'elle dicte n'est pas envoyé au fournisseur."""
    etat, boite = session
    faux.script = [final("D'accord.", "باهي.", "information")]
    await agent.orchestrateur.tour(etat, boite, "نومرو متاعي 98765432")
    envoye = " ".join(m.contenu for a in faux.appels for m in a["messages"])
    assert "98765432" not in envoye
