import datetime as dt
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from mcp_servers.dossier.service import DossierService
from mcp_servers.rules import Catalogue, charger_catalogue
from sawti.config import Settings
from sawti.dossier.crypto import Chiffreur

RACINE = Path(__file__).resolve().parents[1]
CLE_TEST = "cle-de-chiffrement-de-test"
HMAC_TEST = "secret-hmac-de-test"
AUJOURD_HUI = dt.date(2026, 12, 12)


JETONS = {
    "relais": "jeton-relais-test",
    "juriste": "jeton-juriste-test",
    "ministere": "jeton-ministere-test",
    "admin": "jeton-admin-test",
}


def entete(role: str) -> dict[str, str]:
    """En-tête d'un membre du personnel (jetons de test ci-dessus)."""
    return {"Authorization": f"Bearer {JETONS[role]}"}


@pytest.fixture
def roles() -> Iterator[Settings]:
    """L'API de test reconnaît les jetons de JETONS (aucune base configurée)."""
    from sawti.config import get_settings
    from sawti.main import app

    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        **{f"sawti_jeton_{r}": j for r, j in JETONS.items()},  # type: ignore[arg-type]
    )
    app.dependency_overrides[get_settings] = lambda: settings
    yield settings
    app.dependency_overrides.pop(get_settings, None)


@pytest.fixture(scope="session")
def catalogue() -> Catalogue:
    return charger_catalogue()


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


# ----------------------------------------------------------------------------- base de test


def _url_de_test() -> str | None:
    """SAWTI_TEST_DATABASE_URL, sinon DATABASE_URL (.env) avec la base 'sawti_test'."""
    if url := os.environ.get("SAWTI_TEST_DATABASE_URL"):
        return url
    base = Settings(_env_file=RACINE / ".env").database_url
    if not base:
        return None
    return make_url(base).set(database="sawti_test").render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def db_url() -> str:
    url = _url_de_test()
    obligatoire = os.environ.get("SAWTI_REQUIRE_DB") == "1"
    if url is None:
        if obligatoire:
            pytest.fail("aucune base de test configurée")
        pytest.skip("aucune base de test (DATABASE_URL ou SAWTI_TEST_DATABASE_URL)")
    nom = make_url(url).database
    admin = create_engine(make_url(url).set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as c:
            existe = c.scalar(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": nom})
            if not existe:
                c.execute(text(f'CREATE DATABASE "{nom}"'))
    except OperationalError as e:
        if obligatoire:
            raise
        pytest.skip(f"base de test injoignable ({e.__class__.__name__}) : lancer docker compose")
    finally:
        admin.dispose()

    cfg = Config(str(RACINE / "api" / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(cfg, "head")
    return url


@pytest.fixture
def sessions(db_url: str) -> Iterator[sessionmaker[Session]]:
    engine = create_engine(db_url)
    with engine.begin() as c:
        c.execute(
            text(
                "TRUNCATE dossier.utilisatrice, dossier.journal_audit, "
                "stats.evenement, stats.question_sans_fiche CASCADE"
            )
        )
    yield sessionmaker(engine, expire_on_commit=False)
    engine.dispose()


@pytest.fixture
def dossier(sessions: sessionmaker[Session], catalogue: Catalogue) -> DossierService:
    return DossierService(
        sessions=sessions,
        chiffreur=Chiffreur(CLE_TEST),
        hmac_secret=HMAC_TEST,
        catalogue=catalogue,
        aujourd_hui=lambda: AUJOURD_HUI,
    )
