"""Contrôles du dossier content/ : cohérence, et textes lisibles tels quels par Sawti."""

import shutil
from pathlib import Path

import pytest

from mcp_servers.rules import Catalogue, CatalogueError, charger_catalogue
from mcp_servers.rules.loader import dossier_content_par_defaut
from mcp_servers.rules.texte import contient_latin, normaliser, trouver_expressions


def _textes_darija(catalogue: Catalogue) -> list[tuple[str, str]]:
    out = []
    for fiche in catalogue.fiches.values():
        out.append((f"{fiche.id}.nom", fiche.nom_darija))
        out += [(f"{fiche.id}.{p}", t.darija) for p, t in fiche.parties.items()]
    out += [(f"glossaire.{t.notion}", t.darija) for t in catalogue.glossaire.values()]
    out += [(f"bureau.{b.id}", b.nom_darija) for b in catalogue.bureaux]
    return out


def test_chaque_regle_a_sa_fiche(catalogue: Catalogue) -> None:
    assert set(catalogue.regles) <= set(catalogue.fiches)


def test_contenu_non_valide_est_marque(catalogue: Catalogue) -> None:
    for fiche in catalogue.fiches.values():
        assert fiche.valideur is not None or fiche.a_valider, fiche.id


def test_darija_sans_lettre_latine(catalogue: Catalogue) -> None:
    fautifs = [ou for ou, texte in _textes_darija(catalogue) if contient_latin(texte)]
    assert not fautifs


def test_darija_sans_mot_francais_transcrit(catalogue: Catalogue) -> None:
    mots = [m.darija for m in catalogue.mots_francais]
    a_eviter = [m for t in catalogue.glossaire.values() for m in t.a_eviter]
    fautifs = {
        ou: trouves
        for ou, texte in _textes_darija(catalogue)
        if (trouves := trouver_expressions(texte, mots + a_eviter, sans_prefixes=True))
    }
    assert not fautifs


def test_fiches_sans_promesse(catalogue: Catalogue) -> None:
    fautifs = {}
    for fiche in catalogue.fiches.values():
        for partie, t in fiche.parties.items():
            trouves = trouver_expressions(t.fr, catalogue.promesses.fr)
            trouves += trouver_expressions(t.darija, catalogue.promesses.darija, sans_prefixes=True)
            if trouves:
                fautifs[f"{fiche.id}.{partie}"] = trouves
    assert not fautifs


def test_nom_darija_des_fiches_vient_du_glossaire(catalogue: Catalogue) -> None:
    termes = {normaliser(t.darija) for t in catalogue.glossaire.values()}
    for fiche in catalogue.fiches.values():
        assert normaliser(fiche.nom_darija) in termes, fiche.id


def test_bureaux_fictifs_sur_deux_gouvernorats(catalogue: Catalogue) -> None:
    assert len({b.gouvernorat for b in catalogue.bureaux}) >= 2
    assert all(b.fictif for b in catalogue.bureaux)


def test_sites_officiels_tunisiens(catalogue: Catalogue) -> None:
    assert catalogue.sites
    assert all(s.domaine.endswith(".tn") for s in catalogue.sites)


# ------------------------------------------------------------- normalisation


def test_normalisation_arabe() -> None:
    assert normaliser("أفوكا") == normaliser("افوكا")
    assert normaliser("مُحَامِي") == "محامي"


def test_recherche_sur_mots_entiers() -> None:
    assert trouver_expressions("نحب نمشي للبيرو", ["بيرو"]) == []  # mot entier par défaut
    assert trouver_expressions("نحب نمشي للبيرو", ["بيرو"], sans_prefixes=True) == ["بيرو"]
    assert trouver_expressions("بيروت", ["بيرو"], sans_prefixes=True) == []
    assert trouver_expressions("نمشي للـ بيرو", ["بيرو"]) == ["بيرو"]
    assert trouver_expressions("C'est SÛR !", ["c'est sûr"]) == ["c'est sûr"]
    assert trouver_expressions("Fonds de garantie", ["garanti"]) == []


# ------------------------------------------------------------- catalogue invalide refusé


@pytest.fixture
def content_copie(tmp_path: Path) -> Path:
    dest = tmp_path / "content"
    shutil.copytree(dossier_content_par_defaut(), dest)
    return dest


def test_cle_inconnue_refusee(content_copie: Path) -> None:
    regle = content_copie / "regles" / "amen_social.yaml"
    regle.write_text(
        regle.read_text(encoding="utf-8").replace(
            "revenus_faibles: { egal: true }", "salaire: { min: 1 }"
        ),
        encoding="utf-8",
    )
    with pytest.raises(CatalogueError, match="clé inconnue 'salaire'"):
        charger_catalogue(content_copie)


def test_valeur_hors_liste_refusee(content_copie: Path) -> None:
    regle = content_copie / "regles" / "fonds_garantie_pension.yaml"
    regle.write_text(
        regle.read_text(encoding="utf-8").replace("egal: divorcee }", "egal: divorcée }", 1),
        encoding="utf-8",
    )
    with pytest.raises(CatalogueError, match="refusée pour 'statut_marital'"):
        charger_catalogue(content_copie)


def test_regle_sans_fiche_refusee(content_copie: Path) -> None:
    (content_copie / "droits" / "amen_social.yaml").unlink()
    with pytest.raises(CatalogueError, match="aucune fiche"):
        charger_catalogue(content_copie)


def test_recherche_sans_article_defini() -> None:
    from mcp_servers.rules.texte import termes_de_recherche

    assert termes_de_recherche("النفقة") == termes_de_recherche("نفقة")
    assert termes_de_recherche("للمحكمة") == termes_de_recherche("محكمة")
    assert termes_de_recherche("ال") == {"ال"}  # trop court : inchangé
