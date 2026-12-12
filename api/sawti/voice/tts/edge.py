"""TTS de démonstration : edge-tts, voix ar-TN-ReemNeural.

Service NON officiel de Microsoft Edge, par Internet : données FICTIVES seulement.
Sortie : MP3 mono 24 kHz, une trame par phrase.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

from sawti.voice.tts.base import phrases


def activer_magasin_systeme() -> None:
    """Fait confiance aux certificats du système (Windows, macOS, Linux) plutôt qu'à certifi.

    Utile quand un antivirus inspecte le HTTPS (Avast, Kaspersky…) : son certificat racine
    est dans le magasin de Windows mais pas dans certifi. Aucune vérification n'est coupée.
    À appeler AVANT d'importer edge_tts (il crée son contexte TLS à l'import).
    """
    try:
        import truststore
    except ImportError:
        return
    truststore.inject_into_ssl()


class EdgeTTS:
    format_audio = "audio/mpeg"

    def __init__(self, voix: str = "ar-TN-ReemNeural") -> None:
        activer_magasin_systeme()
        import edge_tts

        self._edge: Any = edge_tts
        self.voix = voix

    async def synthese(self, phrase: str) -> bytes:
        morceaux = []
        async for c in self._edge.Communicate(phrase, self.voix).stream():
            if c["type"] == "audio":
                morceaux.append(c["data"])
        return b"".join(morceaux)

    async def parler(self, texte: str) -> AsyncIterator[bytes]:
        liste = phrases(texte)
        if not liste:
            return
        # La phrase suivante est synthétisée pendant qu'on envoie la précédente.
        suivante = asyncio.ensure_future(self.synthese(liste[0]))
        try:
            for i in range(len(liste)):
                audio = await suivante
                if i + 1 < len(liste):
                    suivante = asyncio.ensure_future(self.synthese(liste[i + 1]))
                if audio:
                    yield audio
        finally:
            suivante.cancel()
