"""Backend « compatible OpenAI » (Ollama, Groq…) testé avec un faux serveur HTTP, sans réseau."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from sawti.agent.llm import LLMCompatible, LLMIndisponible, Message, OutilLLM

REPONSE_OK = {"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]}


def llm(corps_recus: list[dict[str, Any]], statut: int = 200, **kw: Any) -> LLMCompatible:
    def repondre(requete: httpx.Request) -> httpx.Response:
        corps_recus.append(json.loads(requete.content))
        if statut != 200:
            return httpx.Response(
                statut, json={"error": {"message": "`reasoning_effort` invalide"}}
            )
        return httpx.Response(200, json=REPONSE_OK)

    client = httpx.AsyncClient(transport=httpx.MockTransport(repondre))
    return LLMCompatible("http://faux/v1", "modele", client=client, **kw)


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("kw", "attendu"),
    [
        ({}, "none"),  # Ollama : réflexion coupée par défaut
        ({"effort_sans_reflexion": "low"}, "low"),  # Groq n'accepte pas « none »
        ({"effort_sans_reflexion": ""}, None),  # paramètre non envoyé
        ({"reflexion": True}, None),  # réflexion voulue : on laisse le modèle décider
    ],
)
async def test_reasoning_effort(kw: dict[str, Any], attendu: str | None) -> None:
    recus: list[dict[str, Any]] = []
    r = await llm(recus, **kw).chat("système", [Message("user", "salut")])
    assert r.texte == "ok"
    assert recus[0].get("reasoning_effort") == attendu


@pytest.mark.anyio
async def test_erreur_du_fournisseur_lisible() -> None:
    with pytest.raises(LLMIndisponible, match=r"HTTP 400 .*reasoning_effort"):
        await llm([], statut=400).chat("système", [Message("user", "salut")])


def test_schemas_stricts() -> None:
    """Les schémas de sortie ferment chaque objet (Groq refuse sinon)."""
    from sawti.agent.loop import SCHEMA_REPONSE
    from sawti.agent.subagents import _Explication

    for schema in (SCHEMA_REPONSE, _Explication.model_json_schema()):
        assert schema["additionalProperties"] is False


def llm_qui_echoue(generation: dict[str, Any]) -> LLMCompatible:
    """Faux Groq : 400 tool_use_failed avec la génération fautive dans l'erreur."""

    def repondre(_requete: httpx.Request) -> httpx.Response:
        erreur = {
            "message": "Tool call validation failed",
            "code": "tool_use_failed",
            "failed_generation": json.dumps(generation, ensure_ascii=False),
        }
        return httpx.Response(400, json={"error": erreur})

    client = httpx.AsyncClient(transport=httpx.MockTransport(repondre))
    return LLMCompatible("http://faux/v1", "modele", client=client)


@pytest.mark.anyio
async def test_reponse_finale_ecrite_comme_un_outil_inconnu() -> None:
    finale = {
        "compris_fr": "Elle est divorcée.",
        "reponse_fr": "…",
        "reponse_darija": "…",
        "type": "question",
    }
    r = await llm_qui_echoue({"name": "json", "arguments": finale}).chat(
        "système", [Message("user", "…")], [OutilLLM("chercher_droits", "d", {"type": "object"})]
    )
    assert r.appels == ()
    assert json.loads(r.texte) == finale


@pytest.mark.anyio
async def test_appel_dun_outil_connu_recupere() -> None:
    gen = {"name": "enregistrer_situation", "arguments": {"cle": "nb_enfants", "valeur": 2}}
    outils = [OutilLLM("enregistrer_situation", "d", {"type": "object"})]
    r = await llm_qui_echoue(gen).chat("système", [Message("user", "…")], outils)
    assert [(a.nom, a.arguments) for a in r.appels] == [("enregistrer_situation", gen["arguments"])]


@pytest.mark.anyio
@pytest.mark.parametrize(("attente_max", "reussit"), [(5.0, True), (0.0, False)])
async def test_quota_par_minute(attente_max: float, reussit: bool) -> None:
    essais = 0

    def repondre(_requete: httpx.Request) -> httpx.Response:
        nonlocal essais
        essais += 1
        if essais == 1:
            message = "Rate limit reached … Please try again in 0.01s."
            return httpx.Response(429, json={"error": {"message": message}})
        return httpx.Response(200, json=REPONSE_OK)

    client = httpx.AsyncClient(transport=httpx.MockTransport(repondre))
    modele = LLMCompatible("http://faux/v1", "m", attente_max_s=attente_max, client=client)
    if reussit:
        assert (await modele.chat("s", [Message("user", "x")])).texte == "ok"
        assert essais == 2
    else:
        with pytest.raises(LLMIndisponible, match="HTTP 429"):
            await modele.chat("s", [Message("user", "x")])
        assert essais == 1


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("attente_max", "reussit", "essais_attendus"), [(5.0, True, 4), (1.0, False, 3)]
)
async def test_quota_plusieurs_429_de_suite(
    attente_max: float, reussit: bool, essais_attendus: int
) -> None:
    """Groq gratuit renvoie souvent plusieurs 429 d'affilée : on rejoue tant que l'attente
    totale (0,51 s par essai ici) reste sous attente_max_s."""
    essais = 0

    def repondre(_requete: httpx.Request) -> httpx.Response:
        nonlocal essais
        essais += 1
        if essais <= 3:
            message = "Rate limit reached … Please try again in 0.01s."
            return httpx.Response(429, json={"error": {"message": message}})
        return httpx.Response(200, json=REPONSE_OK)

    client = httpx.AsyncClient(transport=httpx.MockTransport(repondre))
    modele = LLMCompatible("http://faux/v1", "m", attente_max_s=attente_max, client=client)
    if reussit:
        assert (await modele.chat("s", [Message("user", "x")])).texte == "ok"
    else:
        with pytest.raises(LLMIndisponible, match="HTTP 429"):
            await modele.chat("s", [Message("user", "x")])
    assert essais == essais_attendus
