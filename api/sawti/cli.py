"""Parler à Sawti au clavier : python -m sawti.cli

Prérequis : `docker compose up -d db migrate` (base) et Ollama lancé avec le modèle configuré.
Données FICTIVES uniquement.

Options :
  --debug               affiche ce que l'agent a compris, les outils, le vérificateur, les latences
  --phrase-urgence TXT  simule la phrase d'urgence choisie à l'inscription
  --script FICHIER      rejoue un message par ligne au lieu de lire le clavier

Pendant la conversation : « /photo CHEMIN » envoie la photo d'un courrier (PNG ou JPEG),
ex. /photo content/documents/exemples/jugement_fictif.png
« /code 1234 » choisit le code à 4 chiffres du dossier (pour tester GET /api/me/dossier).

Outil de test : la CLI ne lit pas le consentement oral (la passerelle voix, elle, le demande).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from mcp_servers.common import Refus
from mcp_servers.documents.server import depot_depuis_env
from sawti.agent.loop import ResultatTour
from sawti.agent.safety import empreinte_phrase
from sawti.agent.session import ouvrir_agent
from sawti.config import get_settings
from sawti.voice.services import TEXTE_DOCUMENT


def _afficher(res: ResultatTour, debug: bool) -> None:
    print(f"\nDalila : {res.reponse.reponse_darija}")
    if not debug:
        return
    print(f"  (fr)  {res.reponse.reponse_fr}")
    print(f"  compris : {res.reponse.compris_fr}  [type : {res.reponse.type}]")
    if res.alerte:
        print(f"  ALERTE SÉCURITÉ : {res.alerte} (sans LLM)")
    for o in res.outils:
        etat = f"ERREUR {o.erreur}" if o.erreur else "ok"
        args = json.dumps(o.arguments, ensure_ascii=False)
        print(f"  outil {o.nom}({args}) -> {etat} [{o.duree_ms:.0f} ms]")
    for i, v in enumerate(res.verdicts, start=1):
        verdict = "accepté" if v.accepte else "REFUSÉ : " + " ; ".join(v.motifs)
        print(f"  vérificateur #{i} : {verdict}")
    if res.repli:
        print("  REPLI : lecture de la fiche validée ou phrase de repli")
    if res.erreur:
        print(f"  ERREUR LLM : {res.erreur}")
    print(f"  appels LLM : {res.appels_llm}  latences (ms) : {res.latences_ms}")


async def main() -> None:
    p = argparse.ArgumentParser(description="Dalila au clavier (données fictives)")
    p.add_argument("--debug", action="store_true")
    p.add_argument("--phrase-urgence")
    p.add_argument("--script", type=Path)
    p.add_argument("--telephone", default="+216 20 000 001")
    args = p.parse_args()

    settings = get_settings()
    secret = settings.sawti_hmac_secret.get_secret_value() if settings.sawti_hmac_secret else ""
    empreinte = empreinte_phrase(args.phrase_urgence, secret) if args.phrase_urgence else None
    lignes = (
        [ligne for ligne in args.script.read_text(encoding="utf-8").splitlines() if ligne.strip()]
        if args.script
        else None
    )

    async with ouvrir_agent(settings) as agent:
        etat, boite = await agent.nouvelle_session(args.telephone, empreinte)
        print(f"Dalila ({agent.llm.nom}). Session fictive {etat.session_id}. Ctrl+C pour quitter.")
        while not etat.termine:
            if lignes is not None:
                if not lignes:
                    break
                texte = lignes.pop(0)
                print(f"\nElle : {texte}")
            else:
                try:
                    texte = input("\nElle : ").strip()
                except EOFError:
                    break
                if not texte:
                    continue
            if texte.startswith("/code "):
                try:
                    agent.service_dossier.definir_code(etat.session_id, texte[6:].strip())
                    print("  code enregistré (haché)")
                except (ValueError, Refus) as e:
                    print(f"  code refusé : {e}")
                continue
            if texte.startswith("/photo "):
                try:
                    image_id = depot_depuis_env().deposer(Path(texte[7:].strip()).read_bytes())
                except (OSError, Refus) as e:
                    print(f"  photo refusée : {e}")
                    continue
                boite.joindre_document(image_id)
                texte = TEXTE_DOCUMENT
            res = await agent.orchestrateur.tour(etat, boite, texte)
            _afficher(res, args.debug)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nAu revoir.")
