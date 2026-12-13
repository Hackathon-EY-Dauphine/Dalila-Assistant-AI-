"""Sécurité et conformité (phase 8).

- Contrôle de sécurité : détecté par le code, avant tout LLM (et avant le consentement).
- Consentement oral : demandé avant que l'agent n'entende quoi que ce soit, horodaté.
- « Efface tout » en cascade : toutes les tables du dossier, et les photos de l'appel.
- Rôles : aucun dossier lisible par le personnel, ministère cantonné au schéma ``stats``.
- Code à 4 chiffres : lecture journalisée, blocage après N essais faux.
- Purge des textes ASR à 24 h.
"""

from __future__ import annotations

import datetime as dt
import time
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session, sessionmaker

from mcp_servers.documents.images import DepotDocuments
from mcp_servers.dossier.service import CodeBloque, CodeRefuse, DossierService
from mcp_servers.rules import Catalogue
from mcp_servers.rules.texte import contient_latin, trouver_expressions
from sawti.agent.safety import ControleSecurite, empreinte_phrase
from sawti.agent.session import Agent
from sawti.config import Settings
from sawti.consentement import ConfigConsentement, charger_consentement
from sawti.dossier.models import (
    Consentement,
    DroitTrouve,
    JournalAudit,
    Rappel,
    SessionAppel,
    Situation,
    Tour,
    Transfert,
    Utilisatrice,
)
from sawti.dossier.purge import purger_textes_asr
from sawti.dossier.routes import service_dossier
from sawti.main import app
from sawti.voice.services import RepondeurAgent, StatsAppel, _ConversationAgent, charger_textes
from tests.conftest import AUJOURD_HUI, entete
from tests.test_agent_loop import FauxLLM, agent, depot, faux  # noqa: F401  (fixtures)
from tests.test_documents import PNG_MINI

SECRET = "secret-de-test"
SECRET_AGENT = "secret-hmac-de-test"  # celui de l'agent de test (test_agent_loop)
TEL = "+216 20 111 222"


@pytest.fixture
def controle(catalogue: Catalogue) -> ControleSecurite:
    return ControleSecurite(catalogue.securite, SECRET)


@pytest.fixture(scope="module")
def consentement() -> ConfigConsentement:
    return charger_consentement()


# ============================================================================ contrôle de sécurité


def test_phrase_urgence_detectee_dans_une_phrase(controle: ControleSecurite) -> None:
    empreinte = empreinte_phrase("الياسمين فاح", SECRET)
    assert "الياسمين" not in empreinte  # jamais en clair
    assert controle.controler("أهلا، الياسمين فاح اليوم", empreinte) == "urgence"
    assert controle.controler("الْيَاسَمِين فاح", empreinte) == "urgence"  # voyelles ignorées
    assert controle.controler("الياسمين برك", empreinte) is None
    assert controle.controler("الياسمين فاح", None) is None


def test_empreinte_depend_du_secret() -> None:
    assert empreinte_phrase("الياسمين فاح", "a") != empreinte_phrase("الياسمين فاح", "b")
    with pytest.raises(ValueError):
        empreinte_phrase("   ", SECRET)


@pytest.mark.parametrize(
    "texte",
    [
        "Efface tout !",
        "s'il te plaît supprime tout",
        "امسح كل شي",
        "فسخلي كل شي توا",
        "امسحي كل شي",
        "فسخي كل شي يعيشك",
    ],
)
def test_efface_tout(controle: ControleSecurite, texte: str) -> None:
    assert controle.controler(texte) == "effacer"


@pytest.mark.parametrize("texte", ["كل شي باهي", "je veux tout savoir", "نحب نفهم كل شي"])
def test_pas_de_fausse_alerte(controle: ControleSecurite, texte: str) -> None:
    assert controle.controler(texte) is None


def test_urgence_avant_effacement(controle: ControleSecurite) -> None:
    empreinte = empreinte_phrase("الياسمين فاح", SECRET)
    assert controle.controler("الياسمين فاح، امسح كل شي", empreinte) == "urgence"


def test_empreinte_malformee_ignoree(controle: ControleSecurite) -> None:
    assert controle.controler("الياسمين فاح", "pas-une-empreinte") is None


