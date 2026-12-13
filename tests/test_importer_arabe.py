"""Importeur : arabe, pages à problème, OCR, fusion prudente.

Les PDF de tests/fixtures/importer/ sont SYNTHÉTIQUES et FICTIFS (generer_fixtures.py) :
ils vérifient le comportement du code, pas la qualité d'extraction d'un vrai Journal officiel.
"""

from __future__ import annotations

import datetime as dt
import shutil
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

from mcp_servers.rules.models import TexteDeLoi
from tests.test_importer_csp import _module

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "importer"
JOUR = dt.date(2026, 12, 13)


@pytest.fixture(scope="module")
def m() -> ModuleType:
    return _module()


# Texte arabe en ordre LOGIQUE (ce que donnerait une bonne source ou un bon OCR). Fictif.
PAGE_AR = """نص تجريبي للاختبار فقط
الكتاب الأول
في الأحكام التجريبية
الفصل الأول : هذا نصّ تجريبيٌّ أوّل، يُستعمل للاختبار فقط.
الفصل 2 : لكلّ طرف الحقّ في الإعلام (1).
الفصل 2 مكرر (جديد) : يُطبّق هذا الفصل على الحالات المذكورة بالفصل 2؛ وفق الإجراءات
(procédure) المعمول بها.
الفصل 12 من هذه المجلة لا يُطبّق هنا.
____________
(1) نقح بالقانون التجريبي عدد 0
لسنة 0000.
"""
PAGE_AR_2 = """الباب الثاني
في أحكام أخرى
الفصل ٣ : تُحسب الآجال بالأيام؟ نعم.
"""


def _ar(m: ModuleType, pages: list[str]) -> dict[str, Any]:
    d = m.decouper_detail(pages, "ar", None)
    profil = m.Profil("essai", "Texte d'essai", "fixture", None, "2026-01-01")
    donnees = m.vers_yaml(d.articles, "fixture", JOUR, profil=profil, langue="ar", decoupage=d)
    return {a["id"]: a for a in donnees["articles"]}


# ------------------------------------------------------------------------------ découpage


def test_arabe_numeros_bis_et_chiffres_indiens(m: ModuleType) -> None:
    a = _ar(m, [PAGE_AR, PAGE_AR_2])
    assert list(a) == ["essai_1", "essai_2", "essai_2bis", "essai_3"]
    assert a["essai_2bis"]["reference"] == "Texte d'essai, article 2 bis"
    assert a["essai_1"]["reference"] == "Texte d'essai, article premier"


def test_arabe_mot_pour_mot(m: ModuleType) -> None:
    """Voyelles, chadda, ponctuation arabe et mot français gardés tels quels."""
    a = _ar(m, [PAGE_AR, PAGE_AR_2])
    assert a["essai_1"]["texte_ar"] == "هذا نصّ تجريبيٌّ أوّل، يُستعمل للاختبار فقط."
    assert "texte_fr" not in a["essai_1"]
    assert a["essai_2bis"]["texte_ar"] == (
        "يُطبّق هذا الفصل على الحالات المذكورة بالفصل 2؛ وفق الإجراءات (procédure) المعمول بها. "
        "الفصل 12 من هذه المجلة لا يُطبّق هنا."
    )  # « الفصل 12 من… » est un renvoi, pas un nouvel article
    assert a["essai_3"]["texte_ar"] == "تُحسب الآجال بالأيام؟ نعم."


def test_arabe_titres_mention_et_notes(m: ModuleType) -> None:
    a = _ar(m, [PAGE_AR, PAGE_AR_2])
    assert a["essai_1"]["chapitre"] == "الكتاب الأول في الأحكام التجريبية"
    assert a["essai_3"]["section"] == "الباب الثاني / في أحكام أخرى"
    assert a["essai_2bis"]["mention"] == "(جديد)"
    # Note sur deux lignes, rattachée par son appel « (1) », avec sa page ; texte sans l'appel.
    assert a["essai_2"]["notes"] == [
        {"texte": "(1) نقح بالقانون التجريبي عدد 0 لسنة 0000.", "page": 1, "appel": "1"}
    ]
    assert a["essai_2"]["texte_ar"] == "لكلّ طرف الحقّ في الإعلام."
    assert a["essai_3"]["pages"] == [2]


