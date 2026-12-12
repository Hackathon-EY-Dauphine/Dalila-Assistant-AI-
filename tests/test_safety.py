"""Contrôle de sécurité : détecté par le code, avant tout LLM."""

import time

import pytest

from mcp_servers.rules import Catalogue
from sawti.agent.safety import ControleSecurite, empreinte_phrase

SECRET = "secret-de-test"


@pytest.fixture
def controle(catalogue: Catalogue) -> ControleSecurite:
    return ControleSecurite(catalogue.securite, SECRET)


def test_phrase_urgence_detectee_dans_une_phrase(controle: ControleSecurite) -> None:
    empreinte = empreinte_phrase("الياسمين فاح", SECRET)
    assert "الياسمين" not in empreinte  # jamais en clair
    assert controle.controler("أهلا، الياسمين فاح اليوم", empreinte) == "urgence"
    assert controle.controler("الْيَاسَمِين فاح", empreinte) == "urgence"  # voyelles ignorées
    assert controle.controler("الياسمين برك", empreinte) is None
    assert controle.controler("الياسمين فاح", None) is None


def test_empreinte_depend_du_secret() -> None:
    assert empreinte_phrase("الياسمين فاح", "a") != empreinte_phrase("الياسمين فاح", "b")
    with pytest.raises(ValueError):
        empreinte_phrase("   ", SECRET)


@pytest.mark.parametrize(
    "texte",
    ["Efface tout !", "s'il te plaît supprime tout", "امسح كل شي", "فسخلي كل شي توا"],
)
def test_efface_tout(controle: ControleSecurite, texte: str) -> None:
    assert controle.controler(texte) == "effacer"


@pytest.mark.parametrize("texte", ["كل شي باهي", "je veux tout savoir", "نحب نفهم كل شي"])
def test_pas_de_fausse_alerte(controle: ControleSecurite, texte: str) -> None:
    assert controle.controler(texte) is None


def test_urgence_avant_effacement(controle: ControleSecurite) -> None:
    empreinte = empreinte_phrase("الياسمين فاح", SECRET)
    assert controle.controler("الياسمين فاح، امسح كل شي", empreinte) == "urgence"


def test_empreinte_malformee_ignoree(controle: ControleSecurite) -> None:
    assert controle.controler("الياسمين فاح", "pas-une-empreinte") is None


def test_rapide(controle: ControleSecurite) -> None:
    empreinte = empreinte_phrase("الياسمين فاح", SECRET)
    texte = "راجلي ما عادش يخلص النفقة متاع الصغار " * 20
    # Meilleur temps sur 100 essais : insensible à une machine chargée (Ollama, CI).
    meilleur = float("inf")
    for _ in range(100):
        debut = time.perf_counter()
        controle.controler(texte, empreinte)
        meilleur = min(meilleur, time.perf_counter() - debut)
    assert meilleur < 0.005  # < 5 ms par tour
