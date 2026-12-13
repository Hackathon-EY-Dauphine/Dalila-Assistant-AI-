"""Logique de mcp-dossier : situation, rappels, transferts, urgence, effacement.

Les valeurs sensibles sont chiffrées avant d'entrer en base. Le ``session_id`` est fourni
par la boucle d'agent, jamais choisi par le LLM.

Hors outils MCP (appelé par le code de l'API, jamais par le LLM) : ouverture de session,
consentement, code à 4 chiffres, lecture du dossier par l'utilisatrice (journalisée).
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
from sawti.dossier.crypto import Chiffreur, hacher_code, hmac_telephone, verifier_code
from sawti.dossier.models import (
    Consentement,
    DroitTrouve,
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


class ConsentementLu(BaseModel):
    version_texte: str
    horodatage: dt.datetime


class DroitLu(BaseModel):
    droit_id: str
    statut: str
    regle_version: dt.date


class RappelLu(BaseModel):
    date: dt.date
    motif: str
    etat: str


class DossierLu(BaseModel):
    """Ce que l'utilisatrice voit de son dossier, après son code."""

    situation: dict[str, bool | int | str]
    droits: list[DroitLu]
    rappels: list[RappelLu]
    consentement: ConsentementLu | None


class EntreeJournal(BaseModel):
    action: str
    role: str | None
    cible: str | None
    horodatage: dt.datetime


class CodeRefuse(Exception):
    """Numéro inconnu ou code faux : même réponse dans les deux cas."""


class CodeBloque(Exception):
    """Trop d'essais faux d'affilée : réessayer plus tard."""


# ----------------------------------------------------------------------------- service


