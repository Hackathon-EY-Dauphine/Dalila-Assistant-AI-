"""Démo de fin de phase 2 : appelle chaque outil MCP par HTTP, puis relit la base.

Prérequis : `docker compose up -d` (mcp-dossier sur :8101, mcp-droits sur :8102).
Lancer depuis la racine du dépôt : py -3.12 scripts/demo_mcp.py

Données FICTIVES uniquement.
"""

from __future__ import annotations

import datetime as dt
import json
import os
from typing import Any

import anyio
from mcp.client.client import Client
from sqlalchemy import select

from mcp_servers.dossier.server import service_depuis_env
from sawti.config import get_settings
from sawti.dossier.db import fabrique_sessions
from sawti.dossier.models import Situation

DOSSIER = os.environ.get("SAWTI_MCP_DOSSIER_URL_LOCAL", "http://127.0.0.1:8101/mcp")
DROITS = os.environ.get("SAWTI_MCP_DROITS_URL_LOCAL", "http://127.0.0.1:8102/mcp")


async def appel(c: Client, outil: str, **args: Any) -> Any:
    r = await c.call_tool(outil, args)
    etat = "REFUS" if r.is_error else "ok"
    contenu = r.structured_content if not r.is_error else r.content[0].text  # type: ignore[union-attr]
    print(f"  {outil:<22} {etat:<5} {json.dumps(contenu, ensure_ascii=False)[:160]}")
    return contenu


async def main() -> None:
    # Ouvrir une session n'est pas un outil (c'est l'API qui le fait au début d'un appel).
    sid = service_depuis_env().ouvrir_session("+216 20 000 000", canal="demo")
    print(f"session fictive : {sid}\n")

    async with Client(DOSSIER) as dossier, Client(DROITS) as droits:
        print("mcp-dossier")
        await appel(
            dossier,
            "enregistrer_situation",
            session_id=sid,
            cle="statut_marital",
            valeur="divorcee",
        )
        await appel(dossier, "enregistrer_situation", session_id=sid, cle="nb_enfants", valeur=2)
        await appel(
            dossier, "enregistrer_situation", session_id=sid, cle="pension_payee", valeur=False
        )
        await appel(dossier, "enregistrer_situation", session_id=sid, cle="salaire", valeur=300)
        situation = (await appel(dossier, "lire_situation", session_id=sid))["situation"]
        demain = (dt.date.today() + dt.timedelta(days=1)).isoformat()
        await appel(dossier, "programmer_rappel", session_id=sid, date=demain, motif="démo")
        await appel(dossier, "transferer_humain", session_id=sid, motif="démo")
        await appel(dossier, "urgence", session_id=sid)

        print("\nmcp-droits")
        await appel(droits, "chercher_droits", situation=situation)
        await appel(droits, "lire_fiche", droit_id="fonds_garantie_pension", partie="ou_aller")
        await appel(droits, "chercher_article", question="pension")
        await appel(droits, "trouver_bureau", type="cnss", gouvernorat="tunis")

        print("\nEn base (dossier.situation), les valeurs sont chiffrées :")
        url = get_settings().database_url
        assert url
        with fabrique_sessions(url)() as db:
            for ligne in db.scalars(select(Situation)):
                print(f"  {ligne.cle:<16} {ligne.valeur_chiffre[:24].hex()}…")

        print("\nmcp-dossier : effacer_dossier")
        await appel(dossier, "effacer_dossier", session_id=sid)
        await appel(dossier, "lire_situation", session_id=sid)


if __name__ == "__main__":
    anyio.run(main)
