from alembic import context
from sqlalchemy import create_engine

from sawti.config import get_settings
from sawti.dossier.models import Base

target_metadata = Base.metadata


def _url() -> str:
    url = context.config.get_main_option("sqlalchemy.url") or get_settings().database_url
    if not url:
        raise RuntimeError("DATABASE_URL n'est pas défini")
    return url


def _options() -> dict[str, object]:
    return {"target_metadata": target_metadata, "include_schemas": True, "compare_type": True}


if context.is_offline_mode():
    context.configure(url=_url(), literal_binds=True, **_options())
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(_url())
    with engine.connect() as connection:
        context.configure(connection=connection, **_options())
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()