def test_texte_mixte_arabe_francais_garde_les_deux(m: ModuleType) -> None:
    a = _ar(m, ["الفصل 4 : يُقدّم المطلب إلى le juge cantonal مباشرة."])
    assert a["essai_4"]["texte_ar"] == "يُقدّم المطلب إلى le juge cantonal مباشرة."


def test_note_ne_deborde_pas_sur_la_page_suivante(m: ModuleType) -> None:
    """Fin de page dans une note : la suite de l'article, page suivante, reste à l'article."""
    page1 = "Art. 5 : Début de l'article\n______\n(1) Modifié par la loi n° 0 du 1er janvier 2000"
    page2 = "et la suite de l'article cinq.\nArt. 6 : Autre."
    articles = {x.numero: m._nettoyer(x.lignes) for x in m.decouper([page1, page2], fin=None)}
    assert articles["5"] == "Début de l'article et la suite de l'article cinq."


def test_note_etoile_hors_du_texte(m: ModuleType) -> None:
    """Cas réel du CSP (art. 116 et 119) : une note « * » au milieu d'une page ne va pas
    dans l'article suivant ; elle va à l'article qui porte l'appel « * »."""
    page = (
        "Art. 116 : L'héritier dont le degré* est le plus proche.\n"
        "Art. 119 : L'agnate est toute femme.\n"
        "______\n"
        "*L'article 116, version arabe, parle de classe.\n"
        "La fille est agnatisée par son frère.\n"
    )
    d = m.decouper_detail([page], "fr", None)
    textes = {a.numero: m._nettoyer(a.lignes) for a in d.articles}
    assert textes["119"] == "L'agnate est toute femme. La fille est agnatisée par son frère."
    assert [n.texte for n in d.rattachements[0]] == [
        "*L'article 116, version arabe, parle de classe."
    ]


# ------------------------------------------------------------------------------ pages


def test_ordre_de_lecture_douteux_detecte(m: ModuleType) -> None:
    logique = "الفصل 2 : لكلّ طرف الحقّ في الإعلام."
    visuel = "(.1)  : لكلّ طرف الحقّ في الإعلام2 الفصل"  # vrai résultat pypdf (fixture Edge)
    assert m.ordre_douteux(logique) == []
    assert m.ordre_douteux(visuel)
    assert m.ordre_douteux(" يوما؟ نعم.15  : تحسب الآجال بـ٣الفصل")  # page 3 de la fixture
    # Lignes normales qui finissent par « الفصل » : pas d'alerte.
    assert m.ordre_douteux("حسب ما ورد في هذا الفصل") == []
    assert m.ordre_douteux("تطبق أحكام الفقرة 2 المنصوص عليها بالفصل") == []
    assert m.analyser_page(1, visuel + "\n" + logique * 3).etat == "ordre_douteux"


def test_formes_de_presentation_ramenees(m: ModuleType) -> None:
    page = m.analyser_page(1, "ﻟﻛلّ طرف اﻟﺣﻖّ " * 5)
    assert page.texte.startswith("لكلّ طرف الحقّ")
    assert page.formes_corrigees > 0
    assert page.etat == "texte"


def test_pages_vides_illisibles_et_bidi(m: ModuleType) -> None:
    assert m.analyser_page(1, " \n ").etat == "vide"
    assert m.analyser_page(1, "\ue001\ue002\ue003\ue004" * 20).etat == "illisible"
    ligne = "\u200fالفصل 2 : نصّ تجريبي طويل بما يكفي ليكون صفحة حقيقية من نص تجريبي\u200e"
    p = m.analyser_page(1, ligne)
    assert p.marques_bidi == 2 and "‏" not in p.texte and p.etat == "texte"


def test_vrai_pdf_arabe_extrait_en_ordre_visuel_est_refuse(m: ModuleType, tmp_path: Path) -> None:
    """ar_texte.pdf (imprimé par Edge) : pypdf rend les lignes avec chiffres en ordre visuel.
    L'import doit échouer, sans rien écrire, au lieu de produire des articles faux."""
    sortie = tmp_path / "essai.yaml"
    profil = m.Profil("essai", "Texte d'essai", "fixture", None, "2026-01-01")
    r = m.importer(
        FIXTURES / "ar_texte.pdf", sortie, langue="ar", profil=profil, appliquer=True,
        dossier_rapports=tmp_path, fin=None, aujourd_hui=JOUR,
    )  # fmt: skip
    assert r.pages == 3 and r.pages_sans_texte == [2]
    assert r.pages_ordre_douteux == [1, 3] and r.formes_corrigees > 0
    assert any("ordre de lecture" in e for e in r.erreurs)
    assert not sortie.exists()
    assert (tmp_path / f"essai_ar_{r.sha256[:8]}.rapport.md").is_file()


