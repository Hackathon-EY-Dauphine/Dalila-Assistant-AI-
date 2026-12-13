"""Chaque outil MCP testé sans LLM, à travers un vrai client MCP (en mémoire)."""

from __future__ import annotations

import datetime as dt
import shutil
from pathlib import Path
from typing import Any

import pytest
from cryptography.exceptions import InvalidTag
from mcp.client.client import Client
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, sessionmaker

from mcp_servers.dossier.server import creer_serveur as serveur_dossier
from mcp_servers.dossier.service import DossierService
from mcp_servers.droits.server import creer_serveur as serveur_droits
from mcp_servers.droits.service import DroitsService
from mcp_servers.rules import Catalogue, charger_catalogue
from mcp_servers.rules.loader import dossier_content_par_defaut
from sawti.dossier.crypto import hacher_code, hmac_telephone, normaliser_telephone, verifier_code
from sawti.dossier.models import JournalAudit, Rappel, Situation, Transfert, Utilisatrice
from tests.conftest import AUJOURD_HUI, HMAC_TEST

pytestmark = pytest.mark.anyio

TELEPHONE = "+216 20 123 456"


async def _appel(client: Client, outil: str, **args: Any) -> dict[str, Any]:
    r = await client.call_tool(outil, args)
    assert not r.is_error, r.content
    assert r.structured_content is not None
    return r.structured_content


async def _refus(client: Client, outil: str, **args: Any) -> str:
    r = await client.call_tool(outil, args)
    assert r.is_error
    return " ".join(getattr(c, "text", "") for c in r.content)


# ============================================================================ mcp-droits


@pytest.fixture
def droits(catalogue: Catalogue) -> Client:
    return Client(serveur_droits(DroitsService(catalogue)))


async def test_droits_liste_des_outils(droits: Client) -> None:
    async with droits as c:
        noms = {t.name for t in (await c.list_tools()).tools}
    assert noms == {"chercher_droits", "lire_fiche", "chercher_article", "trouver_bureau"}


async def test_chercher_droits_scenario_reference(droits: Client) -> None:
    situation = {"statut_marital": "divorcee", "nb_enfants": 2, "pension_payee": False}
    async with droits as c:
        r = await _appel(c, "chercher_droits", situation=situation)
    par_id = {d["droit_id"]: d for d in r["droits"]}
    assert par_id["fonds_garantie_pension"]["statut"] == "manque"
    assert par_id["fonds_garantie_pension"]["manque"] == ["jugement_pension"]
    assert par_id["fonds_garantie_pension"]["nom_darija"] == "صندوق ضمان النفقة وجراية الطلاق"
    # « revenus_faibles » débloque deux droits : c'est la question la plus utile.
    assert r["informations_manquantes"][0]["cle"] == "revenus_faibles"
    assert r["informations_manquantes"][0]["nb_droits"] == 2


async def test_chercher_droits_refuse_cle_inconnue(droits: Client) -> None:
    async with droits as c:
        msg = await _refus(c, "chercher_droits", situation={"salaire": 300})
    assert "clé de situation inconnue" in msg


async def test_lire_fiche(droits: Client) -> None:
    async with droits as c:
        r = await _appel(c, "lire_fiche", droit_id="aide_judiciaire", partie="ou_aller")
        msg = await _refus(c, "lire_fiche", droit_id="pension_magique", partie="pieces")
        r2 = await c.call_tool("lire_fiche", {"droit_id": "aide_judiciaire", "partie": "prix"})
    assert r["texte_darija"].startswith("لمكتب الإعانة العدلية")
    assert r["a_valider"] is True
    assert "droit inconnu" in msg
    assert r2.is_error  # partie hors liste : refusée par le schéma


async def test_trouver_bureau(droits: Client) -> None:
    async with droits as c:
        r = await _appel(c, "trouver_bureau", type="cnss", gouvernorat="kairouan")
        vide = await _appel(c, "trouver_bureau", type="association", gouvernorat="tunis")
        msg = await _refus(c, "trouver_bureau", type="cnss", gouvernorat="paris")
    assert [b["id"] for b in r["bureaux"]] == ["kairouan_cnss_1"]
    assert "fictives" in r["message"]
    assert vide["bureaux"] == []
    assert "Ne rien inventer" in vide["message"]
    assert "gouvernorat inconnu" in msg


async def test_chercher_article_sans_article_valide(droits: Client) -> None:
    async with droits as c:
        r = await _appel(c, "chercher_article", question="pension alimentaire")
    assert r["articles"] == []
    assert "Ne citer aucun article" in r["message"]


