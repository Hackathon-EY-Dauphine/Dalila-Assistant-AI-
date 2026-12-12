"""Logique de mcp-dossier : situation, rappels, transferts, urgence, effacement.

Les valeurs sensibles sont chiffrées avant d'entrer en base. Le ``session_id`` est fourni
par la boucle d'agent, jamais choisi par le LLM.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from mcp_servers.common import Refus
from mcp_servers.rules import Catalogue
from mcp_servers.rules.models import Valeur
from sawti.dossier.crypto import Chiffreur, hmac_telephone
from sawti.dossier.models import (
    JournalAudit,
    Rappel,
    SessionAppel,
    Situation,
    Transfert,
    Utilisatrice,
)

RAPPEL_MAX_JOURS = 365
MOTIF_MAX = 200

# ----------------------------------------------------------------------------- sorties


class SituationEnregistree(BaseModel):
    cle: str
    valeur: bool | int | str
    confirmee: bool


class SituationActuelle(BaseModel):
    situation: dict[str, bool | int | str]


class RappelProgramme(BaseModel):
    rappel_id: str
    date: dt.date


class TransfertDemande(BaseModel):
    transfert_id: str
    type: Literal["humain", "urgence"]
    etat: str


class UrgenceDeclenchee(TransfertDemande):
    numero: str
    libelle_fr: str
    libelle_darija: str


class DossierEfface(BaseModel):
    efface: bool


# ----------------------------------------------------------------------------- service


class DossierService:
    def __init__(
        self,
        sessions: sessionmaker[Session],
        chiffreur: Chiffreur,
        hmac_secret: str | None,
        catalogue: Catalogue,
        aujourd_hui: Callable[[], dt.date] = dt.date.today,
    ) -> None:
        self._sessions = sessions
        self._chiffreur = chiffreur
        self._hmac_secret = hmac_secret
        self._catalogue = catalogue
        self._aujourd_hui = aujourd_hui

    # -- hors outils (appelé par l'API au début d'un appel) --------------------------------

    def ouvrir_session(self, telephone: str, canal: str = "web") -> str:
        empreinte = hmac_telephone(telephone, self._hmac_secret)
        with self._sessions.begin() as db:
            u = db.scalar(select(Utilisatrice).where(Utilisatrice.hmac_telephone == empreinte))
            if u is None:
                u = Utilisatrice(hmac_telephone=empreinte)
                db.add(u)
                db.flush()
            else:
                u.derniere_activite = dt.datetime.now(dt.UTC)
            s = SessionAppel(utilisatrice_id=u.id, canal=canal)
            db.add(s)
            db.flush()
            return str(s.id)

    # -- aides ------------------------------------------------------------------------

    @staticmethod
    def _session(db: Session, session_id: str) -> SessionAppel:
        try:
            sid = uuid.UUID(session_id)
        except ValueError:
            raise Refus("session inconnue") from None
        s = db.get(SessionAppel, sid)
        if s is None:
            raise Refus("session inconnue")
        return s

    @staticmethod
    def _contexte(utilisatrice_id: uuid.UUID, champ: str) -> str:
        return f"{utilisatrice_id}:{champ}"

    def _motif(self, motif: str) -> str:
        motif = motif.strip()
        if not motif or len(motif) > MOTIF_MAX:
            raise Refus(f"le motif doit faire entre 1 et {MOTIF_MAX} caractères")
        return motif

    # -- outils -----------------------------------------------------------------------

    def enregistrer_situation(
        self, session_id: str, cle: str, valeur: Valeur
    ) -> SituationEnregistree:
        definition = self._catalogue.cles.get(cle)
        if definition is None:
            raise Refus(f"clé inconnue : '{cle}'. Clés : {sorted(self._catalogue.cles)}")
        if not definition.accepte(valeur):
            attendu = definition.valeurs or definition.type
            raise Refus(f"valeur refusée pour '{cle}' : {valeur!r} (attendu : {attendu})")
        with self._sessions.begin() as db:
            uid = self._session(db, session_id).utilisatrice_id
            chiffre = self._chiffreur.chiffrer(valeur, self._contexte(uid, f"situation:{cle}"))
            ligne = db.get(Situation, (uid, cle))
            if ligne is None:
                db.add(Situation(utilisatrice_id=uid, cle=cle, valeur_chiffre=chiffre))
            else:
                ligne.valeur_chiffre = chiffre
                ligne.confirmee = True
        return SituationEnregistree(cle=cle, valeur=valeur, confirmee=True)

    def lire_situation(self, session_id: str) -> SituationActuelle:
        with self._sessions() as db:
            uid = self._session(db, session_id).utilisatrice_id
            lignes = db.scalars(select(Situation).where(Situation.utilisatrice_id == uid))
            situation = {
                ligne.cle: self._chiffreur.dechiffrer(
                    ligne.valeur_chiffre, self._contexte(uid, f"situation:{ligne.cle}")
                )
                for ligne in lignes
                if ligne.confirmee
            }
        return SituationActuelle(situation=situation)

    def programmer_rappel(self, session_id: str, date: dt.date, motif: str) -> RappelProgramme:
        aujourd_hui = self._aujourd_hui()
        if not aujourd_hui <= date <= aujourd_hui + dt.timedelta(days=RAPPEL_MAX_JOURS):
            raise Refus(
                f"date refusée : {date.isoformat()} (entre aujourd'hui {aujourd_hui.isoformat()} "
                f"et {RAPPEL_MAX_JOURS} jours plus tard)"
            )
        motif = self._motif(motif)
        with self._sessions.begin() as db:
            uid = self._session(db, session_id).utilisatrice_id
            rappel = Rappel(utilisatrice_id=uid, a_faire_le=date, motif_chiffre=b"")
            db.add(rappel)
            db.flush()
            rappel.motif_chiffre = self._chiffreur.chiffrer(
                motif, self._contexte(uid, f"rappel:{rappel.id}")
            )
            return RappelProgramme(rappel_id=str(rappel.id), date=date)

    def _transfert(
        self, session_id: str, type: Literal["humain", "urgence"], motif: str | None
    ) -> Transfert:
        with self._sessions.begin() as db:
            s = self._session(db, session_id)
            t = Transfert(utilisatrice_id=s.utilisatrice_id, session_id=s.id, type=type)
            db.add(t)
            db.flush()
            if motif is not None:
                t.motif_chiffre = self._chiffreur.chiffrer(
                    motif, self._contexte(s.utilisatrice_id, f"transfert:{t.id}")
                )
            return t

    def transferer_humain(self, session_id: str, motif: str) -> TransfertDemande:
        t = self._transfert(session_id, "humain", self._motif(motif))
        return TransfertDemande(transfert_id=str(t.id), type="humain", etat=t.etat)

    def urgence(self, session_id: str) -> UrgenceDeclenchee:
        t = self._transfert(session_id, "urgence", None)
        u = self._catalogue.urgence
        return UrgenceDeclenchee(
            transfert_id=str(t.id),
            type="urgence",
            etat=t.etat,
            numero=u.numero,
            libelle_fr=u.libelle_fr,
            libelle_darija=u.libelle_darija,
        )

    def effacer_dossier(self, session_id: str) -> DossierEfface:
        with self._sessions.begin() as db:
            uid = self._session(db, session_id).utilisatrice_id
            db.execute(delete(Utilisatrice).where(Utilisatrice.id == uid))  # cascade en base
            db.add(JournalAudit(action="effacement_dossier"))
        return DossierEfface(efface=True)
