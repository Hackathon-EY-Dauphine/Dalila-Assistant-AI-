"""Rôles du personnel (PLAN_SAWTI.md §3.9) : un jeton par rôle, « Authorization: Bearer … ».

| Rôle       | Voit                                                     |
|------------|----------------------------------------------------------|
| relais     | (phase suivante) les transferts à traiter                |
| juriste    | la file des questions sans fiche (catalogue)            |
| ministere  | les agrégats anonymes, schéma ``stats`` seulement        |
| admin      | tout ce qui précède + le journal des accès (sans contenu) |

Aucun rôle du personnel n'ouvre un dossier : seule l'utilisatrice le lit, avec son numéro
et son code à 4 chiffres (``GET /api/me/dossier``). Un rôle sans jeton configuré est fermé.
Démo : jetons statiques dans .env ; production : SSO de l'administration.
"""

from __future__ import annotations

import hmac
from collections.abc import Callable
from typing import Annotated, Literal, get_args

from fastapi import Depends, Header, HTTPException

from sawti.config import Settings, get_settings

Role = Literal["relais", "juriste", "ministere", "admin"]
ROLES: tuple[Role, ...] = get_args(Role)


def role_du_jeton(jeton: str, settings: Settings) -> Role | None:
    """Compare à temps constant avec chaque jeton configuré."""
    trouve: Role | None = None
    for role in ROLES:
        secret = getattr(settings, f"sawti_jeton_{role}")
        if secret is None or not secret.get_secret_value():
            continue
        if hmac.compare_digest(jeton.encode(), secret.get_secret_value().encode()):
            trouve = role
    return trouve


def exiger_role(*autorises: Role) -> Callable[..., Role]:
    """Dépendance FastAPI : 401 sans jeton valable, 403 si le rôle n'est pas autorisé ici."""

    def dependance(
        settings: Annotated[Settings, Depends(get_settings)],
        authorization: Annotated[str | None, Header()] = None,
    ) -> Role:
        schema, _, jeton = (authorization or "").partition(" ")
        role = role_du_jeton(jeton.strip(), settings) if schema.lower() == "bearer" else None
        if role is None:
            raise HTTPException(
                401, "jeton d'accès manquant ou invalide", headers={"WWW-Authenticate": "Bearer"}
            )
        if role not in autorises:
            raise HTTPException(403, f"rôle « {role} » non autorisé ici")
        return role

    return dependance
