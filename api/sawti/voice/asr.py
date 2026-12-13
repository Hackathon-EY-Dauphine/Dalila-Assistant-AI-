"""Reconnaissance de la parole : LinTO ASR ar-tn 0.1 via Vosk (en continu), ou Whisper affiné
sur la darija (SAWTI_ASR_BACKEND=whisper, phrase entière à la fin). Même interface pour les deux.

Le modèle est chargé une fois (plusieurs secondes, ≈ 1 Go de RAM). Chaque appel ouvre un
``Reconnaisseur`` : on lui donne le PCM au fil de l'eau (textes partiels), et la fin de
la phrase (décidée par le VAD) donne le texte final.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np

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


def _bibliotheques_cuda() -> None:
    """Rend visibles les DLL CUDA installées par pip (nvidia-cublas-cu12, nvidia-cudnn-cu12),
    sans installer le toolkit CUDA. Sans effet si ces paquets sont absents."""
    import importlib.util
    import os

    for paquet in ("nvidia.cublas", "nvidia.cudnn"):
        try:
            spec = importlib.util.find_spec(paquet)
        except ModuleNotFoundError:
            spec = None
        racines = list(spec.submodule_search_locations or []) if spec else []
        for racine in racines:
            for sous in ("bin", "lib"):
                d = Path(racine) / sous
                if d.is_dir():
                    os.environ["PATH"] = f"{d}{os.pathsep}{os.environ.get('PATH', '')}"
                    if hasattr(os, "add_dll_directory"):
                        os.add_dll_directory(str(d))


class WhisperTunisien:
    """Whisper large-v2 affiné sur la darija (TuniSpeech-AI/whisper-tunisian-dialect,
    huggingface.co, CC-BY-NC-4.0 : démo et recherche seulement), converti en CTranslate2 int8
    (scripts/download_models.py) et exécuté par faster-whisper.

    Carte graphique (int8_float16, ≈ 1,5 Go de VRAM) si elle marche vraiment : un décodage
    d'essai le vérifie au chargement. Sinon processeur (int8), bien plus lent (~15 s par phrase).
    Pas de texte partiel : la phrase entière est transcrite quand le VAD en décide la fin.
    """

    MAX_S = 30  # fenêtre de Whisper : au-delà, on garde les 30 dernières secondes

    def __init__(self, dossier: Path) -> None:
        if not (dossier / "model.bin").exists():
            raise FileNotFoundError(f"modèle Whisper CTranslate2 absent : {dossier}")
        _bibliotheques_cuda()
        from faster_whisper import WhisperModel

        self._verrou = threading.Lock()
        self.appareil = "cpu"
        self._modele: Any = None
        try:
            self._modele = WhisperModel(str(dossier), device="cuda", compute_type="int8_float16")
            self._decoder(np.zeros(TAUX, dtype=np.float32))  # échoue ici si une DLL manque
            self.appareil = "cuda"
        except Exception:
            self._modele = WhisperModel(str(dossier), device="cpu", compute_type="int8")

    def _decoder(self, signal: Any) -> str:
        segments, _ = self._modele.transcribe(
            signal,
            language="ar",
            task="transcribe",
            beam_size=1,
            condition_on_previous_text=False,
            without_timestamps=True,
        )
        return " ".join(str(s.text).strip() for s in segments).strip()

    def transcrire(self, pcm: bytes) -> str:
        signal = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
        if len(signal) < TAUX // 4:  # moins de 250 ms : rien à transcrire
            return ""
        with self._verrou:
            return self._decoder(signal)

    def reconnaisseur(self) -> Reconnaisseur:
        return _ReconnaisseurWhisper(self)


class _ReconnaisseurWhisper:
    def __init__(self, modele: WhisperTunisien) -> None:
        self._modele = modele
        self._pcm = bytearray()

    def accepter(self, pcm: bytes) -> Transcription | None:
        self._pcm += pcm
        del self._pcm[: max(0, len(self._pcm) - WhisperTunisien.MAX_S * TAUX * 2)]
        return None  # pas de texte partiel

    def finir(self) -> Transcription:
        pcm, self._pcm = bytes(self._pcm), bytearray()
        return Transcription(self._modele.transcrire(pcm), final=True)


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