async def test_chercher_article_cite_mot_pour_mot(tmp_path: Path) -> None:
    content = tmp_path / "content"
    shutil.copytree(dossier_content_par_defaut(), content)
    (content / "articles" / "exemple.yaml").write_text(
        "texte: Texte d'exemple (TEST, pas une vraie loi)\n"
        "source: fixture de test\n"
        "articles:\n"
        "  - id: ex_1\n"
        "    reference: Article 1\n"
        "    texte_fr: Ceci est un texte de test.\n"
        "    mots_cles: [pension, نفقة]\n"
        "    valideur: test\n"
        "    version: 2026-12-12\n",
        encoding="utf-8",
    )
    service = DroitsService(charger_catalogue(content))
    async with Client(serveur_droits(service)) as c:
        r = await _appel(c, "chercher_article", question="il ne paie pas la النفقة")
    assert r["articles"][0]["texte_fr"] == "Ceci est un texte de test."
    assert r["articles"][0]["source"] == "fixture de test"


async def test_articles_a_valider_caches_hors_demo(catalogue: Catalogue) -> None:
    async with Client(serveur_droits(DroitsService(catalogue))) as c:
        r = await _appel(c, "chercher_article", question="garde des enfants")
    assert r["articles"] == []
    assert r["source_non_validee"] is False


async def test_articles_a_valider_servis_en_demo_et_signales(catalogue: Catalogue) -> None:
    service = DroitsService(catalogue, articles_non_valides=True)
    async with Client(serveur_droits(service)) as c:
        r = await _appel(c, "chercher_article", question="pension alimentaire enfants")
    assert r["articles"], "le CSP importé doit répondre en démo"
    assert all(a["a_valider"] for a in r["articles"])
    assert r["source_non_validee"] is True
    assert "PAS ENCORE RELU" in r["message"]


async def test_chercher_article_cherche_aussi_dans_le_texte(tmp_path: Path) -> None:
    content = tmp_path / "content"
    shutil.copytree(dossier_content_par_defaut(), content)
    (content / "articles" / "exemple.yaml").write_text(
        "texte: Texte d'exemple (TEST, pas une vraie loi)\n"
        "source: fixture de test\n"
        "articles:\n"
        "  - id: ex_1\n"
        "    reference: Article 1\n"
        "    texte_fr: Le père doit pourvoir au logement des enfants.\n"
        "    mots_cles: [filiation]\n"
        "    valideur: test\n"
        "    version: 2026-12-12\n"
        "  - id: ex_2\n"
        "    reference: Article 2\n"
        "    texte_fr: Les enfants sont élevés par les parents.\n"
        "    valideur: test\n"
        "    version: 2026-12-12\n",
        encoding="utf-8",
    )
    service = DroitsService(charger_catalogue(content))
    async with Client(serveur_droits(service)) as c:
        r = await _appel(c, "chercher_article", question="logement de l'enfant")
    # « logement » (rare) pèse plus que « enfant » (fréquent) ; pluriel et singulier se valent.
    assert [a["id"] for a in r["articles"]] == ["ex_1", "ex_2"]
    assert r["source_non_validee"] is False


def test_statut_validation_compatible_et_jamais_automatique() -> None:
    """Anciens YAML : statut déduit de a_valider. « valide » exige un juriste nommé et une
    date de vérification ; un article a_valider ne peut pas se dire « valide »."""
    import datetime as dt

    from pydantic import ValidationError

    from mcp_servers.rules.models import Article, StatutValidation

    base = {"id": "a", "reference": "Article 1", "texte_fr": "x", "version": dt.date(2026, 1, 1)}
    assert Article(**base, valideur="Me X").statut == StatutValidation.VALIDE
    assert Article(**base, valideur="?", a_valider=True).statut == StatutValidation.A_VALIDER
    with pytest.raises(ValidationError):
        Article(**base, valideur="Me X", a_valider=True, statut_validation="valide")
    with pytest.raises(ValidationError):  # pas de date de vérification
        Article(**base, valideur="Me X", statut_validation="valide")
    with pytest.raises(ValidationError):
        Article(
            **base,
            valideur="À VALIDER (import)",
            statut_validation="valide",
            derniere_verification=dt.date(2026, 1, 2),
        )
    with pytest.raises(ValidationError):  # en cours de relecture -> encore a_valider
        Article(**base, valideur="Me X", statut_validation="en_verification")
    ok = Article(
        **base,
        valideur="Me X",
        statut_validation="valide",
        derniere_verification=dt.date(2026, 1, 2),
        numero="53bis",
        amendements=[{"texte": "Loi n° 0000-00 (TEST)", "nature": "modifie"}],
    )
    assert ok.statut == StatutValidation.VALIDE


