"""Normalisation de RECHERCHE (mcp_servers/rules/texte.py) : jamais appliquée au texte stocké."""

from __future__ import annotations

from mcp_servers.rules import charger_catalogue
from mcp_servers.rules.texte import forme_de_recherche, jetons, normaliser


def test_variantes_dalef_et_lettres() -> None:
    assert normaliser("أحكام إجراء آجال ٱلفصل") == "احكام اجراء اجال الفصل"
    assert normaliser("مدرسة على") == "مدرسه علي"  # ta marbuta, alef maqsura
    assert normaliser("کتاب یوم") == "كتاب يوم"  # kaf et ya persans


def test_voyelles_et_tatweel_retires() -> None:
    assert normaliser("الحَقُّ") == "الحق"
    assert normaliser("بـــاش") == "باش"


def test_glyphes_de_presentation_et_marques_invisibles() -> None:
    assert normaliser("ﻟﻛلّ اﻟﺣﻖّ") == "لكل الحق"
    assert normaliser("‏الفصل‎﻿") == "الفصل"


def test_chiffres_et_ponctuation_arabes() -> None:
    assert jetons("الفصل ٥٦، ثم ۱۲؛ علاش؟") == ["الفصل", "56", "ثم", "12", "علاش"]


def test_negation_et_mots_courts_gardes() -> None:
    """Rien qui change le sens : « لا » et « ما » restent des jetons."""
    assert jetons("لا ما") == ["لا", "ما"]


def test_francais_dans_la_darija() -> None:
    assert jetons("Il faut le jugement متاع المحكمة") == [
        "il", "faut", "le", "jugement", "متاع", "المحكمه",
    ]  # fmt: skip


def test_forme_de_recherche_derivee() -> None:
    original = "الحقُّ في النفقة"
    assert forme_de_recherche(original) == "الحق في النفقه"
    assert original == "الحقُّ في النفقة"


def test_texte_stocke_jamais_normalise() -> None:
    """Le catalogue charge les articles tels qu'écrits (accents, apostrophes typographiques)."""
    textes = [a.texte_fr or "" for t in charger_catalogue().textes_de_loi for a in t.articles]
    assert any("é" in t for t in textes)
    assert any("’" in t for t in textes)
