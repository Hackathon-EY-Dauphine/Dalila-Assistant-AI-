"""Construit l'index local des sites officiels (mcp-recherche), depuis la liste blanche.

Lancer depuis la racine du dépôt (réseau nécessaire) :
    py -3.12 scripts/indexer_sources.py                  # 40 pages par site au plus
    py -3.12 scripts/indexer_sources.py --max-pages 15 --pause 0.5

Écrit data/index_sources.json (ou SAWTI_INDEX_SOURCES). À relancer régulièrement : en
production, chaque nuit. Les sites injoignables sont signalés et simplement sautés.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from mcp_servers.recherche.indexeur import construire_index
from mcp_servers.rules import charger_catalogue
from sawti.config import get_settings


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--max-pages", type=int, default=40, help="pages par site, au plus")
    p.add_argument("--pause", type=float, default=1.0, help="secondes entre deux pages")
    a = p.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]

    try:  # antivirus qui inspecte le HTTPS : certificats du système (comme la voix)
        import truststore

        truststore.inject_into_ssl()
    except ImportError:
        pass

    sites = charger_catalogue().sites
    index, rapport = asyncio.run(
        construire_index(sites, max_pages_par_site=a.max_pages, pause_s=a.pause)
    )
    sortie = Path(get_settings().sawti_index_sources)
    sortie.parent.mkdir(parents=True, exist_ok=True)
    sortie.write_text(index.model_dump_json(), encoding="utf-8")

    for s in sites:
        n = rapport.pages.get(s.domaine, 0)
        erreur = rapport.erreurs.get(s.domaine, "")
        print(f"{s.domaine:18} {n:3} pages  {erreur[:90]}")
    print(f"{len(index.passages)} passages écrits dans {sortie}")
    return 0 if index.passages else 1


if __name__ == "__main__":
    sys.exit(main())
