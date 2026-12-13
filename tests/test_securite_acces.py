"""Frontière d'autorisation de l'appel : FAILLES CONNUES, démontrées (docs/SECURITE.md).

Ces tests affirment la propriété SÛRE attendue et sont marqués ``xfail(strict=True)`` : ils
échouent aujourd'hui (la faille existe). Quand la faille sera corrigée, ils passeront et
``strict`` fera échouer la suite : il faudra alors retirer le marqueur. Un numéro de
téléphone n'est PAS une preuve d'identité.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from mcp_servers.dossier.service import DossierService
from sawti.voice.appel import routeur
from tests.test_voix import FausseConversation, jusqua, services

FAILLE_URL = (
    "FAILLE CONNUE (docs/SECURITE.md §1) : /ws/call prend le numéro dans l'URL, sans preuve"
)


class RepondeurEspion:
    """Note le numéro avec lequel la passerelle ouvre le dossier."""

    def __init__(self) -> None:
        self.numeros: list[str] = []

    async def ouvrir(self, telephone: str, canal: str) -> Any:
        self.numeros.append(telephone)
        return FausseConversation()


@pytest.mark.xfail(strict=True, reason=FAILLE_URL)
def test_un_numero_dans_lurl_ne_suffit_pas_a_ouvrir_un_dossier() -> None:
    espion = RepondeurEspion()
    sv = services(FausseConversation())
    sv.repondeur = espion
    app = FastAPI()
    app.include_router(routeur)
    app.state.voix = sv
    numero_dautrui = "+216 98 765 432"
    url = f"/ws/call?telephone={quote(numero_dautrui)}"
    with TestClient(app) as client, client.websocket_connect(url) as ws:
        jusqua(ws, "etat", "parle")  # la session est ouverte avant cet état
        ws.send_json({"type": "raccrocher"})
    # Propriété sûre : sans preuve (fournisseur téléphonique signé, code…), jamais ce numéro.
    assert numero_dautrui not in espion.numeros


@pytest.mark.xfail(strict=True, reason=FAILLE_URL)
def test_un_second_appelant_ne_lit_pas_la_situation_dune_autre(dossier: DossierService) -> None:
    """Niveau dossier : deux sessions ouvertes avec le même numéro voient la même situation.
    C'est voulu pour la même femme (elle rappelle) ; c'est une faille dès que le numéro ne
    vient pas d'une source de confiance."""
    elle = dossier.ouvrir_session("+216 20 555 001", canal="web")
    dossier.enregistrer_situation(elle, "statut_marital", "divorcee")
    intrus = dossier.ouvrir_session("+216 20 555 001", canal="web")
    assert dossier.lire_situation(intrus).situation == {}
