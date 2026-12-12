"""Remplit stats.evenement avec des données FICTIVES pour l'écran ministère.

Lancer depuis la racine du dépôt, base démarrée (docker compose up -d db migrate) :
    py -3.12 scripts/seed_demo.py               # 90 jours jusqu'à aujourd'hui
    py -3.12 scripts/seed_demo.py --effacer     # vide stats.evenement d'abord
    py -3.12 scripts/seed_demo.py --jours 30 --graine 7

Ne touche qu'au schéma stats ; aucune donnée personnelle n'est créée.
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from collections import Counter

from sqlalchemy import text

from mcp_servers.rules import charger_catalogue
from sawti.config import get_settings
from sawti.dossier.db import fabrique_sessions
from sawti.dossier.models import Evenement
from sawti.stats.demo import generer
from sawti.stats.evenements import charger_config_stats


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--jours", type=int, default=90)
    p.add_argument("--graine", type=int, default=42)
    p.add_argument("--effacer", action="store_true", help="vider stats.evenement d'abord")
    a = p.parse_args()

    settings = get_settings()
    if not settings.database_url:
        print("DATABASE_URL absent (.env) : rien à faire.", file=sys.stderr)
        return 1

    catalogue = charger_catalogue()
    config = charger_config_stats()
    evenements = generer(
        aujourd_hui=dt.date.today(),
        jours=a.jours,
        droits=sorted(catalogue.fiches),
        gouvernorats=list(catalogue.cles["gouvernorat"].valeurs or ()),
        tranches=[t.nom for t in config.tranches_age],
        graine=a.graine,
    )

    sessions = fabrique_sessions(settings.database_url)
    with sessions.begin() as s:
        if a.effacer:
            s.execute(text("TRUNCATE stats.evenement"))
        s.add_all(
            Evenement(
                type=e.type,
                droit_id=e.droit_id,
                gouvernorat=e.gouvernorat,
                tranche_age=e.tranche_age,
                jour=jour,
            )
            for jour, e in evenements
        )

    compte = Counter(e.type for _, e in evenements)
    print(f"{len(evenements)} événements FICTIFS écrits sur {a.jours} jours : {dict(compte)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
