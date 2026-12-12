"""Purge planifiée (loi 2004-63, durées de conservation : docs/CONFORMITE_INPDP.md).

- Audio : jamais écrit sur disque (flux en mémoire seulement) ; rien à purger.
- Textes ASR des tours (``dossier.tour.texte_asr_chiffre``) : vidés après
  SAWTI_AUDIO_RETENTION_HOURS heures.
- Photos de courriers : effacées après SAWTI_DOCUMENTS_RETENTION_H heures.

Lancée au démarrage de l'API puis toutes les heures ; à la main :
``py -3.12 -m sawti.dossier.purge``.
"""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import CursorResult, update
from sqlalchemy.orm import Session, sessionmaker

from mcp_servers.documents.images import DepotDocuments
from sawti.config import Settings, get_settings
from sawti.dossier.models import JournalAudit, Tour

log = logging.getLogger("sawti.purge")


@dataclass
class RapportPurge:
    textes_asr: int = 0
    photos: int = 0


def purger_textes_asr(
    sessions: sessionmaker[Session],
    retention: dt.timedelta,
    maintenant: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC),
) -> int:
    limite = maintenant() - retention
    with sessions.begin() as db:
        res: CursorResult[Any] = db.execute(  # type: ignore[assignment]
            update(Tour)
            .where(Tour.cree_le < limite, Tour.texte_asr_chiffre.is_not(None))
            .values(texte_asr_chiffre=None)
        )
        n = res.rowcount
        if n:
            db.add(JournalAudit(action="purge_textes_asr", role="systeme"))
    return int(n or 0)


def purger(settings: Settings, sessions: sessionmaker[Session] | None) -> RapportPurge:
    rapport = RapportPurge()
    rapport.photos = DepotDocuments(
        Path(settings.sawti_documents_dir), settings.sawti_documents_retention_h
    ).purger()
    if sessions is not None:
        rapport.textes_asr = purger_textes_asr(
            sessions, dt.timedelta(hours=settings.sawti_audio_retention_hours)
        )
    return rapport


def main() -> None:
    from sawti.dossier.db import fabrique_sessions

    settings = get_settings()
    sessions = fabrique_sessions(settings.database_url) if settings.database_url else None
    r = purger(settings, sessions)
    print(f"purge : {r.textes_asr} texte(s) ASR vidé(s), {r.photos} photo(s) effacée(s)")


if __name__ == "__main__":
    main()
