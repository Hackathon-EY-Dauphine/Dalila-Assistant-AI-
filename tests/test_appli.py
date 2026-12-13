"""Application mobile : identifiant d'appareil + code à 4 chiffres, tickets d'appel."""

from __future__ import annotations

import re
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from mcp_servers.common import Refus
from mcp_servers.dossier.service import CodeBloque, CodeRefuse, DossierService
from sawti.appli import Tickets, cle_appareil, nouvel_appareil, phrases_voix
from sawti.config import Settings
from sawti.dossier.crypto import hmac_telephone, normaliser_telephone
from sawti.dossier.routes import service_dossier
from sawti.main import app

SECRET = "secret-de-test"


# ----------------------------------------------------------------------------- sans base


def test_identifiant_appareil_separe_des_numeros() -> None:
    appareil = nouvel_appareil()
    cle = cle_appareil(appareil)
    assert normaliser_telephone(cle) == cle
    assert hmac_telephone(cle, SECRET) != hmac_telephone("+216 20 111 222", SECRET)
    for faux in ("appareil:court", "appareil:" + "x" * 30 + "/..", "appareil:"):
        with pytest.raises(ValueError):
            normaliser_telephone(faux)


def test_identifiant_appareil_tire_au_hasard() -> None:
    assert len({nouvel_appareil() for _ in range(50)}) == 50
    assert len(nouvel_appareil()) >= 40


def test_ticket_a_usage_unique() -> None:
    t = Tickets()
    ticket = t.emettre("appareil:abc")
    assert t.prendre(ticket) == "appareil:abc"
    assert t.prendre(ticket) is None
    assert t.prendre("inconnu") is None


def test_ticket_expire() -> None:
    t = Tickets(duree_s=-1)
    assert t.prendre(t.emettre("appareil:abc")) is None


def test_textes_viennent_du_contenu() -> None:
    r = TestClient(app).get("/api/appli/textes")
    assert r.status_code == 200
    corps = r.json()
    assert corps["urgence"]["numero"]
    assert corps["droits"]["aide_judiciaire"] == "الإعانة العدلية"


def test_phrases_lues_en_darija_sans_droit() -> None:
    phrases = phrases_voix()
    for cle in ("accueil", "photo_conseils", "photo_lecture", "code_entrer", "efface"):
        assert phrases[cle]
    for cle, texte in phrases.items():
        assert not re.search(r"[A-Za-z]", texte), cle  # graphie arabe seulement
        assert not re.search(r"\d", texte), cle  # ni montant, ni délai, ni article


def test_voix_ne_lit_que_la_liste_fermee() -> None:
    client = TestClient(app)
    assert client.get("/api/appli/voix/inconnue").status_code == 404
    assert client.get("/api/appli/voix/..%2F..%2Fsecret").status_code == 404


def test_identifiant_mal_forme_refuse() -> None:
    r = TestClient(app).post(
        "/api/appli/ticket", headers={"X-Appareil": "../../etc", "X-Code": "1234"}
    )
    assert r.status_code in (401, 503)  # jamais 200


# ----------------------------------------------------------------------------- avec base


@pytest.fixture
def client(dossier: DossierService, roles: Settings) -> Iterator[TestClient]:
    app.dependency_overrides[service_dossier] = lambda: dossier
    yield TestClient(app)
    app.dependency_overrides.pop(service_dossier, None)


@pytest.fixture
def appareil(dossier: DossierService) -> tuple[str, str]:
    """Un premier appel depuis l'application : dossier neuf, sans code."""
    a = nouvel_appareil()
    sid = dossier.ouvrir_session(cle_appareil(a), canal="web")
    return a, sid


def test_code_choisi_une_seule_fois(dossier: DossierService, appareil: tuple[str, str]) -> None:
    a, sid = appareil
    cle = cle_appareil(a)
    dossier.enregistrer_situation(sid, "nb_enfants", 2)
    with pytest.raises(CodeRefuse):  # pas encore de code : rien ne s'ouvre
        dossier.lire_dossier(cle, "1234")
    dossier.proteger_par_code(cle, "1234")
    with pytest.raises(Refus):  # on ne remplace jamais un code
        dossier.proteger_par_code(cle, "9999")
    with pytest.raises(Refus):  # dossier inconnu
        dossier.proteger_par_code(cle_appareil(nouvel_appareil()), "1234")
    assert dossier.lire_dossier(cle, "1234").situation == {"nb_enfants": 2}


def test_reprise_exige_le_code(dossier: DossierService, appareil: tuple[str, str]) -> None:
    a, _ = appareil
    cle = cle_appareil(a)
    dossier.proteger_par_code(cle, "4321")
    dossier.verifier_acces(cle, "4321")
    for _ in range(5):
        with pytest.raises(CodeRefuse):
            dossier.verifier_acces(cle, "0000")
    with pytest.raises(CodeBloque):  # mêmes essais limités que la lecture
        dossier.lire_dossier(cle, "4321")


def test_meme_session_reprise(dossier: DossierService, appareil: tuple[str, str]) -> None:
    """Rouvrir avec l'identifiant retrouve SON dossier ; un autre appareil part de zéro."""
    a, sid = appareil
    dossier.enregistrer_situation(sid, "statut_marital", "veuve")
    sid2 = dossier.ouvrir_session(cle_appareil(a))
    assert dossier.lire_situation(sid2).situation == {"statut_marital": "veuve"}
    autre = dossier.ouvrir_session(cle_appareil(nouvel_appareil()))
    assert dossier.lire_situation(autre).situation == {}


def test_parcours_http(
    client: TestClient, dossier: DossierService, appareil: tuple[str, str]
) -> None:
    a, sid = appareil
    dossier.enregistrer_situation(sid, "statut_marital", "divorcee")
    h = {"X-Appareil": a}

    assert client.post("/api/appli/code", headers=h, json={"code": "12a4"}).status_code == 422
    assert client.post("/api/appli/code", headers=h, json={"code": "2468"}).status_code == 204
    assert client.post("/api/appli/code", headers=h, json={"code": "1111"}).status_code == 409

    r = client.get("/api/appli/dossier", headers={**h, "X-Code": "2468"})
    assert r.status_code == 200 and r.json()["situation"] == {"statut_marital": "divorcee"}
    faux = client.get("/api/appli/dossier", headers={**h, "X-Code": "0000"})
    assert faux.status_code == 401 and "divorcee" not in faux.text

    t = client.post("/api/appli/ticket", headers={**h, "X-Code": "2468"})
    assert t.status_code == 200 and t.json()["ticket"]
    assert client.post("/api/appli/ticket", headers={**h, "X-Code": "1357"}).status_code == 401

    # Un autre téléphone (autre identifiant) avec le bon code n'ouvre rien.
    autre = {"X-Appareil": nouvel_appareil(), "X-Code": "2468"}
    assert client.get("/api/appli/dossier", headers=autre).status_code == 401

    assert client.delete("/api/appli/dossier", headers={**h, "X-Code": "0000"}).status_code == 401
    ok = client.delete("/api/appli/dossier", headers={**h, "X-Code": "2468"})
    assert ok.status_code == 200 and ok.json() == {"efface": True}
    assert client.get("/api/appli/dossier", headers={**h, "X-Code": "2468"}).status_code == 401
