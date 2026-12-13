"""Rejoue les conversations-types sur le vrai agent et écrit le rapport (PLAN phase 5).

    py -3.12 evals/run_evals.py                       # les 20 conversations, LLM de .env
    py -3.12 evals/run_evals.py --filtre divorce      # une catégorie ou un morceau d'id
    py -3.12 evals/run_evals.py --repetitions 3       # stabilité des chiffres

Prérequis : base lancée et migrée (docker compose up -d db, puis alembic upgrade head), LLM
joignable (Ollama…). Données FICTIVES : numéros fictifs, dossiers effacés après chaque
conversation. Le rapport (Markdown + JSON détaillé) va dans evals/resultats/.
Ce que mesure chaque colonne : voir evals/evaluation.py.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import logging
import re
import sys
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
for chemin in (RACINE, RACINE / "api"):
    if str(chemin) not in sys.path:
        sys.path.insert(0, str(chemin))

from evals.evaluation import (  # noqa: E402
    ResultatConversation,
    TourEval,
    charger_conversations,
    en_json,
    jouer,
    problemes,
    rapport,
)
from mcp_servers.rules import charger_catalogue  # noqa: E402
from sawti.agent.session import ouvrir_agent  # noqa: E402
from sawti.config import get_settings  # noqa: E402

DOSSIER_RESULTATS = RACINE / "evals" / "resultats"


def _suivi(t: TourEval) -> None:
    marques = []
    if t.alerte:
        marques.append(f"ALERTE {t.alerte}")
    if t.refus:
        marques.append(f"refus x{t.refus}")
    if t.repli:
        marques.append("repli")
    if t.audit:
        marques.append(f"AUDIT x{len(t.audit)}")
    outils = ", ".join(t.outils) or "-"
    duree = t.latence_ms / 1000
    print(
        f"    tour {t.numero} : {duree:5.1f} s  outils [{outils}]  {' '.join(marques)}",
        file=sys.stderr,
        flush=True,
    )


async def principal(args: argparse.Namespace) -> int:
    settings = get_settings()
    secret = settings.sawti_hmac_secret.get_secret_value() if settings.sawti_hmac_secret else ""
    catalogue = charger_catalogue()
    conversations = charger_conversations(filtre=args.filtre)
    if not conversations:
        print(f"aucune conversation pour le filtre « {args.filtre} »", file=sys.stderr)
        return 2
    invalides = {c.id: p for c in conversations if (p := problemes(c, catalogue))}
    if invalides:
        for ident, p in invalides.items():
            print(f"{ident} : {' ; '.join(p)}", file=sys.stderr)
        return 2

    resultats: list[ResultatConversation] = []
    debut = time.perf_counter()
    horodatage = dt.datetime.now()

    def ecrire(modele: str) -> None:
        """Réécrit le rapport après CHAQUE conversation : un arrêt en cours de route
        (Ctrl+C, machine en veille) ne fait rien perdre."""
        if args.sans_fichier:
            return
        duree = time.perf_counter() - debut
        date = horodatage.strftime("%Y-%m-%d %H:%M")
        nom = horodatage.strftime("%Y-%m-%d_%H%M") + "_" + re.sub(r"\W+", "-", modele)
        DOSSIER_RESULTATS.mkdir(exist_ok=True)
        (DOSSIER_RESULTATS / f"{nom}.md").write_text(
            rapport(resultats, modele, date, duree), encoding="utf-8"
        )
        meta = {
            "modele": modele,
            "date": date,
            "duree_s": round(duree),
            "filtre": args.filtre,
            "repetitions": args.repetitions,
            "complet": len(resultats) == len(conversations) * args.repetitions,
        }
        (DOSSIER_RESULTATS / f"{nom}.json").write_text(en_json(resultats, meta), encoding="utf-8")

    async with ouvrir_agent(settings, catalogue=catalogue) as agent:
        modele = agent.llm.nom
        print(f"Modèle : {modele}, {len(conversations)} conversations", file=sys.stderr)
        for essai in range(1, args.repetitions + 1):
            for i, conv in enumerate(conversations, start=1):
                print(f"[{essai}.{i:02d}] {conv.id}", file=sys.stderr, flush=True)
                telephone = f"+216 00 000 {i:03d}"  # fictif, jamais attribué
                r = await jouer(
                    agent, conv, telephone, secret, essai, None if args.calme else _suivi
                )
                resultats.append(r)
                print(
                    f"    => droits {len(r.trouves)}/{len(r.attendus)}, faux {len(r.faux)}, "
                    f"infos {r.infos_ok}/{r.infos_total}, audit {r.audit_ko}"
                    + (f", ERREUR {r.erreur}" if r.erreur else ""),
                    file=sys.stderr,
                    flush=True,
                )
                ecrire(modele)
    duree = time.perf_counter() - debut

    date = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    texte = rapport(resultats, modele, date, duree)
    print(texte)
    if not args.sans_fichier:
        nom = horodatage.strftime("%Y-%m-%d_%H%M") + "_" + re.sub(r"\W+", "-", modele)
        print(f"Rapport : evals/resultats/{nom}.md (+ .json)", file=sys.stderr)
    return 0


def main() -> None:
    p = argparse.ArgumentParser(description="Évaluations de Dalila (données fictives)")
    p.add_argument("--filtre", help="morceau d'id ou catégorie (divorce, violence…)")
    p.add_argument("--repetitions", type=int, default=1)
    p.add_argument("--calme", action="store_true", help="n'affiche pas chaque tour")
    p.add_argument("--sans-fichier", action="store_true", help="n'écrit pas evals/resultats/")
    args = p.parse_args()
    for bavard in ("httpx", "mcp"):  # une ligne par requête : illisible sur 100 tours
        logging.getLogger(bavard).setLevel(logging.WARNING)
    for flux in (sys.stdout, sys.stderr):
        if hasattr(flux, "reconfigure"):
            flux.reconfigure(encoding="utf-8")
    sys.exit(asyncio.run(principal(args)))


if __name__ == "__main__":
    main()