def test_pdf_scanne_sans_ocr_refuse(m: ModuleType, tmp_path: Path) -> None:
    sortie = tmp_path / "essai.yaml"
    profil = m.Profil("essai", "Texte d'essai", "fixture", None, "2026-01-01")
    r = m.importer(
        FIXTURES / "ar_scan.pdf", sortie, langue="ar", profil=profil, appliquer=True,
        dossier_rapports=tmp_path, fin=None, aujourd_hui=JOUR,
    )  # fmt: skip
    assert any("--ocr" in e for e in r.erreurs)
    assert not sortie.exists()


# ------------------------------------------------------------------------------ OCR


def test_ocr_absent_message_clair(m: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(m, "trouver_tesseract", lambda: None)
    with pytest.raises(m.OcrIndisponible, match="Tesseract introuvable"):
        m.Ocr()


@pytest.mark.skipif(not shutil.which("tesseract"), reason="Tesseract non installé")
def test_ocr_langue_absente(m: ModuleType) -> None:
    with pytest.raises(m.OcrIndisponible, match="langue"):
        m.Ocr("zzz")


@pytest.mark.skipif(not shutil.which("tesseract"), reason="Tesseract non installé")
def test_ocr_page_scannee_lue_et_signalee(m: ModuleType, tmp_path: Path) -> None:
    sortie = tmp_path / "essai.yaml"
    profil = m.Profil("essai", "Texte d'essai", "fixture", None, "2026-01-01")
    r = m.importer(
        FIXTURES / "ar_scan.pdf", sortie, langue="ar", profil=profil, ocr=m.Ocr("ara+fra"),
        appliquer=True, dossier_rapports=tmp_path, fin=None, aujourd_hui=JOUR,
    )  # fmt: skip
    assert r.erreurs == [] and r.pages_ocr == [1]
    donnees = yaml.safe_load(sortie.read_text(encoding="utf-8"))
    articles = {a["numero"]: a for a in donnees["articles"]}
    assert {"7", "8"} <= set(articles)
    assert all(a["ocr"] is True and a["a_valider"] is True for a in articles.values())
    assert all("lu par OCR" in x for x in r.a_revoir)
    TexteDeLoi(**donnees)  # le YAML produit est valide


@pytest.mark.skipif(not shutil.which("tesseract"), reason="Tesseract non installé")
def test_ocr_en_echec_jamais_un_import_reussi(m: ModuleType, tmp_path: Path) -> None:
    """Pages vectorielles en ordre douteux : sans rendu (pypdfium2) l'OCR échoue -> erreur."""
    if m.ocr_rendu_possible():
        pytest.skip("pypdfium2 installé : le rendu est possible")
    sortie = tmp_path / "essai.yaml"
    profil = m.Profil("essai", "Texte d'essai", "fixture", None, "2026-01-01")
    r = m.importer(
        FIXTURES / "ar_texte.pdf", sortie, langue="ar", profil=profil, ocr=m.Ocr("ara+fra"),
        appliquer=True, dossier_rapports=tmp_path, fin=None, aujourd_hui=JOUR,
    )  # fmt: skip
    assert any("OCR en échec" in e and "pypdfium2" in e for e in r.erreurs)
    assert 2 not in [int(e.split()[1]) for e in r.erreurs if e.startswith("page ")]  # blanche
    assert not sortie.exists()


# ------------------------------------------------------------------------------ contrôles


def test_frontieres_suspectes_signalees(m: ModuleType) -> None:
    texte = (
        "Art. 1 : Premier.\n"
        "Art. 3 : Troisième, puis un en-tête collé Art. 4 : fusionné.\n"
        "Art. 2 : Hors d'ordre.\n"
        "Art. 2 : Autre texte pour le même numéro.\n"
    )
    d = m.decouper_detail([texte], "fr", None)
    rapport = m.Rapport()
    m._controler(d, rapport, "csp")
    revoir = " | ".join(rapport.a_revoir)
    assert "csp_3 : un en-tête d'article dans le texte" in revoir
    assert "csp_2 : numéro 2 après 3" in revoir
    assert "csp_2 : deux textes différents" in revoir


# ------------------------------------------------------------------------------ fusion


def _doc(*articles: dict[str, Any], a_jour_au: str = "2026-01-01") -> dict[str, Any]:
    return {"id": "essai", "texte": "T", "source": "s", "a_jour_au": a_jour_au,
            "articles": list(articles)}  # fmt: skip


def _art(ident: str, texte: str, **extra: Any) -> dict[str, Any]:
    return {
        "id": ident,
        "reference": f"T, article {ident[-1]}",
        "texte_fr": texte,
        "valideur": "À VALIDER",
        "version": "2026-01-01",
        "a_valider": True,
        **extra,
    }


def test_fusion_ne_touche_jamais_un_article_valide(m: ModuleType) -> None:
    valide = _art(
        "essai_1", "Texte relu.", a_valider=False, valideur="Me X",
        statut_validation="valide", derniere_verification="2026-01-02",
    )  # fmt: skip
    f = m.fusionner(_doc(valide), _doc(_art("essai_1", "Texte importé différent.")), "fr")
    assert f.donnees["articles"][0]["texte_fr"] == "Texte relu."
    assert f.differences["conflits_valides"] == ["essai_1"]
    assert f.archives == []


def test_fusion_remplace_le_non_relu_et_archive_lancien(m: ModuleType) -> None:
    ancien = _art("essai_1", "Ancien.", expressions=["مثال"])
    f = m.fusionner(
        _doc(ancien, _art("essai_2", "Garde.")), _doc(_art("essai_1", "Nouveau.")), "fr"
    )
    art = f.donnees["articles"][0]
    assert art["texte_fr"] == "Nouveau." and art["expressions"] == ["مثال"]
    assert f.archives == [{"id": "essai_1", "champ": "texte_fr", "texte": "Ancien.",
                           "version": "2026-01-01"}]  # fmt: skip
    assert f.differences["absents"] == ["essai_2"]  # gardé, jamais supprimé
    assert [a["id"] for a in f.donnees["articles"]] == ["essai_1", "essai_2"]


def test_fusion_texte_identique_complete_seulement(m: ModuleType) -> None:
    f = m.fusionner(_doc(_art("essai_1", "Même.")), _doc(_art("essai_1", "Même.", pages=[3])), "fr")
    assert f.donnees["articles"][0]["pages"] == [3]
    assert f.differences["identiques"] == ["essai_1"]


def test_fusion_arabe_complete_le_francais_de_meme_version(m: ModuleType) -> None:
    arabe = _art("essai_1", "x")
    del arabe["texte_fr"]
    arabe["texte_ar"] = "نصّ."
    f = m.fusionner(_doc(_art("essai_1", "Texte.")), _doc(arabe), "ar")
    art = f.donnees["articles"][0]
    assert art["texte_fr"] == "Texte." and art["texte_ar"] == "نصّ."
    assert f.differences["completes"] == ["essai_1"]


def test_fusion_refuse_deux_versions(m: ModuleType) -> None:
    f = m.fusionner(_doc(a_jour_au="1993-07-12"), _doc(a_jour_au="2024-01-01"), "ar")
    assert any("version différente" in e for e in f.erreurs)


def test_essai_par_defaut_et_import_en_double(m: ModuleType, tmp_path: Path) -> None:
    """Sans --appliquer rien n'est écrit ; un second import du même fichier est signalé."""
    sortie = tmp_path / "content" / "articles" / "essai.yaml"
    profil = m.Profil("essai", "Texte d'essai", "fixture", None, "2026-01-01")
    pdf = FIXTURES / "ar_scan.pdf"
    if not shutil.which("tesseract"):
        pytest.skip("Tesseract non installé")
    kw = {"langue": "ar", "profil": profil, "ocr": m.Ocr("ara+fra"),
          "dossier_rapports": tmp_path / "r", "fin": None, "aujourd_hui": JOUR}  # fmt: skip
    m.importer(pdf, sortie, **kw)
    assert not sortie.exists()
    m.importer(pdf, sortie, appliquer=True, **kw)
    assert sortie.is_file()
    r = m.importer(pdf, sortie, appliquer=True, **kw)
    assert r.deja_importe and r.differences["ajoutes"] == []
    donnees = yaml.safe_load(sortie.read_text(encoding="utf-8"))
    assert len(donnees["imports"]) == 1  # pas de doublon de trace