def test_rapide(controle: ControleSecurite) -> None:
    empreinte = empreinte_phrase("الياسمين فاح", SECRET)
    texte = "راجلي ما عادش يخلص النفقة متاع الصغار " * 20
    # Meilleur temps sur 100 essais : insensible à une machine chargée (Ollama, CI).
    meilleur = float("inf")
    for _ in range(100):
        debut = time.perf_counter()
        controle.controler(texte, empreinte)
        meilleur = min(meilleur, time.perf_counter() - debut)
    assert meilleur < 0.005  # < 5 ms par tour


# ==================================================================== consentement (sans base)


@pytest.mark.parametrize(
    ("texte", "attendu"),
    [
        ("إيه موافقة", "oui"),
        ("ايه", "oui"),
        ("oui d'accord", "oui"),
        ("لا", "non"),
        ("لا، موش موافقة", "non"),  # « non » l'emporte
        ("non", "non"),
        ("شنوة؟", None),
        ("راجلي ما عادش يخلص", None),
    ],
)
def test_consentement_compris_par_le_code(
    consentement: ConfigConsentement, texte: str, attendu: str | None
) -> None:
    assert consentement.decider(texte) == attendu


def test_consentement_par_touches(consentement: ConfigConsentement) -> None:
    touches = charger_textes().touches
    assert consentement.decider(touches[consentement.touche_oui], touches) == "oui"
    assert consentement.decider(touches[consentement.touche_non], touches) == "non"
    assert consentement.decider(touches["3"], touches) is None


def test_textes_de_consentement_en_darija_propre(
    consentement: ConfigConsentement, catalogue: Catalogue
) -> None:
    mots = [m.darija for m in catalogue.mots_francais]
    a_eviter = [m for t in catalogue.glossaire.values() for m in t.a_eviter]
    for nom in ("texte", "merci", "refus", "redemander"):
        darija = getattr(consentement, nom).darija
        assert not contient_latin(darija), nom
        assert not trouver_expressions(darija, mots + a_eviter, sans_prefixes=True), nom
    # Le texte lu dit l'essentiel : voix non gardée, effacement possible, oui/non.
    assert "امسح كل شي" in consentement.texte.darija
    assert "efface tout" in consentement.texte.fr


# ============================================================================ rôles (sans base)

ROUTES_PERSONNEL = {
    "/api/stats/agregats": {"ministere", "admin"},
    "/api/stats/questions-sans-fiche": {"juriste", "admin"},
    "/api/admin/journal": {"admin"},
}


@pytest.fixture
def client(roles: Settings) -> TestClient:
    return TestClient(app)


@pytest.mark.parametrize("chemin", sorted(ROUTES_PERSONNEL))
def test_route_du_personnel_sans_jeton(client: TestClient, chemin: str) -> None:
    assert client.get(chemin).status_code == 401
    assert client.get(chemin, headers={"Authorization": "Bearer faux"}).status_code == 401
    assert client.get(chemin, headers={"Authorization": "Basic x"}).status_code == 401


@pytest.mark.parametrize("chemin", sorted(ROUTES_PERSONNEL))
@pytest.mark.parametrize("role", ["relais", "juriste", "ministere", "admin"])
def test_roles_autorises(client: TestClient, chemin: str, role: str) -> None:
    code = client.get(chemin, headers=entete(role)).status_code
    if role in ROUTES_PERSONNEL[chemin]:
        assert code == 503  # passé le contrôle d'accès ; pas de base dans ce test
    else:
        assert code == 403


def test_role_sans_jeton_configure_est_ferme() -> None:
    from sawti.config import get_settings

    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None)  # type: ignore[call-arg]
    try:
        r = TestClient(app).get("/api/stats/agregats", headers={"Authorization": "Bearer "})
    finally:
        app.dependency_overrides.pop(get_settings, None)
    assert r.status_code == 401


def test_toute_route_api_est_classee() -> None:
    """Une nouvelle route HTTP doit dire qui y a accès (sinon ce test échoue).

    Ouvertes : l'état des services, le dépôt d'une photo (pendant l'appel) et le dossier
    (protégé par numéro + code). Le WebSocket /ws/call n'apparaît pas dans OpenAPI.
    """
    # Routes de l'application : sans jeton du personnel, protégées par appareil + code
    # (tests/test_appli.py), sauf /textes qui ne sert que du contenu public.
    appli = {
        "/api/appli/textes",
        "/api/appli/voix/{cle}",
        "/api/appli/code",
        "/api/appli/ticket",
        "/api/appli/dossier",
    }
    ouvertes = {"/health", "/api/documents", "/api/me/dossier"} | appli
    assert set(app.openapi()["paths"]) == ouvertes | set(ROUTES_PERSONNEL)


