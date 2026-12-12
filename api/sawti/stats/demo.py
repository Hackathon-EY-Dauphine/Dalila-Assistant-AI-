"""Données de démonstration FICTIVES pour l'écran ministère (scripts/seed_demo.py).

Volumes, proportions et répartition sont inventés : ils servent seulement à montrer
l'écran. Les mêmes règles qu'en vrai s'appliquent : un appel n'a pas de gouvernorat
(il n'est connu qu'en cours d'entretien), chaque droit compte une fois par appel.
"""

from __future__ import annotations

import datetime as dt
import random
from collections.abc import Sequence

from sawti.stats.evenements import EvenementAnonyme


def generer(
    *,
    aujourd_hui: dt.date,
    jours: int,
    droits: Sequence[str],
    gouvernorats: Sequence[str],
    tranches: Sequence[str],
    graine: int = 42,
) -> list[tuple[dt.date, EvenementAnonyme]]:
    alea = random.Random(graine)
    poids_gouv = [alea.uniform(0.3, 3.0) for _ in gouvernorats]
    poids_tranche = [0.5, 3.0, 4.0, 2.5, 1.0][: len(tranches)] or [1.0] * len(tranches)
    part_droit = {d: alea.uniform(0.15, 0.45) for d in droits}

    sortie: list[tuple[dt.date, EvenementAnonyme]] = []
    for k in range(jours):
        jour = aujourd_hui - dt.timedelta(days=jours - 1 - k)
        croissance = 1 + k / max(jours, 1)  # le service se fait connaître
        semaine = 0.6 if jour.weekday() == 6 else 1.0  # moins d'appels le dimanche
        nb_appels = round(alea.gauss(35, 6) * croissance * semaine)
        for _ in range(max(nb_appels, 0)):
            sortie.append((jour, EvenementAnonyme("appel")))
            # Une partie des appels arrive jusqu'au gouvernorat et à l'âge.
            gouv = alea.choices(gouvernorats, poids_gouv)[0] if alea.random() < 0.8 else None
            tranche = alea.choices(tranches, poids_tranche)[0] if alea.random() < 0.7 else None
            faits: list[tuple[str, str | None]] = [
                ("droit_eligible", d) for d in droits if alea.random() < part_droit[d]
            ]
            if alea.random() < 0.03:
                faits.append(("urgence", None))
            if alea.random() < 0.08:
                faits.append(("transfert_humain", None))
            sortie += [(jour, EvenementAnonyme(t, d, gouv, tranche)) for t, d in faits]
            if alea.random() < 0.02:
                sortie.append((jour, EvenementAnonyme("effacement")))
    return sortie
