"""Import du CSP (scripts/importer_csp.py) testé sur un extrait, sans PDF."""

from __future__ import annotations

import datetime as dt
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import yaml

from mcp_servers.rules import charger_catalogue
from mcp_servers.rules.loader import dossier_content_par_defaut

RACINE = Path(__file__).resolve().parents[1]

EXTRAIT = """CODE DU STATUT
LIVRE PREMIER DU MARIAGE
10) Des fiançailles
 Article Premier : La promesse de mariage ne constitue pas
mariage.
Art. 2\x01 : Chacun des deux fiancés a droit à la restitution des présents (1) .
____________________
(1) Modifié par la loi n° 93 - 74 du 12 juillet 1993.
2) Du mariage, proprement dit
          Art. 3: Le mariage n'est formé que par le consentement des deux époux.
12
LIVRE CINQ\x01LA GARDE
          Art. 53 bis : Quiconque, condamné à payer la pension, est puni.
__________________________
(1) Modifié par le décret - loi n° 64 - 1 du 20 février 1964, ratifié par loi n° 64 - 1
du 21 avril 1964.
          Art. 199 - Au cas où le legs est caduc, la chose fait retour.
Loi n° 57-3 du 1er août 1957 réglementant l'état civil
Art. 1 : Ceci n'est plus le Code.
"""


def _module() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "importer_csp", RACINE / "scripts" / "importer_csp.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # requis par @dataclass
    spec.loader.exec_module(mod)
    return mod


def test_decoupe_mot_pour_mot_sans_notes() -> None:
    m = _module()
    texte = m.re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", EXTRAIT)
    donnees = m.vers_yaml(m.decouper(texte), "test", dt.date(2026, 12, 13))
    a = {x["id"]: x for x in donnees["articles"]}
    assert list(a) == [
        "csp_1",
        "csp_2",
        "csp_3",
        "csp_53bis",
        "csp_199",
    ]  # s'arrête avant la loi 57-3
    assert a["csp_1"]["texte_fr"] == "La promesse de mariage ne constitue pas mariage."
    assert a["csp_2"]["texte_fr"] == (
        "Chacun des deux fiancés a droit à la restitution des présents."
    )
    assert "Modifié" not in a["csp_3"]["texte_fr"] and "12" not in a["csp_3"]["texte_fr"]
    assert "1964" not in a["csp_53bis"]["texte_fr"]
    assert a["csp_1"]["mots_cles"] == ["du mariage", "des fiançailles"]
    assert a["csp_53bis"]["mots_cles"] == ["la garde"]
    assert a["csp_53bis"]["reference"] == "Code du statut personnel, article 53 bis"
    assert all(x["a_valider"] for x in donnees["articles"])


def test_csp_importe_jamais_servi_comme_valide() -> None:
    """Le CSP importé (1993, non relu) doit rester marqué a_valider, article par article."""
    chemin = dossier_content_par_defaut() / "articles" / "csp.yaml"
    donnees = yaml.safe_load(chemin.read_text(encoding="utf-8"))
    assert "NON À JOUR" in donnees["source"]
    assert all(a["a_valider"] is True for a in donnees["articles"])
    ids = {a.id for t in charger_catalogue().textes_de_loi for a in t.articles}
    assert {"csp_1", "csp_53bis", "csp_56", "csp_213"} <= ids


def test_extraction_vide_ou_scannee_refusee() -> None:
    import pytest

    m = _module()
    with pytest.raises(m.ExtractionInvalide):
        m.verifier_extraction([])
    with pytest.raises(m.ExtractionInvalide, match="OCR"):
        m.verifier_extraction(["", "  ", "Art. 1 : texte assez long pour compter comme du texte."])
    with pytest.raises(m.ExtractionInvalide, match="illisibles"):
        m.verifier_extraction(["\ufffd" * 50 + "x" * 100])
    page = "Art. 1 : un texte assez long pour être une vraie page de texte."
    assert m.verifier_extraction([page, "", page]) == [2]


def test_rapport_signale_doublons_trous_et_vides() -> None:
    m = _module()
    texte = (
        "LIVRE PREMIER DU MARIAGE\n"
        "Art. 1 : Premier.\n"
        "Art. 1 : Doublon.\n"
        "Art. 3 : Troisième.\n"
        "Art. 4 :\n"
    )
    rapport = m.Rapport()
    donnees = m.vers_yaml(m.decouper(texte), "test", dt.date(2026, 1, 1), rapport)
    assert rapport.doublons == ["1"]
    assert rapport.vides == ["4"]
    assert rapport.numeros_manquants == [2]
    assert rapport.articles == 2
    art = donnees["articles"][0]
    assert art["numero"] == "1" and art["statut_validation"] == "a_valider"
    assert art["chapitre"] == "LIVRE PREMIER DU MARIAGE"


def test_notes_du_csp_hors_du_texte_des_articles() -> None:
    """Régression (import 84a3819) : deux notes « * » étaient collées dans les articles 119
    et 206. Elles sont maintenant des notes des articles 116 et 204, avec leur page."""
    textes = {t.id: t for t in charger_catalogue().textes_de_loi}
    articles = {a.id: a for a in textes["csp"].articles}
    assert "MARTABA" not in (articles["csp_119"].texte_fr or "")
    assert "entrent en vigueur" not in (articles["csp_206"].texte_fr or "")
    assert any("MARTABA" in n.texte for n in articles["csp_116"].notes)
    assert any("entrent en vigueur" in n.texte and n.page for n in articles["csp_204"].notes)
    assert textes["csp"].imports and textes["csp"].imports[0].langue == "fr"