def test_aucun_jeton_du_personnel_nouvre_un_dossier(client: TestClient) -> None:
    """Le dossier ne s'ouvre qu'avec numéro + code : un jeton (même admin) n'y suffit pas."""
    for role in ("ministere", "juriste", "relais", "admin"):
        r = client.get("/api/me/dossier", headers=entete(role))
        assert r.status_code in (422, 503)  # numéro et code exigés ; jamais 200


# ============================================================================ base de données


@pytest.fixture
def uid_session(dossier: DossierService) -> tuple[uuid.UUID, str]:
    sid = dossier.ouvrir_session(TEL)
    with dossier._sessions() as db:
        s = db.get(SessionAppel, uuid.UUID(sid))
        assert s is not None
        return s.utilisatrice_id, sid


def test_role_sql_des_stats_ne_lit_pas_le_dossier(
    sessions: sessionmaker[Session], uid_session: tuple[uuid.UUID, str]
) -> None:
    from sawti.stats.routes import lecture_stats

    with lecture_stats(sessions) as s:
        assert s.scalar(select(func.count()).select_from(text("stats.evenement"))) == 0
    for table in ("utilisatrice", "situation", "consentement", "journal_audit"):
        with lecture_stats(sessions) as s, pytest.raises(ProgrammingError, match="permission"):
            s.execute(text(f"SELECT 1 FROM dossier.{table}"))


def test_effacement_en_cascade(
    dossier: DossierService,
    sessions: sessionmaker[Session],
    uid_session: tuple[uuid.UUID, str],
) -> None:
    uid, sid = uid_session
    dossier.enregistrer_consentement(sid, "v-test")
    dossier.enregistrer_situation(sid, "statut_marital", "divorcee")
    dossier.programmer_rappel(sid, AUJOURD_HUI + dt.timedelta(days=3), "aller au tribunal")
    dossier.transferer_humain(sid, "question difficile")
    dossier.urgence(sid)
    dossier.definir_code(sid, "4321")
    with sessions.begin() as db:
        db.add(Tour(session_id=uuid.UUID(sid), numero=1, texte_asr_chiffre=b"x"))
        db.add(
            DroitTrouve(
                utilisatrice_id=uid,
                droit_id="aide_judiciaire",
                regle_version=AUJOURD_HUI,
                statut="eligible",
            )
        )
    tables: list[Any] = [Consentement, Situation, Rappel, Transfert, DroitTrouve, SessionAppel]
    with sessions() as db:
        assert all(db.scalar(select(func.count()).where(t.utilisatrice_id == uid)) for t in tables)

    assert dossier.effacer_dossier(sid).efface

    with sessions() as db:
        for t in tables:
            assert db.scalar(select(func.count()).where(t.utilisatrice_id == uid)) == 0, t
        assert db.scalar(select(func.count()).select_from(Tour)) == 0
        assert db.get(Utilisatrice, uid) is None
        journal = db.scalars(select(JournalAudit)).all()
    assert [(j.action, j.role, j.cible) for j in journal] == [
        ("effacement_dossier", "utilisatrice", None)  # aucune trace de QUI
    ]


def test_lecture_du_dossier_par_code(
    dossier: DossierService, uid_session: tuple[uuid.UUID, str]
) -> None:
    uid, sid = uid_session
    dossier.enregistrer_situation(sid, "nb_enfants", 2)
    dossier.programmer_rappel(sid, AUJOURD_HUI + dt.timedelta(days=3), "aller au tribunal")
    dossier.enregistrer_consentement(sid, "v-test")
    with pytest.raises(CodeRefuse):  # pas encore de code
        dossier.lire_dossier(TEL, "1234")
    dossier.definir_code(sid, "1234")
    with pytest.raises(ValueError):
        dossier.definir_code(sid, "12a4")

    lu = dossier.lire_dossier("20111222", "1234")  # même numéro, autre écriture
    assert lu.situation == {"nb_enfants": 2}
    assert [r.motif for r in lu.rappels] == ["aller au tribunal"]
    assert lu.consentement is not None and lu.consentement.version_texte == "v-test"

    with pytest.raises(CodeRefuse):
        dossier.lire_dossier(TEL, "9999")
    with pytest.raises(CodeRefuse):
        dossier.lire_dossier("+216 99 999 999", "1234")  # numéro inconnu : même réponse
    journal = [(j.action, j.role, j.cible) for j in dossier.journal()]
    assert ("lecture_dossier", "utilisatrice", str(uid)) in journal
    assert ("echec_code", "utilisatrice", str(uid)) in journal
    assert all(j[0] in ("lecture_dossier", "echec_code") for j in journal)


