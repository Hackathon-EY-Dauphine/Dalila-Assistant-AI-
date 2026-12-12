"""Statistiques anonymes : aucune identité, masquage des petites cases, écran ministère."""

from __future__ import annotations

import datetime as dt
import itertools
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect
from sqlalchemy.orm import Session, sessionmaker

from mcp_servers.rules import Catalogue
from sawti.config import Settings
from sawti.dossier.models import Evenement
from sawti.main import app
from sawti.stats.agregats import PeriodeInvalide, agreger, masquer_groupe, verifier_periode
from sawti.stats.demo import generer
from sawti.stats.evenements import (
    CollecteurAppel,
    ConfigStats,
    EcrivainStats,
    EvenementAnonyme,
    charger_config_stats,
)
from sawti.stats.routes import sessions_stats
from tests.conftest import AUJOURD_HUI, entete


@pytest.fixture(scope="module")
def config() -> ConfigStats:
    return charger_config_stats()


@dataclass
class Trace:
    nom: str
    resultat: Any = None
    erreur: str | None = None
    arguments: dict[str, Any] = field(default_factory=dict)


def bilan(*statuts: tuple[str, str]) -> dict[str, Any]:
    return {"droits": [{"droit_id": d, "statut": s} for d, s in statuts]}


SITUATION = {"gouvernorat": "kairouan", "age": 34, "nb_enfants": 2, "statut_marital": "divorcee"}


async def situation() -> Mapping[str, Any]:
    return SITUATION


# ----------------------------------------------------------------------------- sans base


def test_config(config: ConfigStats, catalogue: Catalogue) -> None:
    assert config.seuil_masquage == 5
    assert config.tranche(34) == "30_44"
    assert config.tranche(17) == "moins_18"
    assert config.tranche(None) is None
    assert config.tranche(True) is None
    assert config.tranche("34") is None
    # Tranches contiguës, qui couvrent tout l'intervalle de la clé « age ».
    cle_age = catalogue.cles["age"]
    bornes = [(t.min, t.max) for t in config.tranches_age]
    assert bornes[0][0] == cle_age.min and bornes[-1][1] == cle_age.max
    assert all(a[1] + 1 == b[0] for a, b in itertools.pairwise(bornes))


def test_aucune_identite_dans_le_schema_stats() -> None:
    colonnes = {c.name for c in Evenement.__table__.columns}
    assert colonnes == {"id", "type", "droit_id", "gouvernorat", "tranche_age", "jour"}
    assert not Evenement.__table__.foreign_keys
    assert Evenement.__table__.schema == "stats"


@pytest.mark.anyio
async def test_collecteur(config: ConfigStats) -> None:
    c = CollecteurAppel(config)
    assert c.debut() == [EvenementAnonyme("appel")]

    evs = await c.tour(
        [
            Trace("enregistrer_situation", {"ok": True}),
            Trace(
                "chercher_droits", bilan(("aide_judiciaire", "eligible"), ("amen_social", "manque"))
            ),
        ],
        None,
        situation,
    )
    assert evs == [EvenementAnonyme("droit_eligible", "aide_judiciaire", "kairouan", "30_44")]
    # Aucun champ de l'événement ne reprend la situation au-delà de gouvernorat / tranche.
    assert "34" not in repr(evs) and "divorcee" not in repr(evs)

    # Le même droit retrouvé (ou via le sous-agent) n'est pas recompté.
    evs = await c.tour(
        [
            Trace(
                "deleguer_juridique",
                bilan(("aide_judiciaire", "eligible"), ("amen_social", "eligible")),
            )
        ],
        None,
        situation,
    )
    assert [e.droit_id for e in evs] == ["amen_social"]

    # Outil en erreur : rien.
    assert await c.tour([Trace("transferer_humain", None, "refus")], None, situation) == []
    evs = await c.tour([Trace("transferer_humain", {"ok": True})], None, situation)
    assert [e.type for e in evs] == ["transfert_humain"]


@pytest.mark.anyio
async def test_collecteur_ne_lit_la_situation_que_si_besoin(config: ConfigStats) -> None:
    lectures = 0

    async def compter() -> Mapping[str, Any]:
        nonlocal lectures
        lectures += 1
        return SITUATION

    c = CollecteurAppel(config)
    await c.tour([Trace("lire_fiche", {"texte": "…"})], None, compter)
    assert lectures == 0
    await c.tour([Trace("urgence", {"ok": True})], "urgence", compter)
    assert lectures == 1


@pytest.mark.anyio
async def test_effacement_sans_attribut(config: ConfigStats) -> None:
    async def interdit() -> Mapping[str, Any]:
        raise AssertionError("on ne relit pas un dossier qu'elle vient d'effacer")

    c = CollecteurAppel(config)
    evs = await c.tour([Trace("effacer_dossier", {"ok": True})], "effacer", interdit)
    assert evs == [EvenementAnonyme("effacement")]


