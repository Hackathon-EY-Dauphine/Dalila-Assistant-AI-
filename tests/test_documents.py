"""mcp-documents : dépôt des photos (format, métadonnées, purge), lecture contrôlée, urgence."""

from __future__ import annotations

import os
import time
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from mcp.client.client import Client

from mcp_servers.common import Refus
from mcp_servers.documents.images import DepotDocuments, format_image, sans_metadonnees
from mcp_servers.documents.server import creer_serveur
from mcp_servers.documents.service import DocumentsService
from mcp_servers.documents.vision import LectureImpossible, schema_lecture
from mcp_servers.rules import Catalogue
from mcp_servers.rules.models import TypeDocument
from tests.conftest import AUJOURD_HUI, RACINE

EXEMPLES = RACINE / "content" / "documents" / "exemples"
PNG_MINI = (
    b"\x89PNG\r\n\x1a\n"
    + b"\x00\x00\x00\x0dIHDR"
    + b"\x00" * 13
    + b"\x00\x00\x00\x00"
    + b"\x00\x00\x00\x08tEXtGPS:36.8"
    + b"\x00\x00\x00\x00"
    + b"\x00\x00\x00\x00IEND\xaeB`\x82"
)
JPEG_MINI = (
    b"\xff\xd8"
    + b"\xff\xe0\x00\x06JFIF"  # APP0 : gardé
    + b"\xff\xe1\x00\x0cExif\x00GPS!!"  # APP1 (EXIF) : retiré
    + b"\xff\xda\x00\x02DONNEES\xff\xd9"
)


class FauxLecteur:
    def __init__(self, lu: dict[str, Any] | Exception) -> None:
        self.lu = lu
        self.appels = 0

    async def lire(self, image: bytes, mime: str, types: Sequence[TypeDocument]) -> dict[str, Any]:
        self.appels += 1
        if isinstance(self.lu, Exception):
            raise self.lu
        return self.lu


@pytest.fixture
def depot(tmp_path: Path) -> DepotDocuments:
    return DepotDocuments(tmp_path / "docs")


def service(
    catalogue: Catalogue, depot: DepotDocuments, lu: dict[str, Any] | Exception
) -> DocumentsService:
    return DocumentsService(catalogue, depot, FauxLecteur(lu), aujourd_hui=lambda: AUJOURD_HUI)


# ----------------------------------------------------------------------------- dépôt


def test_formats() -> None:
    assert format_image(PNG_MINI) == "image/png"
    assert format_image(JPEG_MINI) == "image/jpeg"
    assert format_image(b"GIF89a....") is None
    assert format_image(b"%PDF-1.7") is None


def test_metadonnees_retirees() -> None:
    assert b"GPS" not in sans_metadonnees(PNG_MINI, "image/png")
    assert b"IEND" in sans_metadonnees(PNG_MINI, "image/png")
    propre = sans_metadonnees(JPEG_MINI, "image/jpeg")
    assert b"GPS" not in propre and b"JFIF" in propre and propre.endswith(b"DONNEES\xff\xd9")


def test_depot_aller_retour(depot: DepotDocuments) -> None:
    image_id = depot.deposer((EXEMPLES / "jugement_fictif.png").read_bytes())
    octets, mime = depot.lire(image_id)
    assert mime == "image/png" and octets.startswith(b"\x89PNG")
    with pytest.raises(Refus, match="format"):
        depot.deposer(b"pas une image")


@pytest.mark.parametrize("image_id", ["../../.env", "abc", "", "1234"])
def test_identifiant_invalide(depot: DepotDocuments, image_id: str) -> None:
    with pytest.raises(Refus, match="invalide"):
        depot.lire(image_id)


def test_purge(depot: DepotDocuments) -> None:
    image_id = depot.deposer(PNG_MINI)
    fichier = next(depot.dossier.iterdir())
    vieux = time.time() - 25 * 3600
    os.utime(fichier, (vieux, vieux))
    with pytest.raises(Refus, match="effacé"):
        depot.lire(image_id)
    assert not fichier.exists()


# ----------------------------------------------------------------------------- analyse