def test_blocage_apres_essais_faux(
    dossier: DossierService, sessions: sessionmaker[Session], uid_session: tuple[uuid.UUID, str]
) -> None:
    uid, sid = uid_session
    dossier.definir_code(sid, "1234")
    for _ in range(5):
        with pytest.raises(CodeRefuse):
            dossier.lire_dossier(TEL, "0000")
    with pytest.raises(CodeBloque):  # même le bon code est refusé pendant le blocage
        dossier.lire_dossier(TEL, "1234")
    with sessions.begin() as db:
        u = db.get(Utilisatrice, uid)
        assert u is not None and u.bloque_jusqua is not None
        u.bloque_jusqua = dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1)
    assert dossier.lire_dossier(TEL, "1234").situation == {}


@pytest.fixture
def client_dossier(dossier: DossierService, roles: Settings) -> Iterator[TestClient]:
    app.dependency_overrides[service_dossier] = lambda: dossier
    yield TestClient(app)
    app.dependency_overrides.pop(service_dossier, None)


def test_route_mon_dossier(
    client_dossier: TestClient, dossier: DossierService, uid_session: tuple[uuid.UUID, str]
) -> None:
    _, sid = uid_session
    dossier.enregistrer_situation(sid, "statut_marital", "veuve")
    dossier.definir_code(sid, "2580")
    ok = client_dossier.get("/api/me/dossier", headers={"X-Telephone": TEL, "X-Code": "2580"})
    assert ok.status_code == 200
    assert ok.json()["situation"] == {"statut_marital": "veuve"}

    # Un jeton du personnel ne remplace pas le code.
    r = client_dossier.get(
        "/api/me/dossier", headers={**entete("admin"), "X-Telephone": TEL, "X-Code": "0000"}
    )
    assert r.status_code == 401
    assert "veuve" not in r.text
    for _ in range(4):
        client_dossier.get("/api/me/dossier", headers={"X-Telephone": TEL, "X-Code": "0000"})
    r = client_dossier.get("/api/me/dossier", headers={"X-Telephone": TEL, "X-Code": "2580"})
    assert r.status_code == 429

    journal = client_dossier.get("/api/admin/journal", headers=entete("admin"))
    assert journal.status_code == 200
    actions = [j["action"] for j in journal.json()]
    assert actions.count("lecture_dossier") == 1 and actions.count("echec_code") == 5
    assert "veuve" not in journal.text  # aucun contenu dans le journal
    assert client_dossier.get("/api/admin/journal", headers=entete("ministere")).status_code == 403


def test_purge_des_textes_asr(
    sessions: sessionmaker[Session], uid_session: tuple[uuid.UUID, str]
) -> None:
    _, sid = uid_session
    maintenant = dt.datetime.now(dt.UTC)
    with sessions.begin() as db:
        db.add(
            Tour(
                session_id=uuid.UUID(sid),
                numero=1,
                texte_asr_chiffre=b"vieux",
                cree_le=maintenant - dt.timedelta(hours=25),
            )
        )
        db.add(
            Tour(
                session_id=uuid.UUID(sid),
                numero=2,
                texte_asr_chiffre=b"recent",
                cree_le=maintenant - dt.timedelta(hours=1),
            )
        )
    assert purger_textes_asr(sessions, dt.timedelta(hours=24)) == 1
    assert purger_textes_asr(sessions, dt.timedelta(hours=24)) == 0  # déjà fait
    with sessions() as db:
        textes = dict(db.execute(select(Tour.numero, Tour.texte_asr_chiffre)).all())
        actions = db.scalars(select(JournalAudit.action)).all()
    assert textes == {1: None, 2: b"recent"}
    assert actions == ["purge_textes_asr"]


# ============================================================================ appel : consentement


def _repondeur(agent: Agent, depot: DepotDocuments) -> RepondeurAgent:  # noqa: F811
    return RepondeurAgent(
        agent,
        consentement=charger_consentement(),
        touches=charger_textes().touches,
        depot=depot,
    )


