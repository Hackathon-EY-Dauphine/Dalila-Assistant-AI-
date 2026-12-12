"""Vérificateur : testé sans LLM, sur des réponses écrites à la main."""

from typing import Any

import pytest

from mcp_servers.droits.service import DroitsService
from mcp_servers.rules import Catalogue
from sawti.agent.schemas import ReponseAgent
from sawti.agent.verifier import Verificateur, nombres


@pytest.fixture
def verif(catalogue: Catalogue) -> Verificateur:
    return Verificateur(catalogue)


def _rep(fr: str, darija: str, type: str = "question") -> ReponseAgent:
    return ReponseAgent(compris_fr="...", reponse_fr=fr, reponse_darija=darija, type=type)  # type: ignore[arg-type]


@pytest.fixture
def resultats(catalogue: Catalogue) -> list[Any]:
    situation = {
        "statut_marital": "divorcee",
        "nb_enfants": 2,
        "jugement_pension": True,
        "pension_payee": False,
    }
    return [DroitsService(catalogue).chercher_droits(situation).model_dump(mode="json")]


def test_reponse_correcte_acceptee(verif: Verificateur, resultats: list[Any]) -> None:
    r = _rep(
        "Il existe un fonds de garantie de la pension alimentaire. Tu veux savoir où aller ?",
        "فما صندوق ضمان النفقة وجراية الطلاق. تحب تعرف وين تمشي؟",
    )
    assert verif.verifier(r, resultats).accepte


def test_confirmation_avec_ses_propres_nombres(verif: Verificateur) -> None:
    r = _rep(
        "Il ne paie plus depuis 8 mois, c'est bien ça ?",
        "ما عادش يخلّص من 8 شهور، صحيح؟",
        "confirmation",
    )
    propos = ["راجلي ما خلصش من 8 شهور"]
    assert verif.verifier(r, [], propos).accepte
    v = verif.verifier(r, [], [])
    assert not v.accepte
    assert any("« 8 »" in m for m in v.motifs)


def test_montant_invente_bloque(verif: Verificateur, resultats: list[Any]) -> None:
    r = _rep(
        "Le fonds de garantie te versera 300 dinars par mois.",
        "صندوق ضمان النفقة وجراية الطلاق باش يعطيك ٣٠٠ دينار في الشهر.",
        "information",
    )
    v = verif.verifier(r, resultats)
    assert not v.accepte
    assert any("« 300 »" in m for m in v.motifs)  # chiffres arabes ٣٠٠ reconnus


def test_droit_non_renvoye_par_un_outil_bloque(verif: Verificateur) -> None:
    r = _rep(
        "Tu as droit à l'aide judiciaire.",
        "عندك الحق في الإعانة العدلية.",
        "information",
    )
    v = verif.verifier(r, [])
    assert not v.accepte
    assert any("aide_judiciaire" in m for m in v.motifs)


def test_promesse_bloquee(verif: Verificateur, resultats: list[Any]) -> None:
    r = _rep(
        "C'est sûr, tu vas obtenir le fonds de garantie de la pension alimentaire.",
        "مضمون، باش تاخذ صندوق ضمان النفقة وجراية الطلاق.",
        "information",
    )
    v = verif.verifier(r, resultats)
    assert not v.accepte
    assert sum("promesse" in m for m in v.motifs) >= 2


def test_une_seule_question(verif: Verificateur) -> None:
    r = _rep("Tu es divorcée ? Tu as des enfants ?", "انتي مطلقة؟ عندك صغار؟")
    v = verif.verifier(r, [])
    assert any("questions" in m for m in v.motifs)


def test_trop_long(catalogue: Catalogue) -> None:
    r = _rep("Bonjour.", "أهلا " * 50)
    v = Verificateur(catalogue, max_caracteres=100).verifier(r, [])
    assert any("trop longue" in m for m in v.motifs)


def test_darija_lettres_latines_et_mots_francais(verif: Verificateur) -> None:
    r = _rep("Apporte ton dossier.", "جيب الدوسي متاعك ok")
    v = verif.verifier(r, [])
    assert any("lettres latines" in m for m in v.motifs)
    assert any("دوسي" in m for m in v.motifs)


def test_terme_du_glossaire_impose(verif: Verificateur) -> None:
    r = _rep("Il faut un jugement.", "لازم ورقة من القاضي.")
    v = verif.verifier(r, [])
    assert any("حكم" in m for m in v.motifs)
    ok = _rep("Il faut un jugement.", "لازم يكون فما حكم.")
    assert verif.verifier(ok, []).accepte


def test_identifiants_des_outils_ne_valident_pas_un_nombre(verif: Verificateur) -> None:
    resultats = [{"rappel_id": "4f3c-12", "date": "2026-12-13"}]
    r = _rep("Je t'appelle le 13.", "نكلمك نهار 13.", "information")
    assert verif.verifier(r, resultats).accepte
    r2 = _rep("Je t'appelle dans 4 jours.", "نكلمك بعد 4 أيام.", "information")
    assert not verif.verifier(r2, resultats).accepte  # « 4 » ne vient que d'un identifiant


def test_nombres() -> None:
    assert nombres("٣٠٠ دينار و 8 شهور") == {"300", "8"}
    assert nombres("1,5 et 007") == {"1.5", "7"}


def test_droit_non_eligible_ne_peut_pas_etre_cite(
    verif: Verificateur, catalogue: Catalogue
) -> None:
    res = [
        DroitsService(catalogue).chercher_droits({"revenus_faibles": False}).model_dump(mode="json")
    ]
    r = _rep("Tu peux demander Amen social.", "تنجم تطلب الأمان الاجتماعي.", "information")
    v = verif.verifier(r, res)
    assert any("non éligible" in m for m in v.motifs)
    # Un statut plus récent l'emporte.
    res.append(
        DroitsService(catalogue).chercher_droits({"revenus_faibles": True}).model_dump(mode="json")
    )
    assert verif.verifier(r, res).accepte
