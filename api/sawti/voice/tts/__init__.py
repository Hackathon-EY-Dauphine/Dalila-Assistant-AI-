"""Synthèse vocale, choisie par SAWTI_TTS_BACKEND sans changer le code."""

from __future__ import annotations

from sawti.config import Settings
from sawti.voice.tts.base import TTS, phrases

__all__ = ["TTS", "creer_tts", "phrases"]


def creer_tts(s: Settings) -> TTS:
    if s.sawti_tts_backend == "edge":
        from sawti.voice.tts.edge import EdgeTTS

        return EdgeTTS(s.sawti_edge_voice)
    raise NotImplementedError(
        f"SAWTI_TTS_BACKEND={s.sawti_tts_backend} n'est pas encore branché : utiliser « edge »."
    )