@pytest.mark.anyio
async def test_consentement_avant_lagent(
    agent: Agent,  # noqa: F811
    faux: FauxLLM,  # noqa: F811
    depot: DepotDocuments,  # noqa: F811
    sessions: sessionmaker[Session],
    consentement: ConfigConsentement,
) -> None:
    conv = await _repondeur(agent, depot).ouvrir(TEL, "web")
    assert conv.annonce() == consentement.texte

    r = await conv.repondre("راجلي ما عادش يخلص النفقة")
    assert r.darija == consentement.redemander.darija
    assert faux.appels == []  # rien n'a été passé au LLM

    photo = depot.deposer(PNG_MINI)
    # Avant le consentement : mise de côté, ni jointe ni lue, jusqu'à sa réponse.
    assert conv.joindre_document(photo) is False
    assert conv.documents_liberes() == []
    assert conv.consentement_attendu

    r = await conv.repondre("إيه، موافقة")
    assert not conv.consentement_attendu
    assert r.darija == consentement.merci.darija and not r.termine
    assert faux.appels == []
    assert conv.documents_liberes() == [photo]  # elle a dit oui : la photo peut être lue
    assert depot.lire(photo)
    assert conv.documents_liberes() == []
    with sessions() as db:
        c = db.scalars(select(Consentement)).one()
        assert c.version_texte == consentement.version and c.audio_ref is None
        assert c.horodatage is not None

    # Appel suivant : la même version n'est pas redemandée.
    assert (await _repondeur(agent, depot).ouvrir(TEL, "web")).annonce() is None


@pytest.mark.anyio
async def test_refus_du_consentement_ne_garde_rien(
    agent: Agent,  # noqa: F811
    faux: FauxLLM,  # noqa: F811
    depot: DepotDocuments,  # noqa: F811
    sessions: sessionmaker[Session],
) -> None:
    conv = await _repondeur(agent, depot).ouvrir(TEL, "web")
    photo = depot.deposer(PNG_MINI)
    assert conv.joindre_document(photo) is False  # mise de côté
    r = await conv.repondre(charger_textes().touches["2"])  # touche 2 : non
    assert r.termine and r.nature == "fin"
    assert faux.appels == []
    with pytest.raises(Exception, match="introuvable"):  # non : la photo est effacée
        depot.lire(photo)
    assert conv.documents_liberes() == []
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(Utilisatrice)) == 0
        assert db.scalar(select(func.count()).select_from(Consentement)) == 0


@pytest.mark.anyio
async def test_photo_mise_de_cote_effacee_si_elle_raccroche(
    agent: Agent,  # noqa: F811
    depot: DepotDocuments,  # noqa: F811
) -> None:
    conv = await _repondeur(agent, depot).ouvrir(TEL, "web")
    photo = depot.deposer(PNG_MINI)
    assert conv.joindre_document(photo) is False
    conv.fermer()  # elle raccroche avant de répondre au consentement
    with pytest.raises(Exception, match="introuvable"):
        depot.lire(photo)


@pytest.mark.anyio
async def test_urgence_detectee_avant_le_consentement_et_le_llm(
    agent: Agent,  # noqa: F811
    faux: FauxLLM,  # noqa: F811
    sessions: sessionmaker[Session],
    consentement: ConfigConsentement,
) -> None:
    etat, boite = await agent.nouvelle_session(
        TEL, empreinte_urgence=empreinte_phrase("الياسمين فاح", SECRET_AGENT)
    )
    conv = _ConversationAgent(
        agent,
        etat,
        boite,
        StatsAppel(None, None),
        consentement=consentement,
        consentement_attendu=True,
    )
    r = await conv.repondre("الياسمين فاح")
    assert r.alerte == "urgence" and r.termine
    assert faux.appels == []
    with sessions() as db:
        assert db.scalars(select(Transfert.type)).all() == ["urgence"]
        assert db.scalar(select(func.count()).select_from(Consentement)) == 0


@pytest.mark.anyio
async def test_efface_tout_efface_aussi_les_photos(
    agent: Agent,  # noqa: F811
    faux: FauxLLM,  # noqa: F811
    depot: DepotDocuments,  # noqa: F811
    sessions: sessionmaker[Session],
) -> None:
    etat, boite = await agent.nouvelle_session(TEL)
    conv = _ConversationAgent(agent, etat, boite, StatsAppel(None, None), depot=depot)
    photo = depot.deposer(PNG_MINI)
    conv.joindre_document(photo)
    assert depot.lire(photo)

    r = await conv.repondre("امسح كل شي")
    assert r.alerte == "effacer"
    assert faux.appels == []
    with pytest.raises(Exception, match="introuvable"):
        depot.lire(photo)
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(Utilisatrice)) == 0
