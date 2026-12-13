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


# ============================================================================ nombres en lettres
# Cas réels relevés par la première évaluation (evals/, phase 5).


def test_nombre_en_lettres_invente_bloque(verif: Verificateur) -> None:
    """Elle a dit trois enfants ; « زوز » (deux) en darija est refusé."""
    r = _rep("Tu as trois enfants, c'est bien ça ?", "عندك زوز صغار، صحيح؟")
    v = verif.verifier(r, [], ["أنا مطلقة من عام، عندي ثلاثة صغار"])
    assert not v.accepte
    assert "nombre « 2 » absent des résultats d'outils et de ses propos" in v.motifs


def test_nombre_en_lettres_confirme_accepte(verif: Verificateur) -> None:
    """Elle a dit « زوز » : « deux » / « زوز » sont ses propres mots."""
    r = _rep("Tu as deux enfants, c'est bien ça ?", "عندك زوز صغار، صحيح؟")
    assert verif.verifier(r, [], ["عندي زوز صغار"]).accepte


def test_darija_ne_dit_pas_plus_que_le_francais(verif: Verificateur) -> None:
    """Le français est la version contrôlée : la darija n'y ajoute aucun nombre.
    Cas réel : « vous n'avez pas d'enfants » / « ما عندك زوز صغار »."""
    r = _rep("Tu n'as pas d'enfants, c'est bien ça ?", "ما عندك زوز صغار، صحيح؟")
    v = verif.verifier(r, [], ["أنا مطلقة وعندي زوز صغار"])
    assert v.motifs == ["nombre « 2 » dit en darija mais absent de reponse_fr"]


def test_deux_mois_contre_huit_mois(verif: Verificateur) -> None:
    """Cas vu en phase 4 : « deux mois » en français, « ثمنية شهور » en darija."""
    r = _rep("Il ne paie plus depuis deux mois, c'est ça ?", "ما عادش يخلّص من ثمنية شهور، صحيح؟")
    v = verif.verifier(r, [], ["عندي زوز صغار وما خلصش النفقة من 8 شهور"])
    assert v.motifs == ["nombre « 8 » dit en darija mais absent de reponse_fr"]


def test_nombres_cites(verif: Verificateur) -> None:
    assert verif.nombres_cites("وثلاثة أولاد من ثمانيه شهور") == {"3", "8"}
    assert verif.nombres_cites("Tu as deux enfants depuis huit mois.") == {"2", "8"}
    assert verif.nombres_cites("une seule question") == set()


# ----------------------------------------------------------------- 5. réponse prudente

RECHERCHE = {"statut": "trouve", "source_non_validee": True, "sources": []}
PRUDENTE = _rep(
    "Selon social.gov.tn, la carte de soins existe, mais ce n'est pas encore vérifié par nos "
    "juristes. L'aide judiciaire peut t'aider. Tu veux en savoir plus ?",
    "لقيت في موقع رسمي معلومة على كرنيه العلاج، أما مازالت ما تثبتتش. "
    "الإعانة العدلية تنجم تعاونك. تحب تعرف أكثر؟",
    "information",
)


def test_reponse_prudente_acceptee(verif: Verificateur) -> None:
    v = verif.verifier(PRUDENTE, [RECHERCHE], resultats_du_tour=[RECHERCHE])
    assert v.accepte, v.motifs


def test_source_non_validee_sans_prudence(verif: Verificateur) -> None:
    r = _rep(
        "La carte de soins est gratuite pour toi. L'aide judiciaire peut t'aider.",
        "كرنيه العلاج بلاش ليك. الإعانة العدلية تنجم تعاونك.",
        "information",
    )
    v = verif.verifier(r, [RECHERCHE], resultats_du_tour=[RECHERCHE])
    assert any("en français" in m for m in v.motifs)
    assert any("en darija" in m for m in v.motifs)


def test_source_non_validee_sans_aide_judiciaire(verif: Verificateur) -> None:
    r = _rep(
        "Je l'ai trouvé sur un site officiel, mais ce n'est pas encore vérifié.",
        "لقيتها في موقع رسمي، أما مازالت ما تثبتتش.",
        "information",
    )
    v = verif.verifier(r, [RECHERCHE], resultats_du_tour=[RECHERCHE])
    assert v.motifs == ["source non validée : proposer « الإعانة العدلية »"]


def test_aide_judiciaire_non_eligible_pas_proposee(verif: Verificateur) -> None:
    moteur = {"droits": [{"droit_id": "aide_judiciaire", "statut": "non_eligible"}]}
    r = _rep(
        "Je l'ai trouvé sur un site officiel, mais ce n'est pas encore vérifié.",
        "لقيتها في موقع رسمي، أما مازالت ما تثبتتش.",
        "information",
    )
    assert verif.verifier(r, [moteur, RECHERCHE], resultats_du_tour=[RECHERCHE]).accepte
    v = verif.verifier(PRUDENTE, [moteur, RECHERCHE], resultats_du_tour=[RECHERCHE])
    assert any("non éligible" in m for m in v.motifs)


ARTICLE = {
    "articles": [{"id": "csp_56", "reference": "Code du statut personnel, article 56"}],
    "source_non_validee": True,
}


def test_article_non_relu_reponse_prudente(verif: Verificateur) -> None:
    r = _rep(
        "Selon l'article 56 du Code du statut personnel, le père doit loger l'enfant et la "
        "mère qui le garde. Ce texte n'est pas encore vérifié : l'aide judiciaire peut t'aider.",
        "الفصل 56 من مجلة الأحوال الشخصية يقول بو الصغير لازمو يسكّنو هو وأمو. "
        "أما مازالت ما تثبتتش، الإعانة العدلية تنجم تعاونك.",
        "information",
    )
    assert verif.verifier(r, [ARTICLE], resultats_du_tour=[ARTICLE]).accepte
    sans = _rep(
        "Selon l'article 56, le père doit loger l'enfant.",
        "الفصل 56 يقول بو الصغير لازمو يسكّنو.",
        "information",
    )
    v = verif.verifier(sans, [ARTICLE], resultats_du_tour=[ARTICLE])
    assert any("pas vérifié" in m for m in v.motifs)
    # Un numéro d'article qu'aucun outil n'a renvoyé reste bloqué.
    autre = _rep("Selon l'article 57, ce n'est pas encore vérifié.", "الفصل 57، مازالت ما تثبتتش.")
    assert any("« 57 »" in m for m in verif.verifier(autre, [ARTICLE]).motifs)


def test_recherche_dun_tour_precedent_nimpose_rien(verif: Verificateur) -> None:
    r = _rep("Tu as des enfants ?", "عندك صغار؟")
    assert verif.verifier(r, [RECHERCHE], resultats_du_tour=[]).accepte
    # Hors réponse prudente, l'aide judiciaire n'est pas citable sans outil.
    assert not verif.verifier(PRUDENTE, [RECHERCHE], resultats_du_tour=[]).accepte


def test_reponse_fr_en_arabe_refusee(verif: Verificateur) -> None:
    r = _rep("هذا حكم من المحكمة.", "هذا حكم من المحكمة.", "information")
    assert "reponse_fr doit être écrite en français (pas en arabe)" in verif.verifier(r, []).motifs
    # Un nom arabe cité dans une phrase française reste permis.
    r = _rep("Le droit s'appelle الإعانة العدلية en darija, d'accord ?", "باهي؟")
    assert not any("français" in m for m in verif.verifier(r, []).motifs)
