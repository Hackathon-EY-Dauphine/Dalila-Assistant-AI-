from fastapi.testclient import TestClient

from sawti.config import Settings, get_settings
from sawti.main import app


def _client(settings: Settings) -> TestClient:
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app)


def test_health_without_db_is_degraded() -> None:
    client = _client(
        Settings(
            _env_file=None, database_url=None, sawti_llm_backend="claude", anthropic_api_key=None
        )
    )
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "degraded"
    assert body["db"] == "not_configured"
    assert body["llm"] == "not_configured"
    assert body["asr"] == "not_loaded"


def test_health_reports_llm_configured() -> None:
    client = _client(Settings(_env_file=None, anthropic_api_key="sk-test"))  # type: ignore[arg-type]
    assert client.get("/health").json()["llm"] == "ok"


def test_health_unreachable_db_is_error() -> None:
    url = "postgresql+psycopg://sawti:x@127.0.0.1:1/sawti"
    client = _client(Settings(_env_file=None, database_url=url))
    assert client.get("/health").json()["db"] == "error"
