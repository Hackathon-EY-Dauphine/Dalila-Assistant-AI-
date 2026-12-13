"""Routes de l'application mobile des femmes (``web/appli/``).

Connexion volontairement simple (autonomie) et sûre (téléphone souvent partagé) :

- Le premier appel ne demande rien. Le serveur tire un identifiant d'appareil aléatoire
  (256 bits), l'envoie à l'application qui le garde sur SON téléphone.
- Pour garder son dossier, elle choisit un code à 4 chiffres (``POST /api/appli/code``).
  Seulement si le dossier n'a pas encore de code : on ne remplace jamais un code.
- Ensuite, rouvrir son dossier exige les deux : l'identifiant (ce téléphone) ET le code
  (ce qu'elle sait). Essais limités puis blocage, comme ``/api/me/dossier``.
- Reprendre un appel : le code donne un ticket à usage unique, valable une minute, passé
  au WebSocket (``/ws/call?ticket=…``). Le code ne passe jamais dans une URL.

Rien n'identifie la personne : ni numéro, ni nom. Code oublié : elle repart d'un dossier
neuf (l'ancien est purgé avec les dossiers inactifs). Données FICTIVES pour la démo.
"""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
import threading
import time
from collections.abc import Callable
from functools import lru_cache
from typing import Annotated, Any

import yaml
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel

from mcp_servers.common import Refus
from mcp_servers.dossier.service import (
    CodeBloque,
    CodeRefuse,
    DossierEfface,
    DossierLu,
    DossierService,
)
from mcp_servers.rules import charger_catalogue
from mcp_servers.rules.loader import dossier_content_par_defaut
from sawti.dossier.crypto import PREFIXE_APPAREIL
from sawti.dossier.routes import service_dossier

routeur = APIRouter(prefix="/api/appli", tags=["appli"])
log = logging.getLogger("sawti.appli")

_JETON = re.compile(r"[A-Za-z0-9_-]{40,64}")
TICKET_DUREE_S = 60


def nouvel_appareil() -> str:
    """Identifiant d'appareil tiré par le serveur (jamais choisi par le client)."""
    return secrets.token_urlsafe(32)


def cle_appareil(appareil: str) -> str:
    """Identifiant -> clé du dossier (même rôle qu'un numéro de téléphone)."""
    if not _JETON.fullmatch(appareil):
        raise HTTPException(401, "code ou appareil incorrect")
    return PREFIXE_APPAREIL + appareil


class Tickets:
    """Tickets d'appel à usage unique, en mémoire (API et appel dans le même processus)."""

    def __init__(self, duree_s: float = TICKET_DUREE_S) -> None:
        self._duree = duree_s
        self._tickets: dict[str, tuple[str, float]] = {}
        self._verrou = threading.Lock()

    def emettre(self, cle: str) -> str:
        ticket = secrets.token_urlsafe(24)
        with self._verrou:
            maintenant = time.monotonic()
            self._tickets = {t: v for t, v in self._tickets.items() if v[1] > maintenant}
            self._tickets[ticket] = (cle, maintenant + self._duree)
        return ticket

    def prendre(self, ticket: str) -> str | None:
        with self._verrou:
            v = self._tickets.pop(ticket, None)
        return v[0] if v is not None and v[1] > time.monotonic() else None


tickets = Tickets()


# ----------------------------------------------------------------------------- textes


class Urgence(BaseModel):
    numero: str
    libelle_darija: str


class TextesAppli(BaseModel):
    urgence: Urgence
    droits: dict[str, str]  # id -> nom en darija


@lru_cache
def _textes() -> TextesAppli:
    c = charger_catalogue()
    return TextesAppli(
        urgence=Urgence(numero=c.urgence.numero, libelle_darija=c.urgence.libelle_darija),
        droits={i: f.nom_darija for i, f in c.fiches.items()},
    )


@routeur.get("/textes", response_model=TextesAppli)
def textes() -> TextesAppli:
    """Ce que l'application affiche et qui vient de ``content/`` (rien de personnel)."""
    return _textes()


# ----------------------------------------------------------------------------- voix

_CLE_VOIX = re.compile(r"[a-z_]{1,40}")