async def test_article_obsolete_jamais_servi(tmp_path: Path) -> None:
    content = tmp_path / "content"
    shutil.copytree(dossier_content_par_defaut(), content)
    (content / "articles" / "csp.yaml").unlink()  # seule la fixture doit répondre
    (content / "articles" / "exemple.yaml").write_text(
        "texte: Texte d'exemple (TEST, pas une vraie loi)\n"
        "source: fixture de test\n"
        "articles:\n"
        "  - id: ex_1\n"
        "    reference: Article 1\n"
        "    texte_fr: Ancienne règle sur la pension.\n"
        "    valideur: test\n"
        "    version: 2026-12-12\n"
        "    a_valider: true\n"
        "    statut_validation: obsolete\n"
        "  - id: ex_2\n"
        "    reference: Article 2\n"
        "    texte_fr: Règle actuelle sur la pension.\n"
        "    valideur: test\n"
        "    version: 2026-12-12\n",
        encoding="utf-8",
    )
    service = DroitsService(charger_catalogue(content), articles_non_valides=True)
    async with Client(serveur_droits(service)) as c:
        r = await _appel(c, "chercher_article", question="pension")
    assert [a["id"] for a in r["articles"]] == ["ex_2"]
    assert r["articles"][0]["statut_validation"] == "valide"


def test_csp_importe_reste_a_valider(catalogue: Catalogue) -> None:
    csp = next(t for t in catalogue.textes_de_loi if t.id == "csp")
    assert csp.a_jour_au is not None and csp.officiel is False
    assert all(a.statut == "a_valider" and a.numero for a in csp.articles)
    assert all(a.chapitre for a in csp.articles)


# ============================================================================ mcp-dossier


@pytest.fixture
def client_dossier(dossier: DossierService) -> Client:
    return Client(serveur_dossier(dossier))


async def test_dossier_liste_des_outils(client_dossier: Client) -> None:
    async with client_dossier as c:
        noms = {t.name for t in (await c.list_tools()).tools}
    assert noms == {
        "enregistrer_situation",
        "lire_situation",
        "programmer_rappel",
        "transferer_humain",
        "urgence",
        "effacer_dossier",
    }


async def test_situation_enregistree_et_chiffree(
    dossier: DossierService, client_dossier: Client, sessions: sessionmaker[Session]
) -> None:
    sid = dossier.ouvrir_session(TELEPHONE)
    async with client_dossier as c:
        await _appel(
            c, "enregistrer_situation", session_id=sid, cle="statut_marital", valeur="divorcee"
        )
        await _appel(c, "enregistrer_situation", session_id=sid, cle="nb_enfants", valeur=2)
        await _appel(c, "enregistrer_situation", session_id=sid, cle="pension_payee", valeur=False)
        await _appel(c, "enregistrer_situation", session_id=sid, cle="nb_enfants", valeur=3)
        lue = await _appel(c, "lire_situation", session_id=sid)

    assert lue["situation"] == {
        "statut_marital": "divorcee",
        "nb_enfants": 3,
        "pension_payee": False,
    }

    with sessions() as db:
        brut = db.scalars(select(Situation.valeur_chiffre)).all()
        assert len(brut) == 3
        assert all(b"divorcee" not in v for v in brut)  # rien en clair en base
        u = db.scalars(select(Utilisatrice)).one()
        assert u.hmac_telephone == hmac_telephone(TELEPHONE, HMAC_TEST)
        assert "123456" not in u.hmac_telephone


async def test_situation_refuse_hors_liste(dossier: DossierService, client_dossier: Client) -> None:
    sid = dossier.ouvrir_session(TELEPHONE)
    async with client_dossier as c:
        m1 = await _refus(c, "enregistrer_situation", session_id=sid, cle="salaire", valeur=300)
        m2 = await _refus(c, "enregistrer_situation", session_id=sid, cle="nb_enfants", valeur=-1)
        m3 = await _refus(c, "enregistrer_situation", session_id=sid, cle="pension_payee", valeur=1)
        m4 = await _refus(c, "lire_situation", session_id="pas-un-uuid")
    assert "clé inconnue" in m1
    assert "valeur refusée" in m2
    assert "valeur refusée" in m3  # 1 n'est pas un booléen
    assert "session inconnue" in m4


async def test_valeur_copiee_dans_une_autre_ligne_illisible(
    dossier: DossierService, sessions: sessionmaker[Session]
) -> None:
    sid = dossier.ouvrir_session(TELEPHONE)
    dossier.enregistrer_situation(sid, "statut_marital", "divorcee")
    dossier.enregistrer_situation(sid, "pension_payee", False)
    with sessions.begin() as db:
        a = db.scalars(select(Situation).where(Situation.cle == "statut_marital")).one()
        b = db.scalars(select(Situation).where(Situation.cle == "pension_payee")).one()
        b.valeur_chiffre = a.valeur_chiffre
    with pytest.raises(InvalidTag):
        dossier.lire_situation(sid)


