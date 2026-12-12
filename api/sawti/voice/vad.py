"""Détection de parole (VAD) avec Silero VAD en ONNX, sur CPU.

- ``SileroVAD`` : le modèle, chargé une fois (onnxruntime, sans PyTorch).
- ``Detecteur`` : un par appel. Il reçoit le PCM au fil de l'eau et signale
  ``debut`` (elle commence à parler : on coupe Sawti) et ``fin`` (≈ 0,6 s de silence
  après de la parole : on envoie le texte à l'agent).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol

import numpy as np
import numpy.typing as npt

from sawti.voice import TAUX

FENETRE = 512  # échantillons par fenêtre à 16 kHz (32 ms), imposé par Silero
CONTEXTE = 64  # échantillons de la fenêtre précédente, ajoutés devant (Silero v5+)
MS_PAR_FENETRE = FENETRE * 1000 // TAUX

Evenement = Literal["debut", "fin"]
Signal = npt.NDArray[np.float32]


class ModeleVAD(Protocol):
    def nouvel_etat(self) -> object: ...
    def probabilite(self, fenetre: Signal, etat: object) -> tuple[float, object]: ...


@dataclass
class _EtatSilero:
    rnn: npt.NDArray[np.float32] = field(
        default_factory=lambda: np.zeros((2, 1, 128), dtype=np.float32)
    )
    contexte: Signal = field(default_factory=lambda: np.zeros(CONTEXTE, dtype=np.float32))


class SileroVAD:
    def __init__(self, chemin: Path) -> None:
        import onnxruntime as ort

        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        self._session = ort.InferenceSession(
            str(chemin), sess_options=options, providers=["CPUExecutionProvider"]
        )
        self._sr = np.array(TAUX, dtype=np.int64)

    def nouvel_etat(self) -> object:
        return _EtatSilero()

    def probabilite(self, fenetre: Signal, etat: object) -> tuple[float, object]:
        assert isinstance(etat, _EtatSilero)
        x = np.concatenate([etat.contexte, fenetre])[np.newaxis, :]
        sortie, rnn = self._session.run(None, {"input": x, "state": etat.rnn, "sr": self._sr})
        nouvel = _EtatSilero(rnn=rnn, contexte=fenetre[-CONTEXTE:].copy())
        return float(sortie[0][0]), nouvel


def pcm_vers_signal(pcm: bytes) -> Signal:
    return np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0


class Detecteur:
    """Machine à états parole / silence, avec un peu d'hystérésis."""

    def __init__(
        self,
        modele: ModeleVAD,
        seuil: float = 0.5,
        silence_fin_ms: int = 600,
        parole_debut_ms: int = 96,
    ) -> None:
        self._modele = modele
        self._etat = modele.nouvel_etat()
        self._seuil = seuil
        self._seuil_bas = seuil - 0.15
        self._fenetres_fin = max(1, silence_fin_ms // MS_PAR_FENETRE)
        self._fenetres_debut = max(1, parole_debut_ms // MS_PAR_FENETRE)
        self._tampon = np.zeros(0, dtype=np.float32)
        self.en_parole = False
        self._parole = 0
        self._silence = 0

    def ajouter(self, pcm: bytes) -> list[Evenement]:
        self._tampon = np.concatenate([self._tampon, pcm_vers_signal(pcm)])
        evenements: list[Evenement] = []
        while len(self._tampon) >= FENETRE:
            fenetre, self._tampon = self._tampon[:FENETRE], self._tampon[FENETRE:]
            p, self._etat = self._modele.probabilite(fenetre, self._etat)
            if e := self._avancer(p):
                evenements.append(e)
        return evenements

    def _avancer(self, p: float) -> Evenement | None:
        if not self.en_parole:
            self._parole = self._parole + 1 if p >= self._seuil else 0
            if self._parole >= self._fenetres_debut:
                self.en_parole, self._silence = True, 0
                return "debut"
            return None
        self._silence = self._silence + 1 if p < self._seuil_bas else 0
        if self._silence >= self._fenetres_fin:
            self.en_parole, self._parole = False, 0
            return "fin"
        return None
