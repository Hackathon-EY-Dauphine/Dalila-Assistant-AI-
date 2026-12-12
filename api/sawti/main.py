"""Point d'entrée FastAPI : routes HTTP (et, plus tard, WebSocket d'appel)."""

import asyncio
from typing import Annotated, Literal

from fastapi import Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import create_engine, text

from sawti import __version__
from sawti.config import Settings, get_settings

app = FastAPI(title="Sawti", version=__version__)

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
async def health(settings: Annotated[Settings, Depends(get_settings)]) -> HealthResponse:
    db: ComponentState = (
        await asyncio.to_thread(_check_db, settings.database_url)
        if settings.database_url
        else "not_configured"
    )
    llm = _check_llm(settings)
    asr: ComponentState = "not_loaded"  # branché en phase 4
    return HealthResponse(
        status="ok" if db == "ok" else "degraded",
        version=__version__,
        db=db,
        llm=llm,
        asr=asr,
    )
