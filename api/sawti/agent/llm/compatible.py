"""Backend « compatible OpenAI » : Ollama en local, ou Groq, Gemini, OpenRouter…

Seuls l'URL, le modèle et la clé changent (variables SAWTI_LLM_*). Pour Claude, le plan
impose le SDK officiel ``anthropic`` (futur ``claude.py``), pas ce backend.
"""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from typing import Any

import httpx

from sawti.agent.llm.base import AppelOutil, LLMIndisponible, Message, OutilLLM, ReponseLLM


def _message_vers_api(m: Message) -> dict[str, Any]:
    if m.role == "tool":
        return {"role": "tool", "tool_call_id": m.appel_id, "content": m.contenu}
    sortie: dict[str, Any] = {"role": m.role, "content": m.contenu}
    if m.appels:
        sortie["tool_calls"] = [
            {
                "id": a.id,
                "type": "function",
                "function": {"name": a.nom, "arguments": json.dumps(a.arguments)},
            }
            for a in m.appels
        ]
    return sortie


def _lire_appel(brut: dict[str, Any], i: int) -> AppelOutil:
    fonction = brut.get("function", {})
    args_bruts = fonction.get("arguments") or "{}"
    try:
        args = json.loads(args_bruts) if isinstance(args_bruts, str) else dict(args_bruts)
        if not isinstance(args, dict):
            raise ValueError("arguments non objet")
        return AppelOutil(
            id=brut.get("id") or f"appel_{i}", nom=fonction.get("name", ""), arguments=args
        )
    except (ValueError, TypeError) as e:
        return AppelOutil(
            id=brut.get("id") or f"appel_{i}",
            nom=fonction.get("name", ""),
            arguments={},
            erreur_arguments=f"arguments illisibles ({e})",
        )


class LLMCompatible:
    def __init__(
        self,
        url: str,
        modele: str,
        cle_api: str | None = None,
        reflexion: bool = False,
        temperature: float = 0.2,
        timeout_s: float = 300.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.nom = modele
        self._url = url.rstrip("/") + "/chat/completions"
        self._modele = modele
        self._reflexion = reflexion
        self._temperature = temperature
        entetes = {"Authorization": f"Bearer {cle_api}"} if cle_api else {}
        self._client = client or httpx.AsyncClient(timeout=timeout_s, headers=entetes)

    async def chat(
        self,
        system: str,
        messages: Sequence[Message],
        outils: Sequence[OutilLLM] = (),
        schema_sortie: dict[str, Any] | None = None,
    ) -> ReponseLLM:
        corps: dict[str, Any] = {
            "model": self._modele,
            "messages": [{"role": "system", "content": system}]
            + [_message_vers_api(m) for m in messages],
            "temperature": self._temperature,
        }
        if not self._reflexion:
            corps["reasoning_effort"] = "none"  # réflexion coupée : ~6x plus rapide en local
        if outils:
            corps["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": o.nom,
                        "description": o.description,
                        "parameters": o.parametres,
                    },
                }
                for o in outils
            ]
        if schema_sortie is not None:
            corps["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "reponse", "schema": schema_sortie, "strict": True},
            }

        debut = time.perf_counter()
        try:
            r = await self._client.post(self._url, json=corps)
            r.raise_for_status()
            donnees = r.json()
        except (httpx.HTTPError, ValueError) as e:
            raise LLMIndisponible(f"{self._modele} : {e.__class__.__name__} {e}") from e
        duree = (time.perf_counter() - debut) * 1000

        choix = donnees["choices"][0]
        message = choix.get("message", {})
        appels = tuple(_lire_appel(a, i) for i, a in enumerate(message.get("tool_calls") or []))
        return ReponseLLM(
            texte=message.get("content") or "",
            appels=appels,
            raison_arret=choix.get("finish_reason") or "",
            duree_ms=duree,
            usage={k: v for k, v in (donnees.get("usage") or {}).items() if isinstance(v, int)},
        )

    async def fermer(self) -> None:
        await self._client.aclose()
