"""Point d'entrée FastAPI : routes HTTP et WebSocket d'appel (/ws/call)."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Request
from pydantic import BaseModel
from sqlalchemy import create_engine, text

from sawti import __version__
from sawti.appli import prechauffer_voix
from sawti.appli import routeur as routeur_appli
from sawti.config import Settings, get_settings
from sawti.documents import routeur as routeur_documents
from sawti.dossier.routes import routeur as routeur_dossier
from sawti.stats.routes import routeur as routeur_stats
from sawti.voice.appel import routeur as routeur_appel

PURGE_TOUTES_LES_S = 3600


async def purge_periodique(settings: Settings) -> None:
    """Purge des textes ASR et des photos au-delà de leur durée de conservation."""
    from sawti.dossier.db import fabrique_sessions
    from sawti.dossier.purge import purger

    log = logging.getLogger("sawti.purge")
    sessions = fabrique_sessions(settings.database_url) if settings.database_url else None
    while True:
        try:
            r = await asyncio.to_thread(purger, settings, sessions)
            if r.textes_asr or r.photos:
                log.info("purge : %d texte(s) ASR, %d photo(s)", r.textes_asr, r.photos)
        except Exception:
            log.exception("purge en échec, nouvel essai dans une heure")
        await asyncio.sleep(PURGE_TOUTES_LES_S)


@asynccontextmanager
async def demarrage(app: FastAPI) -> AsyncIterator[None]:
    """Charge la passerelle voix (modèles, TTS, agent) une fois pour toute l'API."""
    from sawti.voice.services import demarrer_voix

    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    purge = asyncio.create_task(purge_periodique(settings))
    try:
        async with AsyncExitStack() as pile:
            app.state.voix = await demarrer_voix(settings, pile)
            if app.state.voix.tts is not None:  # phrases de l'application, en tâche de fond
                prechauffage = asyncio.create_task(prechauffer_voix(app.state.voix.tts))
                pile.callback(prechauffage.cancel)
            yield
    finally:
        purge.cancel()


app = FastAPI(title="Dalila", version=__version__, lifespan=demarrage)
app.include_router(routeur_appel)
app.include_router(routeur_stats)
app.include_router(routeur_documents)
app.include_router(routeur_dossier)
app.include_router(routeur_appli)

ComponentState = Literal["ok", "error", "not_configured", "not_loaded"]


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    db: ComponentState
    llm: ComponentState
    asr: ComponentState


def _check_db(url: str) -> ComponentState:
    engine = create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 2})
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return "ok"
    except Exception:
        return "error"
    finally:
        engine.dispose()


def _check_llm(settings: Settings) -> ComponentState:
    # Phase 0 : on vérifie seulement la configuration, sans appel réseau.
    if settings.sawti_llm_backend == "compatible":
        return "ok" if settings.sawti_llm_url and settings.sawti_llm_model else "not_configured"
    return "ok" if settings.anthropic_api_key else "not_configured"


@app.get("/health", response_model=HealthResponse)
async def health(
    request: Request, settings: Annotated[Settings, Depends(get_settings)]
) -> HealthResponse:
    db: ComponentState = (
        await asyncio.to_thread(_check_db, settings.database_url)
        if settings.database_url
        else "not_configured"
    )
    llm = _check_llm(settings)
    voix = getattr(request.app.state, "voix", None)
    asr: ComponentState = "ok" if voix is not None and voix.asr is not None else "not_loaded"
    return HealthResponse(
        status="ok" if db == "ok" else "degraded",
        version=__version__,
        db=db,
        llm=llm,
        asr=asr,
    )
