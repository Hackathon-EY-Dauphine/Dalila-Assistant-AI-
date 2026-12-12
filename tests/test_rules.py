"""Moteur de règles : cas de test du contenu + comportement du moteur."""

import pytest

from mcp_servers.rules import Catalogue, Statut, charger_catalogue, chercher_droits, evaluer_regle
from mcp_servers.rules.engine import evaluer_condition
from mcp_servers.rules.models import Attendu, parser_condition

# ------------------------------------------------------------- cas `tests:` de chaque règle

_CATALOGUE = charger_catalogue()
_CAS = [
    pytest.param(regle_id, i, id=f"{regle_id}-{i}")
    for regle_id, regle in sorted(_CATALOGUE.regles.items())
    for i in range(len(regle.tests))
]


@pytest.mark.parametrize(("regle_id", "i"), _CAS)
def test_cas_de_la_regle(catalogue: Catalogue, regle_id: str, i: int) -> None:
    regle = catalogue.regles[regle_id]
    cas = regle.tests[i]
    resultat = evaluer_regle(regle, cas.situation)
    assert resultat.statut == cas.attendu.statut
    assert resultat.manque == cas.attendu.manque


@pytest.mark.parametrize("regle_id", sorted(_CATALOGUE.regles))
def test_chaque_regle_couvre_les_trois_statuts(catalogue: Catalogue, regle_id: str) -> None:
    statuts = {cas.attendu.statut for cas in catalogue.regles[regle_id].tests}
    assert statuts == set(Statut), f"{regle_id} : il manque {set(Statut) - statuts}"


def test_catalogue_initial(catalogue: Catalogue) -> None:
    assert {"fonds_garantie_pension", "aide_judiciaire", "amen_social"} <= set(catalogue.regles)


def test_scenario_reference_phase_3(catalogue: Catalogue) -> None:
    """Divorcée, 2 enfants, pension impayée : le moteur dit quoi demander ensuite."""
    situation = {"statut_marital": "divorcee", "nb_enfants": 2, "pension_payee": False}
    res = {r.droit_id: r for r in chercher_droits(catalogue.regles.values(), situation)}
    assert res["fonds_garantie_pension"].manque == ("jugement_pension",)
    assert res["amen_social"].manque == ("revenus_faibles",)

    situation |= {"jugement_pension": True, "besoin_justice": True}
    res = {r.droit_id: r for r in chercher_droits(catalogue.regles.values(), situation)}
    assert res["fonds_garantie_pension"].statut == Statut.ELIGIBLE
    assert res["aide_judiciaire"].manque == ("revenus_faibles",)


def test_resultat_porte_source_et_raisons(catalogue: Catalogue) -> None:
    regle = catalogue.regles["fonds_garantie_pension"]
    situation = {
        "statut_marital": "divorcee",
        "nb_enfants": 2,
        "jugement_pension": True,
        "pension_payee": False,
    }
    r = evaluer_regle(regle, situation)
    assert r.source == regle.source
    assert r.regle_version == regle.version
    assert "statut_marital = divorcee" in r.raisons


def test_tri_par_urgence(catalogue: Catalogue) -> None:
    res = chercher_droits(catalogue.regles.values(), {})
    assert [r.urgence for r in res] == sorted(r.urgence for r in res)


# ------------------------------------------------------------- moteur, sur des conditions inventées


def _etat(brut: dict[str, object], situation: dict[str, bool | int | str]) -> bool | None:
    return evaluer_condition(parser_condition(brut), situation).etat


def test_un_parmi() -> None:
    cond = {"un_parmi": [{"a": {"egal": True}}, {"b": {"min": 3}}]}
    assert _etat(cond, {"a": False, "b": 4}) is True
    assert _etat(cond, {"a": False, "b": 1}) is False
    assert _etat(cond, {"a": False}) is None
    assert _etat(cond, {"b": 5}) is True  # une branche vraie suffit, même si l'autre manque


def test_tout_faux_l_emporte_sur_inconnu() -> None:
    cond = {"tout": [{"a": {"egal": True}}, {"b": {"egal": True}}]}
    assert _etat(cond, {"a": False}) is False
    e = evaluer_condition(parser_condition(cond), {})
    assert e.etat is None
    assert e.manque == {"a", "b"}


def test_min_max_dans() -> None:
    assert _etat({"n": {"min": 1, "max": 3}}, {"n": 2}) is True
    assert _etat({"n": {"min": 1, "max": 3}}, {"n": 4}) is False
    assert _etat({"g": {"dans": ["tunis", "sfax"]}}, {"g": "sfax"}) is True
    assert _etat({"g": {"dans": ["tunis", "sfax"]}}, {"g": "kef"}) is False


def test_booleen_et_entier_ne_se_confondent_pas() -> None:
    assert _etat({"n": {"egal": 1}}, {"n": True}) is False
    assert _etat({"b": {"egal": True}}, {"b": 1}) is False
    assert _etat({"n": {"min": 1}}, {"n": True}) is False


def test_conditions_imbriquees() -> None:
    cond = {
        "tout": [{"a": {"egal": "x"}}, {"un_parmi": [{"b": {"egal": True}}, {"c": {"min": 1}}]}]
    }
    assert _etat(cond, {"a": "x", "c": 2}) is True
    assert _etat(cond, {"a": "y", "c": 2}) is False


def test_condition_invalide() -> None:
    with pytest.raises(ValueError):
        parser_condition({"a": {"egal": 1}, "b": {"egal": 2}})
    with pytest.raises(ValueError):
        parser_condition({"a": {}})


def test_lecture_attendu() -> None:
    assert Attendu.depuis_texte("eligible").statut == Statut.ELIGIBLE
    a = Attendu.depuis_texte("manque [b, a]")
    assert a.statut == Statut.MANQUE
    assert a.manque == ("a", "b")
    with pytest.raises(ValueError):
        Attendu.depuis_texte("manque []")
