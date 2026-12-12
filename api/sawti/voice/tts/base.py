"""Interface de synthèse vocale et découpage en phrases.

On synthétise phrase par phrase : la première phrase part vers le navigateur pendant que
la suivante se fabrique. Une trame = une phrase complète, dans le format ``format_audio``.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from typing import Protocol

# Fin de phrase : . ! ? ؟ … ou retour à la ligne (la virgule arabe « ، » ne coupe pas).
_FIN = re.compile(r"(?<=[.!?؟…])\s+|\n+")


class TTS(Protocol):
    format_audio: str  # type MIME de chaque trame, ex. « audio/mpeg »

    def parler(self, texte: str) -> AsyncIterator[bytes]:
        """Une trame audio par phrase, dans l'ordre."""
        ...


def phrases(texte: str, min_caracteres: int = 12) -> list[str]:
    """Coupe en phrases ; une phrase trop courte est collée à la suivante (« باهي. »)."""
    morceaux = [m.strip() for m in _FIN.split(texte) if m and m.strip()]
    out: list[str] = []
    for m in morceaux:
        if out and len(out[-1]) < min_caracteres:
            out[-1] = f"{out[-1]} {m}"
        else:
            out.append(m)
    return out
