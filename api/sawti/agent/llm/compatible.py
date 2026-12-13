"""Backend « compatible OpenAI » : Ollama en local, ou Groq, Gemini, OpenRouter…

Seuls l'URL, le modèle et la clé changent (variables SAWTI_LLM_*). Pour Claude, le plan
impose le SDK officiel ``anthropic`` (futur ``claude.py``), pas ce backend.
"""

from __future__ import annotations

import asyncio
import json
import re
import ssl
import time
from collections.abc import Sequence
from typing import Any

import httpx

from sawti.agent.llm.base import AppelOutil, LLMIndisponible, Message, OutilLLM, ReponseLLM


def _contexte_tls() -> ssl.SSLContext | bool:
    """Certificats du système (Windows, macOS, Linux) plutôt que certifi.

    Un antivirus qui inspecte le HTTPS (Avast, Kaspersky…) met sa racine dans le magasin
    de Windows, pas dans certifi : sans ça, Groq échoue en CERTIFICATE_VERIFY_FAILED.
    La vérification reste entière. Sans truststore : comportement par défaut d'httpx.
    """
    try:
        import truststore
    except ImportError:
        return True
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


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


def _recuperer_generation(r: httpx.Response, outils: Sequence[OutilLLM]) -> dict[str, Any] | None:
    """Groq : un modèle qui « appelle » un outil inexistant (ex. gpt-oss écrit sa réponse finale
    comme un appel à ``json``) fait échouer la requête (400 ``tool_use_failed``), mais l'erreur
    contient ce qu'il a généré. On le rend à la boucle comme une réponse ordinaire :
    - outil connu : un appel d'outil normal ;
    - outil inconnu : ses arguments deviennent le texte de la réponse (le JSON final attendu),
      qui passe ensuite par lire_reponse et le vérificateur comme toute réponse.
    Renvoie un ``message`` au format de l'API, ou None si l'erreur est d'une autre nature.
    """
    try:
        erreur = r.json().get("error", {})
        if erreur.get("code") != "tool_use_failed":
            return None
        gen = json.loads(erreur["failed_generation"])
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    if not isinstance(gen, dict) or not isinstance(gen.get("name"), str):
        return None
    arguments = gen.get("arguments", {})
    if gen["name"] in {o.nom for o in outils}:
        return {"content": "", "tool_calls": [{"function": gen}]}
    texte = arguments if isinstance(arguments, str) else json.dumps(arguments, ensure_ascii=False)
    return {"content": texte}


def _attente_demandee(r: httpx.Response) -> float | None:
    """Secondes à attendre après un 429 : en-tête retry-after, sinon « try again in 19.7s »."""
    try:
        return float(r.headers["retry-after"])
    except (KeyError, ValueError):
        pass
    m = re.search(r"try again in (?:(\d+)m)?([\d.]+)s", r.text)
    if m:
        return int(m.group(1) or 0) * 60 + float(m.group(2))
    return None


class LLMCompatible:
    def __init__(
        self,
        url: str,
        modele: str,
        cle_api: str | None = None,
        reflexion: bool = False,
        effort_sans_reflexion: str = "none",
        temperature: float = 0.2,
        timeout_s: float = 300.0,
        attente_max_s: float = 0.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.nom = modele
        self._url = url.rstrip("/") + "/chat/completions"
        self._modele = modele
        self._reflexion = reflexion
        self._effort = effort_sans_reflexion.strip()
        self._temperature = temperature
        self._attente_max_s = attente_max_s  # 429 : on attend si le fournisseur le demande
        entetes = {"Authorization": f"Bearer {cle_api}"} if cle_api else {}
        self._client = client or httpx.AsyncClient(
            timeout=timeout_s, headers=entetes, verify=_contexte_tls()
        )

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
        if not self._reflexion and self._effort:
            # Réflexion coupée (« none » : ~6x plus rapide sous Ollama). Groq n'accepte que
            # low | medium | high : SAWTI_LLM_EFFORT=low. Vide : paramètre non envoyé.
            corps["reasoning_effort"] = self._effort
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
        donnees: dict[str, Any]
        try:
            r = await self._client.post(self._url, json=corps)
            # Quota par minute dépassé (offres gratuites) : attendre et rejouer, tant que
            # l'attente TOTALE reste sous attente_max_s. Deux essais ne suffisaient pas avec
            # Groq gratuit (8 000 tokens/min pour des prompts de 4 000 à 5 000).
            attendu = 0.0
            while r.status_code == 429:
                attente = _attente_demandee(r)
                if attente is None or attendu + attente > self._attente_max_s:
                    break
                await asyncio.sleep(attente + 0.5)
                attendu += attente + 0.5
                r = await self._client.post(self._url, json=corps)
            if r.status_code == 400 and (message_recupere := _recuperer_generation(r, outils)):
                donnees = {"choices": [{"message": message_recupere, "finish_reason": "stop"}]}
            elif r.is_error:
                # Le message du fournisseur dit la cause (paramètre refusé, modèle inconnu…).
                raise LLMIndisponible(f"{self._modele} : HTTP {r.status_code} {r.text[:300]}")
            else:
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
