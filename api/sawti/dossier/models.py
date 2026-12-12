"""Tables (PLAN_SAWTI.md §3.10). Deux schémas séparés dès le départ :

- ``dossier`` : données des utilisatrices, colonnes sensibles chiffrées (``*_chiffre``).
- ``stats``   : événements anonymes, aucune clé vers ``dossier``.

Toute suppression d'une utilisatrice part en cascade (« efface tout »).
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    MetaData,
    String,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

Json = JSON().with_variant(JSONB(), "postgresql")


def _maintenant() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)


def _fk_utilisatrice() -> Any:
    return ForeignKey("dossier.utilisatrice.id", ondelete="CASCADE")


# ----------------------------------------------------------------------------- dossier


class Utilisatrice(Base):
    __tablename__ = "utilisatrice"
    __table_args__ = {"schema": "dossier"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    hmac_telephone: Mapped[str] = mapped_column(String(64), unique=True)
    code_hash: Mapped[str | None] = mapped_column(String(200))
    # Code à 4 chiffres : essais faux d'affilée, et blocage temporaire au-delà du maximum.
    essais_code: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    bloque_jusqua: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    cree_le: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_maintenant)
    derniere_activite: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_maintenant
    )


class Consentement(Base):
    __tablename__ = "consentement"
    __table_args__ = {"schema": "dossier"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    utilisatrice_id: Mapped[uuid.UUID] = mapped_column(_fk_utilisatrice(), index=True)
    version_texte: Mapped[str] = mapped_column(String(50))
    audio_ref: Mapped[str | None] = mapped_column(String(200))
    horodatage: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_maintenant)


class Situation(Base):
    __tablename__ = "situation"
    __table_args__ = {"schema": "dossier"}  # noqa: RUF012

    utilisatrice_id: Mapped[uuid.UUID] = mapped_column(_fk_utilisatrice(), primary_key=True)
    cle: Mapped[str] = mapped_column(String(50), primary_key=True)
    valeur_chiffre: Mapped[bytes] = mapped_column(LargeBinary)
    confirmee: Mapped[bool] = mapped_column(Boolean, default=True)
    maj_le: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_maintenant, onupdate=_maintenant
    )


class SessionAppel(Base):
    __tablename__ = "session"
    __table_args__ = {"schema": "dossier"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    utilisatrice_id: Mapped[uuid.UUID] = mapped_column(_fk_utilisatrice(), index=True)
    canal: Mapped[str] = mapped_column(String(20))
    debut: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_maintenant)
    fin: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


class Tour(Base):
    __tablename__ = "tour"
    __table_args__ = {"schema": "dossier"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("dossier.session.id", ondelete="CASCADE"), index=True
    )
    numero: Mapped[int] = mapped_column(Integer)
    texte_asr_chiffre: Mapped[bytes | None] = mapped_column(LargeBinary)  # purgé à 24 h
    reponse_chiffre: Mapped[bytes | None] = mapped_column(LargeBinary)
    appels_outils: Mapped[list[Any]] = mapped_column(Json, default=list)
    verdict_verificateur: Mapped[str | None] = mapped_column(String(50))
    latences_ms: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    cree_le: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_maintenant)


class DroitTrouve(Base):
    __tablename__ = "droit_trouve"
    __table_args__ = {"schema": "dossier"}  # noqa: RUF012

    utilisatrice_id: Mapped[uuid.UUID] = mapped_column(_fk_utilisatrice(), primary_key=True)
    droit_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    regle_version: Mapped[dt.date] = mapped_column(Date)
    statut: Mapped[str] = mapped_column(String(20))
    maj_le: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_maintenant, onupdate=_maintenant
    )


class Rappel(Base):
    __tablename__ = "rappel"
    __table_args__ = {"schema": "dossier"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    utilisatrice_id: Mapped[uuid.UUID] = mapped_column(_fk_utilisatrice(), index=True)
    a_faire_le: Mapped[dt.date] = mapped_column(Date)
    motif_chiffre: Mapped[bytes] = mapped_column(LargeBinary)
    etat: Mapped[str] = mapped_column(String(20), default="a_faire")
    cree_le: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_maintenant)


class Transfert(Base):
    """Passage de main à une personne (humain) ou au numéro d'urgence."""

    __tablename__ = "transfert"
    __table_args__ = {"schema": "dossier"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    utilisatrice_id: Mapped[uuid.UUID] = mapped_column(_fk_utilisatrice(), index=True)
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("dossier.session.id", ondelete="CASCADE")
    )
    type: Mapped[str] = mapped_column(String(20))  # humain | urgence
    motif_chiffre: Mapped[bytes | None] = mapped_column(LargeBinary)
    etat: Mapped[str] = mapped_column(String(20), default="a_traiter")
    cree_le: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_maintenant)


class JournalAudit(Base):
    """Journal des accès, sans contenu.

    ``role`` : qui a agi (utilisatrice, relais, juriste, ministere, admin, systeme).
    ``cible`` : id du dossier lu, pour une lecture ; vide pour un effacement (il ne reste
    alors aucune trace de qui a été effacé). Pas de clé étrangère : la trace survit au dossier.
    """

    __tablename__ = "journal_audit"
    __table_args__ = {"schema": "dossier"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    action: Mapped[str] = mapped_column(String(50))
    role: Mapped[str | None] = mapped_column(String(20))
    cible: Mapped[str | None] = mapped_column(String(36))
    horodatage: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_maintenant)


# ----------------------------------------------------------------------------- stats


class QuestionSansFiche(Base):
    __tablename__ = "question_sans_fiche"
    __table_args__ = {"schema": "stats"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    question_fr: Mapped[str] = mapped_column(String(1000))
    jour: Mapped[dt.date] = mapped_column(Date, server_default=func.current_date())


class Evenement(Base):
    __tablename__ = "evenement"
    __table_args__ = {"schema": "stats"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    type: Mapped[str] = mapped_column(String(50))
    droit_id: Mapped[str | None] = mapped_column(String(100))
    gouvernorat: Mapped[str | None] = mapped_column(String(50))
    tranche_age: Mapped[str | None] = mapped_column(String(20))
    jour: Mapped[dt.date] = mapped_column(Date, server_default=func.current_date())