def test_schema_liste_fermee(catalogue: Catalogue) -> None:
    s = schema_lecture(catalogue.documents.types)
    assert s["properties"]["type_document"]["enum"][-1] == "autre"
    assert s["additionalProperties"] is False  # exigé par les schémas stricts


@pytest.mark.anyio
async def test_convocation_urgente(catalogue: Catalogue, depot: DepotDocuments) -> None:
    image_id = depot.deposer(PNG_MINI)
    lu = {
        "lisible": True,
        "type_document": "convocation_audience",
        "dates": [
            {"date": "2026-12-22", "role": "date_audience"},
            {"date": "2026-12-05", "role": "date_courrier"},
            {"date": "22/12/2026", "role": "date_audience"},  # illisible : ignorée
        ],
        "resume": "Convocation de Mme Meriem A.",  # champ libre : jamais renvoyé
    }
    r = await service(catalogue, depot, lu).analyser_document(image_id)
    assert r.type_document == "convocation_audience" and r.urgent
    assert r.raison_urgence and "10 jour" in r.raison_urgence
    assert [(d.date.isoformat(), d.jours_restants) for d in r.dates] == [
        ("2026-12-05", -7),
        ("2026-12-22", 10),
    ]
    assert [d.droit_id for d in r.droits_lies] == ["aide_judiciaire"]
    assert "Meriem" not in r.model_dump_json()


@pytest.mark.anyio
async def test_jugement_non_urgent_et_roles_controles(
    catalogue: Catalogue, depot: DepotDocuments
) -> None:
    lu = {
        "lisible": True,
        "type_document": "jugement_pension",
        "dates": [{"date": "2026-10-02", "role": "date_audience"}],  # rôle hors type -> autre
    }
    r = await service(catalogue, depot, lu).analyser_document(depot.deposer(PNG_MINI))
    assert not r.urgent and r.dates[0].role == "autre"
    assert r.explication.darija.startswith("هذا حكم")
    assert [d.droit_id for d in r.droits_lies] == ["fonds_garantie_pension"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "lu",
    [
        {"lisible": False, "type_document": "jugement_pension", "dates": []},
        {
            "lisible": True,
            "type_document": "autre",
            "dates": [{"date": "2026-12-20", "role": "autre"}],
        },
        {"lisible": True, "type_document": "facture_inventee", "dates": []},
    ],
)
async def test_document_non_reconnu(
    catalogue: Catalogue, depot: DepotDocuments, lu: dict[str, Any]
) -> None:
    r = await service(catalogue, depot, lu).analyser_document(depot.deposer(PNG_MINI))
    assert r.type_document == "inconnu" and r.dates == [] and not r.urgent
    assert r.explication.darija == catalogue.documents.inconnu.darija


@pytest.mark.anyio
async def test_lecture_impossible(catalogue: Catalogue, depot: DepotDocuments) -> None:
    s = service(catalogue, depot, LectureImpossible("HTTP 429"))
    with pytest.raises(Refus, match="personne"):
        await s.analyser_document(depot.deposer(PNG_MINI))


@pytest.mark.anyio
async def test_outil_mcp(catalogue: Catalogue, depot: DepotDocuments) -> None:
    s = service(
        catalogue, depot, {"lisible": True, "type_document": "jugement_pension", "dates": []}
    )
    async with Client(creer_serveur(s)) as c:
        r = await c.call_tool("analyser_document", {"image_id": depot.deposer(PNG_MINI)})
        assert not r.is_error and r.structured_content["type_document"] == "jugement_pension"
        r = await c.call_tool("analyser_document", {"image_id": uuid.uuid4().hex})
        assert r.is_error and "introuvable" in r.content[0].text  # type: ignore[union-attr]


# ----------------------------------------------------------------------------- API


def test_route_depot(tmp_path: Path) -> None:
    from sawti.documents import depot as dependance
    from sawti.main import app

    app.dependency_overrides[dependance] = lambda: DepotDocuments(tmp_path)
    try:
        client = TestClient(app)
        r = client.post("/api/documents", content=PNG_MINI, headers={"content-type": "image/png"})
        assert r.status_code == 201 and len(r.json()["image_id"]) == 32
        assert client.post("/api/documents", content=b"%PDF-1.7").status_code == 415
    finally:
        app.dependency_overrides.clear()