@pytest.mark.anyio
async def test_situation_illisible_nempeche_pas_le_compte(config: ConfigStats) -> None:
    async def panne() -> Mapping[str, Any]:
        raise RuntimeError("mcp-dossier injoignable")

    evs = await CollecteurAppel(config).tour([Trace("urgence", {})], "urgence", panne)
    assert evs == [EvenementAnonyme("urgence")]


def test_masquage() -> None:
    assert masquer_groupe([12, 7, 5], 5) == [12, 7, 5]
    assert masquer_groupe([12, 4, 3], 5) == [12, None, None]
    # Une seule case masquée : on masque aussi la plus petite visible (sinon total - reste).
    assert masquer_groupe([12, 7, 2], 5) == [12, None, None]
    assert masquer_groupe([3], 5) == [None]
    assert masquer_groupe([], 5) == []


def test_periode(config: ConfigStats) -> None:
    verifier_periode(AUJOURD_HUI, AUJOURD_HUI, config)
    with pytest.raises(PeriodeInvalide):
        verifier_periode(AUJOURD_HUI, AUJOURD_HUI - dt.timedelta(days=1), config)
    with pytest.raises(PeriodeInvalide):
        verifier_periode(AUJOURD_HUI - dt.timedelta(days=400), AUJOURD_HUI, config)


def test_donnees_de_demo(config: ConfigStats, catalogue: Catalogue) -> None:
    gouvernorats = list(catalogue.cles["gouvernorat"].valeurs or ())
    tranches = [t.nom for t in config.tranches_age]
    kw: dict[str, Any] = {
        "aujourd_hui": AUJOURD_HUI,
        "jours": 30,
        "droits": sorted(catalogue.fiches),
        "gouvernorats": gouvernorats,
        "tranches": tranches,
    }
    evs = generer(**kw)
    assert evs == generer(**kw)  # reproductible
    assert {j for j, _ in evs} <= {AUJOURD_HUI - dt.timedelta(days=k) for k in range(30)}
    for _, e in evs:
        assert e.type in config.types
        assert e.droit_id is None or e.droit_id in catalogue.fiches
        assert e.gouvernorat is None or e.gouvernorat in gouvernorats
        assert e.tranche_age is None or e.tranche_age in tranches
        if e.type in ("appel", "effacement"):
            assert (e.gouvernorat, e.tranche_age) == (None, None)


def test_route_periode_invalide(config: ConfigStats, roles: Settings) -> None:
    app.dependency_overrides[sessions_stats] = lambda: None
    try:
        r = TestClient(app).get(
            "/api/stats/agregats?du=2026-12-10&au=2026-12-01", headers=entete("ministere")
        )
        assert r.status_code == 422
    finally:
        app.dependency_overrides.pop(sessions_stats, None)


# ----------------------------------------------------------------------------- avec base


def _remplir(
    sessions: sessionmaker[Session], lignes: list[tuple[dt.date, EvenementAnonyme]]
) -> None:
    with sessions.begin() as s:
        s.add_all(
            Evenement(
                type=e.type,
                droit_id=e.droit_id,
                gouvernorat=e.gouvernorat,
                tranche_age=e.tranche_age,
                jour=j,
            )
            for j, e in lignes
        )


def test_ecrivain(sessions: sessionmaker[Session]) -> None:
    ecrivain = EcrivainStats(sessions, aujourd_hui=lambda: AUJOURD_HUI)
    assert (
        ecrivain.ecrire([EvenementAnonyme("appel"), EvenementAnonyme("urgence", None, "tunis")])
        == 2
    )
    with sessions() as s:
        assert sorted((e.type, e.jour) for e in s.query(Evenement)) == [
            ("appel", AUJOURD_HUI),
            ("urgence", AUJOURD_HUI),
        ]
    # Aucune table du schéma stats ne pointe vers dossier.
    insp = inspect(sessions.kw["bind"])
    for table in insp.get_table_names(schema="stats"):
        assert insp.get_foreign_keys(table, schema="stats") == []


