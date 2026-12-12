"""mcp-recherche : liste blanche, aucune donnée personnelle, index local, sans réseau."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import httpx
import pytest
from mcp.client.client import Client

from mcp_servers.common import Refus
from mcp_servers.recherche.index import Index, Moteur, Passage, decouper
from mcp_servers.recherche.indexeur import construire_index, extraire
from mcp_servers.recherche.server import creer_serveur
from mcp_servers.recherche.service import RechercheService, donnee_personnelle
from mcp_servers.rules import Catalogue
from mcp_servers.rules.models import SiteOfficiel

SOCIAL = SiteOfficiel(domaine="social.gov.tn", nom="Ministère des Affaires sociales")


def passage(
    texte: str, url: str = "https://www.social.gov.tn/a", domaine: str = "social.gov.tn"
) -> Passage:
    return Passage(url=url, domaine=domaine, nom_site="Ministère", titre="Page", texte=texte)


def ecrire_index(chemin: Path, passages: list[Passage]) -> Path:
    chemin.write_text(
        Index(
            cree_le=dt.datetime(2026, 12, 12, tzinfo=dt.UTC), passages=passages
        ).model_dump_json(),
        encoding="utf-8",
    )
    return chemin


@pytest.fixture
def service(tmp_path: Path, catalogue: Catalogue) -> RechercheService:
    chemin = ecrire_index(
        tmp_path / "index.json",
        [
            passage(
                "Les familles nécessiteuses reçoivent une carte de soins gratuits.",
                "https://www.social.gov.tn/soins",
            ),
            passage(
                "Le logement social est attribué par les services régionaux.",
                "https://www.social.gov.tn/logement",
            ),
            passage("الأمان الاجتماعي برنامج للعائلات المعوزة", "https://www.social.gov.tn/ar"),
            # Passage d'un site HORS liste blanche (index altéré) : jamais servi.
            passage(
                "Carte de soins gratuits, avis d'un blog.",
                "https://blog.example.com/x",
                "example.com",
            ),
        ],
    )
    return RechercheService(catalogue, chemin)


def test_trouve_avec_avertissement(service: RechercheService) -> None:
    r = service.chercher_sources_officielles("carte de soins gratuits")
    assert r.statut == "trouve" and r.source_non_validee
    assert [s.url for s in r.sources] == ["https://www.social.gov.tn/soins"]
    assert "pas encore" in r.avertissement.fr
    assert r.index_du == dt.date(2026, 12, 12)


def test_arabe_sans_article(service: RechercheService) -> None:
    r = service.chercher_sources_officielles("أمان اجتماعي العائلات")
    assert [s.url for s in r.sources] == ["https://www.social.gov.tn/ar"]


def test_rien_trouve(service: RechercheService) -> None:
    r = service.chercher_sources_officielles("permis de conduire international")
    assert r.statut == "rien" and r.sources == [] and not r.source_non_validee


@pytest.mark.parametrize(
    "question",
    [
        "mon numéro est 22 333 444",
        "écris à fatma@exemple.tn",
        "appelle le +216 71",
        "رقمي ٢٢٣٣٣٤٤٤",
    ],
)
def test_donnees_personnelles_refusees(service: RechercheService, question: str) -> None:
    assert donnee_personnelle(question)
    with pytest.raises(Refus, match="donnée personnelle"):
        service.chercher_sources_officielles(question)


def test_dates_et_petits_nombres_acceptes() -> None:
    assert donnee_personnelle("loi 2004-63 article 12") is None


def test_question_vide_ou_trop_longue(service: RechercheService) -> None:
    for q in ("  ", "x" * 301):
        with pytest.raises(Refus):
            service.chercher_sources_officielles(q)


def test_index_absent(tmp_path: Path, catalogue: Catalogue) -> None:
    with pytest.raises(Refus, match="indexer_sources"):
        RechercheService(catalogue, tmp_path / "absent.json").chercher_sources_officielles("x y")


def test_decouper_et_moteur() -> None:
    texte = " ".join(f"Phrase numéro {i} sur les aides." for i in range(60))
    morceaux = decouper(texte, taille=200)
    assert len(morceaux) > 3 and all(len(m) <= 400 for m in morceaux)
    moteur = Moteur(Index(cree_le=dt.datetime.now(dt.UTC), passages=[passage(m) for m in morceaux]))
    assert len(moteur.chercher("aides phrase")) == 1  # un passage par page


def test_extraire_html() -> None:
    titre, texte, liens = extraire(
        "<html><head><title> Aides </title><script>var x=1;</script></head><body>"
        "<nav>menu</nav><p>Carte de soins</p><a href='/b'>lien</a></body></html>"
    )
    assert titre == "Aides" and "Carte de soins" in texte
    assert "var x" not in texte and "menu" not in texte and liens == ["/b"]


@pytest.mark.anyio
async def test_indexeur_reste_dans_la_liste_blanche() -> None:
    demandes: list[str] = []

    def repondre(req: httpx.Request) -> httpx.Response:
        demandes.append(str(req.url))
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /prive")
        page = (
            "<html><title>Accueil</title><body><p>"
            + "Programme d'aide aux familles nécessiteuses. " * 4
            + "</p><a href='/aides'>a</a><a href='/prive/x'>p</a>"
            "<a href='https://blog.example.com/'>ext</a><a href='/doc.pdf'>pdf</a></body></html>"
        )
        return httpx.Response(200, text=page, headers={"content-type": "text/html"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(repondre))
    index, rapport = await construire_index([SOCIAL], pause_s=0, client=client)
    assert all("social.gov.tn" in u for u in demandes)
    assert not any("/prive" in u or u.endswith(".pdf") for u in demandes)
    assert rapport.pages["social.gov.tn"] == 2  # accueil + /aides
    assert {p.domaine for p in index.passages} == {"social.gov.tn"}


@pytest.mark.anyio
async def test_outil_mcp(service: RechercheService) -> None:
    async with Client(creer_serveur(service)) as c:
        ok = await c.call_tool("chercher_sources_officielles", {"question": "logement social"})
        assert not ok.is_error and ok.structured_content["statut"] == "trouve"
        refus = await c.call_tool("chercher_sources_officielles", {"question": "tél 98 765 432"})
        assert refus.is_error and "donnée personnelle" in refus.content[0].text  # type: ignore[union-attr]
