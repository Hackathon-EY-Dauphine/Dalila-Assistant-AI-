import pytest

from mcp_servers.rules import Catalogue, charger_catalogue


@pytest.fixture(scope="session")
def catalogue() -> Catalogue:
    return charger_catalogue()