@lru_cache
def phrases_voix() -> dict[str, str]:
    """Liste FERMÉE des phrases lues par l'application (content/appli_voix.yaml)."""
    chemin = dossier_content_par_defaut() / "appli_voix.yaml"
    brut = yaml.safe_load(chemin.read_text(encoding="utf-8"))
    if not isinstance(brut, dict) or not all(
        isinstance(k, str) and _CLE_VOIX.fullmatch(k) and isinstance(v, str) and v.strip()
        for k, v in brut.items()
    ):
        raise ValueError(f"{chemin.name} : clés en minuscules, phrases non vides")
    return {k: " ".join(v.split()) for k, v in brut.items()}


_audio: dict[str, bytes] = {}
_verrou_audio = asyncio.Lock()


async def _synthetiser(tts: Any, cle: str) -> bytes | None:
    async with _verrou_audio:  # une synthèse à la fois ; ensuite servie de la mémoire
        if cle not in _audio:
            morceaux = [m async for m in tts.parler(phrases_voix()[cle])]
            if not morceaux:
                return None
            _audio[cle] = b"".join(morceaux)
        return _audio[cle]


async def prechauffer_voix(tts: Any) -> None:
    """Au démarrage : prépare toutes les phrases, l'application n'attend jamais la synthèse."""
    for cle in phrases_voix():
        try:
            await _synthetiser(tts, cle)
        except Exception:
            log.warning("phrase %s non préparée (réseau ?) : elle le sera à la demande", cle)


@routeur.get("/voix/{cle}")
async def voix(cle: str, request: Request) -> Response:
    """La phrase ``cle`` dite par la voix de Dalila (MP3). Aucun texte libre : une clé inconnue
    donne 404, le service de synthèse ne lit jamais ce que le client envoie."""
    if cle not in phrases_voix():
        raise HTTPException(404, "phrase inconnue")
    sv = getattr(request.app.state, "voix", None)
    tts = getattr(sv, "tts", None)
    if tts is None:
        raise HTTPException(503, "voix indisponible")
    audio = await _synthetiser(tts, cle)
    if audio is None:
        raise HTTPException(503, "voix indisponible")
    return Response(
        audio,
        media_type=tts.format_audio,
        headers={"Cache-Control": "public, max-age=86400"},
    )


# ----------------------------------------------------------------------------- dossier

Service = Annotated[DossierService, Depends(service_dossier)]
Appareil = Annotated[str, Header(alias="X-Appareil")]
Code = Annotated[str, Header(alias="X-Code")]


class ChoixCode(BaseModel):
    code: str


class Ticket(BaseModel):
    ticket: str


async def _acces[T](appel: Callable[[str, str], T], cle: str, code: str) -> T:
    try:
        return await asyncio.to_thread(appel, cle, code)
    except CodeBloque:
        raise HTTPException(429, "trop d'essais : réessayer plus tard") from None
    except CodeRefuse:
        raise HTTPException(401, "code ou appareil incorrect") from None


@routeur.post("/code", status_code=204)
async def choisir_code(choix: ChoixCode, service: Service, x_appareil: Appareil) -> Response:
    try:
        await asyncio.to_thread(service.proteger_par_code, cle_appareil(x_appareil), choix.code)
    except ValueError:
        raise HTTPException(422, "le code doit avoir 4 chiffres") from None
    except Refus:
        raise HTTPException(409, "ce dossier a déjà un code ou n'existe pas") from None
    return Response(status_code=204)


@routeur.post("/ticket", response_model=Ticket)
async def ticket_appel(service: Service, x_appareil: Appareil, x_code: Code) -> Ticket:
    cle = cle_appareil(x_appareil)
    await _acces(service.verifier_acces, cle, x_code)
    return Ticket(ticket=tickets.emettre(cle))


@routeur.get("/dossier", response_model=DossierLu)
async def mon_dossier(service: Service, x_appareil: Appareil, x_code: Code) -> DossierLu:
    return await _acces(service.lire_dossier, cle_appareil(x_appareil), x_code)


@routeur.delete("/dossier", response_model=DossierEfface)
async def effacer(service: Service, x_appareil: Appareil, x_code: Code) -> DossierEfface:
    return await _acces(service.effacer_par_code, cle_appareil(x_appareil), x_code)