async def test_programmer_rappel(
    dossier: DossierService, client_dossier: Client, sessions: sessionmaker[Session]
) -> None:
    sid = dossier.ouvrir_session(TELEPHONE)
    demain = (AUJOURD_HUI + dt.timedelta(days=1)).isoformat()
    async with client_dossier as c:
        r = await _appel(c, "programmer_rappel", session_id=sid, date=demain, motif="pièces CNSS")
        passe = await _refus(c, "programmer_rappel", session_id=sid, date="2020-01-01", motif="x")
        loin = await _refus(c, "programmer_rappel", session_id=sid, date="2030-01-01", motif="x")
        vide = await _refus(c, "programmer_rappel", session_id=sid, date=demain, motif="  ")
    assert r["date"] == demain
    assert "date refusée" in passe
    assert "date refusée" in loin
    assert "motif" in vide
    with sessions() as db:
        rappel = db.scalars(select(Rappel)).one()
        assert b"CNSS" not in rappel.motif_chiffre


async def test_transferer_humain_et_urgence(
    dossier: DossierService, client_dossier: Client, sessions: sessionmaker[Session]
) -> None:
    sid = dossier.ouvrir_session(TELEPHONE)
    async with client_dossier as c:
        h = await _appel(c, "transferer_humain", session_id=sid, motif="question hors catalogue")
        u = await _appel(c, "urgence", session_id=sid)
    assert h["type"] == "humain"
    assert u["type"] == "urgence"
    assert u["numero"] == "1899"  # vient de content/urgence.yaml
    with sessions() as db:
        assert sorted(db.scalars(select(Transfert.type)).all()) == ["humain", "urgence"]


async def test_effacer_dossier_cascade_et_audit_sans_contenu(
    dossier: DossierService, client_dossier: Client, sessions: sessionmaker[Session]
) -> None:
    sid = dossier.ouvrir_session(TELEPHONE)
    autre = dossier.ouvrir_session("+216 98 765 432")
    dossier.enregistrer_situation(sid, "statut_marital", "divorcee")
    dossier.enregistrer_situation(autre, "statut_marital", "veuve")
    dossier.programmer_rappel(sid, AUJOURD_HUI, "rappel")
    dossier.transferer_humain(sid, "aide")

    async with client_dossier as c:
        r = await _appel(c, "effacer_dossier", session_id=sid)
        apres = await _refus(c, "lire_situation", session_id=sid)
    assert r["efface"] is True
    assert "session inconnue" in apres

    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(Utilisatrice)) == 1
        assert db.scalar(select(func.count()).select_from(Rappel)) == 0
        assert db.scalar(select(func.count()).select_from(Transfert)) == 0
        assert db.scalar(select(func.count()).select_from(Situation)) == 1  # celle de l'autre
        audit = db.scalars(select(JournalAudit)).one()
        assert audit.action == "effacement_dossier"
        colonnes = db.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'dossier' AND table_name = 'journal_audit'"
            )
        ).scalars()
        # Aucune colonne de contenu ; pour un effacement, ni cible ni identité.
        assert set(colonnes) == {"id", "action", "role", "cible", "horodatage"}
        assert (audit.role, audit.cible) == ("utilisatrice", None)
    assert dossier.lire_situation(autre).situation == {"statut_marital": "veuve"}


# ============================================================================ base et migrations


def test_migrations_a_jour_avec_les_modeles(db_url: str) -> None:
    from alembic import command
    from alembic.config import Config

    from tests.conftest import RACINE

    cfg = Config(str(RACINE / "api" / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", db_url.replace("%", "%%"))
    command.check(cfg)  # échoue si un modèle a changé sans migration


def test_schema_stats_sans_lien_vers_dossier(sessions: sessionmaker[Session]) -> None:
    with sessions() as db:
        fk = db.execute(
            text(
                "SELECT count(*) FROM information_schema.table_constraints "
                "WHERE table_schema = 'stats' AND constraint_type = 'FOREIGN KEY'"
            )
        ).scalar()
    assert fk == 0


# ============================================================================ crypto (sans base)


def test_telephone_normalise() -> None:
    assert normaliser_telephone("20 123 456") == "21620123456"
    assert normaliser_telephone("00216 20-123-456") == "21620123456"
    assert hmac_telephone("+216 20 123 456", "s") == hmac_telephone("20123456", "s")
    with pytest.raises(ValueError):
        normaliser_telephone("12")


def test_code_a_quatre_chiffres() -> None:
    h = hacher_code("1234", "poivre")
    assert "1234" not in h
    assert verifier_code("1234", h, "poivre")
    assert not verifier_code("4321", h, "poivre")
    assert not verifier_code("1234", h, "autre-poivre")
    with pytest.raises(ValueError):
        hacher_code("12a4", "poivre")
