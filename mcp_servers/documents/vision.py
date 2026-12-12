"""Lecture d'une photo de courrier par un modèle de vision (API compatible OpenAI).

Démo : Groq (ex. ``qwen/qwen3.8-27b``) ou Ollama en local (``qwen3.5:4b``, plus lent).
Production (PLAN §6, phase 7) : un OCR local, derrière la même interface ``Lecteur``.
Le modèle ne fait que LIRE : type dans une liste fermée, dates. Rien de ce qu'il écrit
n'est dit tel quel à l'utilisatrice.
"""

from __future__ import annotations

import asyncio
import base64
import json
import re
from collections.abc import Sequence
from typing import Any, Protocol, get_args

import httpx

from mcp_servers.rules.models import RoleDate, TypeDocument


class LectureImpossible(Exception):
    pass


class Lecteur(Protocol):
    async def lire(
        self, image: bytes, mime: str, types: Sequence[TypeDocument]
    ) -> dict[str, Any]: ...


def schema_lecture(types: Sequence[TypeDocument]) -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["lisible", "type_document", "dates"],
        "properties": {
            "lisible": {"type": "boolean"},
            "type_document": {"type": "string", "enum": [t.id for t in types] + ["autre"]},
            "dates": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["date", "role"],
                    "properties": {
                        "date": {"type": "string", "description": "AAAA-MM-JJ"},
                        "role": {"type": "string", "enum": list(get_args(RoleDate))},
                    },
                },
            },
        },
    }


def consigne(types: Sequence[TypeDocument]) -> str:
    lignes = [
        f"- {t.id} : {t.description_lecture.strip()} Dates : {', '.join(t.roles_dates)}."
        for t in types
    ]
    return (
        "Tu lis la photo d'un courrier tunisien (arabe ou français). Ne donne AUCUN nom de "
        "personne et aucun conseil. Indique :\n"
        "1. lisible : false si la photo est floue, coupée ou n'est pas un courrier ;\n"
        "2. type_document, parmi :\n" + "\n".join(lignes) + "\n- autre : tout autre courrier ;\n"
        "3. dates : chaque date écrite sur le courrier (AAAA-MM-JJ), avec son rôle exact "
        "(date_jugement = date où le jugement a été rendu ; date_debut_paiement = date à partir "
        "de laquelle on paie ; date_audience = jour où il faut venir au tribunal ; "
        "date_courrier = date où le courrier a été écrit ; autre). Ne devine aucune date.\n"
        "Réponds en JSON."
    )


def _attente(r: httpx.Response) -> float | None:
    try:
        return float(r.headers["retry-after"])
    except (KeyError, ValueError):
        m = re.search(r"try again in (?:(\d+)m)?([\d.]+)s", r.text)
        return int(m.group(1) or 0) * 60 + float(m.group(2)) if m else None


class LecteurVision:
    def __init__(
        self,
        url: str,
        modele: str,
        cle_api: str | None = None,
        effort: str = "",
        attente_max_s: float = 0.0,
        timeout_s: float = 120.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.modele = modele
        self._url = url.rstrip("/") + "/chat/completions"
        self._effort = effort.strip()
        self._attente_max_s = attente_max_s
        entetes = {"Authorization": f"Bearer {cle_api}"} if cle_api else {}
        self._client = client or httpx.AsyncClient(timeout=timeout_s, headers=entetes)

    async def lire(self, image: bytes, mime: str, types: Sequence[TypeDocument]) -> dict[str, Any]:
        donnees = base64.b64encode(image).decode()
        corps: dict[str, Any] = {
            "model": self.modele,
            "temperature": 0,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": consigne(types)},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:{mime};base64,{donnees}"},
                        },
                    ],
                }
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "lecture", "schema": schema_lecture(types), "strict": True},
            },
        }
        if self._effort:
            corps["reasoning_effort"] = self._effort
        try:
            r = await self._client.post(self._url, json=corps)
            for _ in range(2):  # quota par minute (offres gratuites) : attendre puis rejouer
                attente = _attente(r) if r.status_code == 429 else None
                if attente is None or attente > self._attente_max_s:
                    break
                await asyncio.sleep(attente + 0.5)
                r = await self._client.post(self._url, json=corps)
            if r.is_error:
                raise LectureImpossible(f"{self.modele} : HTTP {r.status_code} {r.text[:200]}")
            texte = r.json()["choices"][0]["message"].get("content") or ""
            lu = json.loads(texte)
        except (httpx.HTTPError, ValueError, KeyError) as e:
            raise LectureImpossible(f"{self.modele} : {e.__class__.__name__} {e}") from e
        if not isinstance(lu, dict):
            raise LectureImpossible("réponse du modèle de vision non conforme")
        return lu
