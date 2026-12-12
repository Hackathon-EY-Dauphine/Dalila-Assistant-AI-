"""Reconnaissance de la parole : LinTO ASR ar-tn 0.1 via Vosk, sur CPU, en continu.

Le modèle est chargé une fois (plusieurs secondes, ≈ 1 Go de RAM). Chaque appel ouvre un
``Reconnaisseur`` : on lui donne le PCM au fil de l'eau (textes partiels), et la fin de
la phrase (décidée par le VAD) donne le texte final.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from sawti.voice import TAUX


@dataclass(frozen=True)
class Transcription:
    texte: str
    final: bool


class Reconnaisseur(Protocol):
    def accepter(self, pcm: bytes) -> Transcription | None:
        """Ajoute de l'audio ; renvoie un texte partiel s'il a changé."""
        ...

    def finir(self) -> Transcription:
        """Fin de la phrase : texte final, puis remise à zéro pour la phrase suivante."""
        ...


class ModeleASR(Protocol):
    def reconnaisseur(self) -> Reconnaisseur: ...


class LintoVosk:
    def __init__(self, dossier: Path) -> None:
        import vosk

        if not dossier.is_dir():
            raise FileNotFoundError(f"modèle ASR absent : {dossier} (scripts/download_models.py)")
        vosk.SetLogLevel(-1)
        self._modele = vosk.Model(str(dossier))

    def reconnaisseur(self) -> Reconnaisseur:
        return _ReconnaisseurVosk(self._modele)


class _ReconnaisseurVosk:
    def __init__(self, modele: object) -> None:
        import vosk

        self._rec = vosk.KaldiRecognizer(modele, TAUX)
        self._segments: list[str] = []  # morceaux déjà terminés par Vosk lui-même
        self._dernier_partiel = ""

    def _texte(self, extra: str) -> str:
        return " ".join(s for s in (*self._segments, extra) if s).strip()

    def accepter(self, pcm: bytes) -> Transcription | None:
        if self._rec.AcceptWaveform(pcm):
            self._segments.append(json.loads(self._rec.Result()).get("text", ""))
            partiel = self._texte("")
        else:
            partiel = self._texte(json.loads(self._rec.PartialResult()).get("partial", ""))
        if partiel == self._dernier_partiel:
            return None
        self._dernier_partiel = partiel
        return Transcription(partiel, final=False)

    def finir(self) -> Transcription:
        texte = self._texte(json.loads(self._rec.FinalResult()).get("text", ""))
        self._rec.Reset()
        self._segments, self._dernier_partiel = [], ""
        return Transcription(texte, final=True)
