"""analyser_document : type (liste fermée), dates lues, urgence calculée par le code.

Ce que l'agent reçoit vient de content/documents/types.yaml (explication validée) et du
code (urgence, jours restants). Du modèle de vision, on ne garde que le type et les dates,
contrôlés : ni nom, ni texte libre.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

from mcp_servers.common import Refus
from mcp_servers.documents.images import DepotDocuments
from mcp_servers.documents.vision import Lecteur, LectureImpossible
from mcp_servers.rules import Catalogue
from mcp_servers.rules.models import TypeDocument


class TexteFrDarija(BaseModel):
    fr: str
    darija: str


class DateLue(BaseModel):
    date: dt.date
    role: str
    jours_restants: int  # négatif : date passée


class DroitLie(BaseModel):
    droit_id: str
    nom_fr: str
    nom_darija: str


class ResultatDocument(BaseModel):
    lisible: bool
    type_document: str  # identifiant de content/documents/types.yaml, ou « inconnu »
    nom_fr: str
    nom_darija: str
    explication: TexteFrDarija  # à dire telle quelle
    dates: list[DateLue]
    urgent: bool
    raison_urgence: str | None
    droits_lies: list[DroitLie]  # à vérifier avec chercher_droits, jamais à promettre
    avertissement: TexteFrDarija  # « c'est ce que j'ai lu, fais-le vérifier »


class DocumentsService:
    def __init__(
        self,
        catalogue: Catalogue,
        depot: DepotDocuments,
        lecteur: Lecteur,
        aujourd_hui: Callable[[], dt.date] = dt.date.today,
    ) -> None:
        self.catalogue = catalogue
        self.depot = depot
        self.lecteur = lecteur
        self.aujourd_hui = aujourd_hui
        self._types = {t.id: t for t in catalogue.documents.types}

    def _dates(self, brutes: Any, type_doc: TypeDocument | None) -> list[DateLue]:
        aujourd_hui = self.aujourd_hui()
        roles = set(type_doc.roles_dates) if type_doc else set()
        sortie: list[DateLue] = []
        for d in brutes if isinstance(brutes, list) else []:
            try:
                date = dt.date.fromisoformat(str(d["date"]))
            except (KeyError, TypeError, ValueError):
                continue  # date illisible : on ne devine pas
            if not 2000 <= date.year <= aujourd_hui.year + 5:
                continue
            role = str(d.get("role", "autre"))
            sortie.append(
                DateLue(
                    date=date,
                    role=role if role in roles else "autre",
                    jours_restants=(date - aujourd_hui).days,
                )
            )
        return sorted(sortie, key=lambda x: x.date)

    async def analyser_document(self, image_id: str) -> ResultatDocument:
        image, mime = self.depot.lire(image_id)
        try:
            lu = await self.lecteur.lire(image, mime, self.catalogue.documents.types)
        except LectureImpossible as e:
            raise Refus(f"lecture du document impossible ({e}) : proposer une personne") from e

        cfg = self.catalogue.documents
        lisible = lu.get("lisible") is True
        type_doc = self._types.get(str(lu.get("type_document"))) if lisible else None
        dates = self._dates(lu.get("dates"), type_doc) if lisible else []

        urgent, raison = False, None
        if type_doc and type_doc.urgence:
            u = type_doc.urgence
            for d in dates:
                if d.role == u.role and 0 <= d.jours_restants <= u.jours:
                    urgent = True
                    raison = f"{d.role} dans {d.jours_restants} jour(s) (le {d.date.isoformat()})"
                    break

        if type_doc is None:
            return ResultatDocument(
                lisible=lisible,
                type_document="inconnu",
                nom_fr="Document non reconnu",
                nom_darija="وثيقة ما عرفتهاش",
                explication=TexteFrDarija(fr=cfg.inconnu.fr, darija=cfg.inconnu.darija),
                dates=[],
                urgent=False,
                raison_urgence=None,
                droits_lies=[],
                avertissement=TexteFrDarija(
                    fr=cfg.avertissement.fr, darija=cfg.avertissement.darija
                ),
            )
        fiches = self.catalogue.fiches
        return ResultatDocument(
            lisible=True,
            type_document=type_doc.id,
            nom_fr=type_doc.nom_fr,
            nom_darija=type_doc.nom_darija,
            explication=TexteFrDarija(
                fr=type_doc.explication.fr, darija=type_doc.explication.darija
            ),
            dates=dates,
            urgent=urgent,
            raison_urgence=raison,
            droits_lies=[
                DroitLie(droit_id=d, nom_fr=fiches[d].nom_fr, nom_darija=fiches[d].nom_darija)
                for d in type_doc.droits_lies
            ],
            avertissement=TexteFrDarija(fr=cfg.avertissement.fr, darija=cfg.avertissement.darija),
        )