class DossierService:
    def __init__(
        self,
        sessions: sessionmaker[Session],
        chiffreur: Chiffreur,
        hmac_secret: str | None,
        catalogue: Catalogue,
        aujourd_hui: Callable[[], dt.date] = dt.date.today,
        essais_code_max: int = 5,
        blocage_code: dt.timedelta = dt.timedelta(minutes=15),
    ) -> None:
        self._sessions = sessions
        self._chiffreur = chiffreur
        self._hmac_secret = hmac_secret
        self._catalogue = catalogue
        self._aujourd_hui = aujourd_hui
        self._essais_max = essais_code_max
        self._blocage = blocage_code
        self._leurre: str | None = None  # empreinte d'un code factice (temps constant)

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

    def consentement_a_jour(self, session_id: str, version: str) -> bool:
        """A-t-elle déjà accepté CETTE version du texte de consentement ?"""
        with self._sessions() as db:
            uid = self._session(db, session_id).utilisatrice_id
            trouve = db.scalar(
                select(Consentement.id).where(
                    Consentement.utilisatrice_id == uid, Consentement.version_texte == version
                )
            )
            return trouve is not None

    def enregistrer_consentement(self, session_id: str, version: str) -> ConsentementLu:
        """Oui oral, horodaté avec la version du texte lu. Aucun audio n'est gardé."""
        with self._sessions.begin() as db:
            uid = self._session(db, session_id).utilisatrice_id
            c = Consentement(utilisatrice_id=uid, version_texte=version, audio_ref=None)
            db.add(c)
            db.flush()
            return ConsentementLu(version_texte=c.version_texte, horodatage=c.horodatage)

    def definir_code(self, session_id: str, code: str) -> None:
        """Code à 4 chiffres choisi par l'utilisatrice (haché, jamais gardé en clair)."""
        empreinte = hacher_code(code, self._hmac_secret)  # ValueError si pas 4 chiffres
        with self._sessions.begin() as db:
            u = db.get(Utilisatrice, self._session(db, session_id).utilisatrice_id)
            if u is None:
                raise Refus("session inconnue")
            u.code_hash, u.essais_code, u.bloque_jusqua = empreinte, 0, None

    def proteger_par_code(self, telephone: str, code: str) -> None:
        """Premier code d'un dossier qui n'en a pas (application mobile, après un appel).

        Refusé si le dossier a déjà un code : on ne remplace jamais le code de quelqu'un.
        """
        empreinte_code = hacher_code(code, self._hmac_secret)  # ValueError si pas 4 chiffres
        try:
            empreinte = hmac_telephone(telephone, self._hmac_secret)
        except ValueError:
            raise Refus("dossier inconnu") from None
        with self._sessions.begin() as db:
            u = db.scalar(select(Utilisatrice).where(Utilisatrice.hmac_telephone == empreinte))
            if u is None:
                raise Refus("dossier inconnu")
            if u.code_hash is not None:
                raise Refus("ce dossier a déjà un code")
            u.code_hash, u.essais_code, u.bloque_jusqua = empreinte_code, 0, None
            db.add(JournalAudit(action="code_choisi", role="utilisatrice", cible=str(u.id)))

    def lire_dossier(self, telephone: str, code: str, role: str = "utilisatrice") -> DossierLu:
        """Son dossier, en clair, après son code. Chaque lecture et chaque échec est journalisé.

        Après ``essais_code_max`` codes faux d'affilée, le dossier est bloqué ``blocage_code``.
        """
        return self._avec_code(
            telephone, code, role, "lecture_dossier", lambda db, uid: self._dossier(db, uid)
        )

    def verifier_acces(self, telephone: str, code: str) -> None:
        """Bon code (mêmes essais limités que la lecture) : elle peut reprendre son dossier."""
        self._avec_code(telephone, code, "utilisatrice", "reprise_appel", lambda db, uid: None)

    def effacer_par_code(self, telephone: str, code: str) -> DossierEfface:
        """« Efface tout » depuis l'application : même effacement qu'à la voix, après son code."""

        def effacer(db: Session, uid: uuid.UUID) -> DossierEfface:
            db.execute(delete(Utilisatrice).where(Utilisatrice.id == uid))
            db.add(JournalAudit(action="effacement_dossier", role="utilisatrice"))
            return DossierEfface(efface=True)

        # Le journal de l'accès cite le dossier ; il disparaît avec lui (cible effacée ensuite).
        return self._avec_code(telephone, code, "utilisatrice", None, effacer)

    def _avec_code[T](
        self,
        telephone: str,
        code: str,
        role: str,
        action: str | None,
        faire: Callable[[Session, uuid.UUID], T],
    ) -> T:
        maintenant = dt.datetime.now(dt.UTC)
        try:
            empreinte = hmac_telephone(telephone, self._hmac_secret)
        except ValueError:
            raise CodeRefuse from None
        with self._sessions.begin() as db:
            u = db.scalar(select(Utilisatrice).where(Utilisatrice.hmac_telephone == empreinte))
            if u is None or u.code_hash is None:
                # Même travail qu'un vrai essai : la réponse ne trahit pas un numéro inconnu.
                verifier_code(code, self._empreinte_leurre(), self._hmac_secret)
                raise CodeRefuse
            if u.bloque_jusqua is not None and u.bloque_jusqua > maintenant:
                raise CodeBloque
            if verifier_code(code, u.code_hash, self._hmac_secret):
                u.essais_code, u.bloque_jusqua = 0, None
                u.derniere_activite = maintenant
                if action is not None:
                    db.add(JournalAudit(action=action, role=role, cible=str(u.id)))
                return faire(db, u.id)
            u.essais_code += 1
            if u.essais_code >= self._essais_max:
                u.essais_code, u.bloque_jusqua = 0, maintenant + self._blocage
            db.add(JournalAudit(action="echec_code", role=role, cible=str(u.id)))
        raise CodeRefuse  # après le commit : l'essai faux reste compté

    def journal(self, limite: int = 200) -> list[EntreeJournal]:
        with self._sessions() as db:
            lignes = db.scalars(
                select(JournalAudit).order_by(JournalAudit.horodatage.desc()).limit(limite)
            )
            return [
                EntreeJournal(action=j.action, role=j.role, cible=j.cible, horodatage=j.horodatage)
                for j in lignes
            ]

    # -- aides ------------------------------------------------------------------------

    def _empreinte_leurre(self) -> str:
        if self._leurre is None:
            self._leurre = hacher_code("0000", self._hmac_secret)
        return self._leurre

    def _dossier(self, db: Session, uid: uuid.UUID) -> DossierLu:
        situation = {
            ligne.cle: self._chiffreur.dechiffrer(
                ligne.valeur_chiffre, self._contexte(uid, f"situation:{ligne.cle}")
            )
            for ligne in db.scalars(select(Situation).where(Situation.utilisatrice_id == uid))
            if ligne.confirmee
        }
        droits = [
            DroitLu(droit_id=d.droit_id, statut=d.statut, regle_version=d.regle_version)
            for d in db.scalars(select(DroitTrouve).where(DroitTrouve.utilisatrice_id == uid))
        ]
        rappels = [
            RappelLu(
                date=r.a_faire_le,
                motif=self._chiffreur.dechiffrer(
                    r.motif_chiffre, self._contexte(uid, f"rappel:{r.id}")
                ),
                etat=r.etat,
            )
            for r in db.scalars(
                select(Rappel).where(Rappel.utilisatrice_id == uid).order_by(Rappel.a_faire_le)
            )
        ]
        c = db.scalar(
            select(Consentement)
            .where(Consentement.utilisatrice_id == uid)
            .order_by(Consentement.horodatage.desc())
            .limit(1)
        )
        consentement = (
            ConsentementLu(version_texte=c.version_texte, horodatage=c.horodatage) if c else None
        )
        return DossierLu(
            situation=situation, droits=droits, rappels=rappels, consentement=consentement
        )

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
            # Trace sans cible : rien ne dit QUI a été effacé.
            db.add(JournalAudit(action="effacement_dossier", role="utilisatrice"))
        return DossierEfface(efface=True)
