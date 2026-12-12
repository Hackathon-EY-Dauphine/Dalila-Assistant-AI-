"""Choix du LLM par la configuration (SAWTI_LLM_BACKEND)."""

from __future__ import annotations

from sawti.agent.llm.base import LLM, AppelOutil, LLMIndisponible, Message, OutilLLM, ReponseLLM
from sawti.agent.llm.compatible import LLMCompatible
from sawti.config import Settings

__all__ = [
    "LLM",
    "AppelOutil",
    "LLMCompatible",
    "LLMIndisponible",
    "Message",
    "OutilLLM",
    "ReponseLLM",
    "creer_llm",
]


def creer_llm(s: Settings) -> LLMCompatible:
    if s.sawti_llm_backend == "compatible":
        return LLMCompatible(
            url=s.sawti_llm_url,
            modele=s.sawti_llm_model,
            cle_api=s.sawti_llm_api_key.get_secret_value() if s.sawti_llm_api_key else None,
            reflexion=s.sawti_llm_reflexion,
            effort_sans_reflexion=s.sawti_llm_effort,
            timeout_s=s.sawti_llm_timeout_s,
            attente_max_s=s.sawti_llm_attente_max_s,
        )
    raise NotImplementedError(
        "SAWTI_LLM_BACKEND=claude : ClaudeLLM (SDK anthropic) n'est pas encore écrit. "
        "Utiliser SAWTI_LLM_BACKEND=compatible (Ollama)."
    )
