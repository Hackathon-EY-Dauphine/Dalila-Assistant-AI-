"""securite et roles : journal des acces, blocage du code, role SQL des statistiques

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-13 10:00:00

Le rôle ``sawti_stats_lecture`` (sans connexion) ne voit que le schéma ``stats``. Les routes
de l'écran ministère font ``SET LOCAL ROLE sawti_stats_lecture`` : même une requête
fautive ne pourrait pas lire ``dossier``.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ROLE = "sawti_stats_lecture"


def upgrade() -> None:
    op.add_column(
        "utilisatrice",
        sa.Column("essais_code", sa.Integer(), server_default="0", nullable=False),
        schema="dossier",
    )
    op.add_column(
        "utilisatrice",
        sa.Column("bloque_jusqua", sa.DateTime(timezone=True), nullable=True),
        schema="dossier",
    )
    op.add_column(
        "journal_audit", sa.Column("role", sa.String(length=20), nullable=True), schema="dossier"
    )
    op.add_column(
        "journal_audit", sa.Column("cible", sa.String(length=36), nullable=True), schema="dossier"
    )

    # Rôle SQL de lecture des statistiques (les rôles sont communs à tout le serveur).
    op.execute(
        f"""
        DO $$ BEGIN
          IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ROLE}') THEN
            CREATE ROLE {ROLE} NOLOGIN;
          END IF;
        END $$
        """
    )
    op.execute(f"REVOKE ALL ON SCHEMA dossier FROM {ROLE}")
    op.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA dossier FROM {ROLE}")
    op.execute(f"GRANT USAGE ON SCHEMA stats TO {ROLE}")
    op.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA stats TO {ROLE}")
    op.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA stats GRANT SELECT ON TABLES TO {ROLE}")
    # Le compte de l'API doit pouvoir endosser ce rôle (inutile, mais sans effet, s'il est
    # super-utilisateur).
    op.execute(f"GRANT {ROLE} TO CURRENT_USER")


def downgrade() -> None:
    op.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA stats REVOKE SELECT ON TABLES FROM {ROLE}")
    op.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA stats FROM {ROLE}")
    op.execute(f"REVOKE ALL ON SCHEMA stats FROM {ROLE}")
    # Le rôle peut avoir des droits dans une autre base du serveur (ex. sawti_test) :
    # on ne le supprime que s'il n'en a plus nulle part.
    op.execute(
        f"""
        DO $$ BEGIN
          DROP ROLE IF EXISTS {ROLE};
        EXCEPTION WHEN dependent_objects_still_exist THEN
          RAISE NOTICE 'rôle {ROLE} gardé : encore utilisé dans une autre base';
        END $$
        """
    )
    op.drop_column("journal_audit", "cible", schema="dossier")
    op.drop_column("journal_audit", "role", schema="dossier")
    op.drop_column("utilisatrice", "bloque_jusqua", schema="dossier")
    op.drop_column("utilisatrice", "essais_code", schema="dossier")
