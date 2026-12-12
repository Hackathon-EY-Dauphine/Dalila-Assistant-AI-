"""Chronométrage de chaque étape d'un tour (PLAN §3.2), affiché dans le panneau de débogage."""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager


class Chrono:
    """Durées en millisecondes, par étape : asr, securite, agent, verificateur, tts…"""

    def __init__(self) -> None:
        self.etapes: dict[str, int] = {}
        self._debut = time.perf_counter()

    def noter(self, etape: str, ms: float) -> None:
        self.etapes[etape] = self.etapes.get(etape, 0) + round(ms)

    @contextmanager
    def etape(self, nom: str) -> Iterator[None]:
        t = time.perf_counter()
        try:
            yield
        finally:
            self.noter(nom, (time.perf_counter() - t) * 1000)

    def total_ms(self) -> int:
        return round((time.perf_counter() - self._debut) * 1000)