def test_agregats_masques(sessions: sessionmaker[Session], config: ConfigStats) -> None:
    j1, j2 = AUJOURD_HUI - dt.timedelta(days=1), AUJOURD_HUI
    aj, amen = "aide_judiciaire", "amen_social"
    _remplir(
        sessions,
        [(j1, EvenementAnonyme("appel"))] * 8
        + [(j2, EvenementAnonyme("appel"))] * 3
        + [(j1, EvenementAnonyme("droit_eligible", aj, "tunis", "30_44"))] * 6
        + [(j1, EvenementAnonyme("droit_eligible", amen, "kairouan", "18_29"))] * 2
        + [(j2, EvenementAnonyme("urgence", None, "tunis"))] * 1
        # hors période : ne compte pas
        + [(AUJOURD_HUI - dt.timedelta(days=60), EvenementAnonyme("appel"))] * 9,
    )
    with sessions() as s:
        a = agreger(s, j1, j2, config, {aj: "Aide judiciaire", amen: "Amen social"})

    totaux = {c.type: c.nombre for c in a.totaux}
    assert totaux == {"appel": 11, "droit_eligible": 8, "urgence": None}
    jours = {(c.jour, c.type): c.nombre for c in a.par_jour}
    # appel : j1 = 8 visible, j2 = 3 masqué -> 8 masqué aussi (sinon 11 - 8 = 3).
    assert jours[(j1, "appel")] is None and jours[(j2, "appel")] is None
    assert {c.droit_id: c.nombre for c in a.par_droit} == {aj: None, amen: None}
    gouv = {(c.gouvernorat, c.type): c.nombre for c in a.par_gouvernorat}
    assert gouv[(None, "appel")] == 11
    assert gouv[("tunis", "urgence")] is None
    # Aucune case visible sous le seuil, nulle part.
    for groupe in (a.totaux, a.par_jour, a.par_droit, a.par_gouvernorat, a.par_tranche_age):
        assert all(c.nombre is None or c.nombre >= config.seuil_masquage for c in groupe)


def test_route_agregats(sessions: sessionmaker[Session], roles: Settings) -> None:
    _remplir(sessions, [(AUJOURD_HUI, EvenementAnonyme("appel"))] * 7)
    app.dependency_overrides[sessions_stats] = lambda: sessions
    try:
        r = TestClient(app).get(
            f"/api/stats/agregats?du={AUJOURD_HUI}&au={AUJOURD_HUI}",
            headers=entete("ministere"),
        )
    finally:
        app.dependency_overrides.pop(sessions_stats, None)
    assert r.status_code == 200
    corps = r.json()
    assert corps["seuil_masquage"] == 5
    assert corps["totaux"] == [{"type": "appel", "nombre": 7}]
    assert "aide_judiciaire" in corps["droits"]


@dataclass
class FauxResultat:
    outils: list[Trace]
    alerte: str | None = None


class FausseBoite:
    async def situation(self) -> dict[str, Any]:
        return dict(SITUATION)


@pytest.mark.anyio
async def test_branchement_sur_lappel(sessions: sessionmaker[Session], config: ConfigStats) -> None:
    from sawti.voice.services import StatsAppel

    stats = StatsAppel(EcrivainStats(sessions, aujourd_hui=lambda: AUJOURD_HUI), config)
    await stats.debut()
    res = FauxResultat([Trace("chercher_droits", bilan(("aide_judiciaire", "eligible")))])
    await stats.tour(res, FausseBoite())
    await stats.tour(res, FausseBoite())  # même droit : pas recompté
    with sessions() as s:
        lignes = sorted(
            (e.type, e.droit_id, e.gouvernorat, e.tranche_age) for e in s.query(Evenement)
        )
    assert lignes == [
        ("appel", None, None, None),
        ("droit_eligible", "aide_judiciaire", "kairouan", "30_44"),
    ]


@pytest.mark.anyio
async def test_sans_base_les_stats_ne_font_rien(config: ConfigStats) -> None:
    from sawti.voice.services import StatsAppel

    stats = StatsAppel(None, config)
    await stats.debut()
    await stats.tour(FauxResultat([Trace("urgence", {})], "urgence"), FausseBoite())


# ------------------------------------------------------------- questions sans fiche


def _recherche(question: str, erreur: str | None = None) -> Trace:
    return Trace("chercher_sources_officielles", {"statut": "rien"}, erreur, {"question": question})


def test_collecteur_questions_sans_fiche(config: ConfigStats) -> None:
    c = CollecteurAppel(config)
    traces = [
        _recherche("logement social pour mère seule"),
        _recherche("tél 22 333 444", erreur="donnée personnelle"),  # refusée : jamais gardée
        _recherche("  "),
        Trace("lire_fiche", {}, None, {"question": "pas une recherche"}),
    ]
    assert c.questions_sans_fiche(traces) == ["logement social pour mère seule"]
    assert c.questions_sans_fiche(traces) == []  # une fois par appel


def test_questions_sans_fiche_route(sessions: sessionmaker[Session], roles: Settings) -> None:
    ecrivain = EcrivainStats(sessions, aujourd_hui=lambda: AUJOURD_HUI)
    assert ecrivain.ecrire_questions(["logement social", "logement social", "permis"]) == 3
    app.dependency_overrides[sessions_stats] = lambda: sessions
    try:
        r = TestClient(app).get(
            f"/api/stats/questions-sans-fiche?du={AUJOURD_HUI}&au={AUJOURD_HUI}",
            headers=entete("juriste"),
        )
    finally:
        app.dependency_overrides.pop(sessions_stats, None)
    assert r.status_code == 200
    assert r.json()["questions"] == [
        {"question_fr": "logement social", "nombre": 2, "dernier_jour": AUJOURD_HUI.isoformat()},
        {"question_fr": "permis", "nombre": 1, "dernier_jour": AUJOURD_HUI.isoformat()},
    ]
