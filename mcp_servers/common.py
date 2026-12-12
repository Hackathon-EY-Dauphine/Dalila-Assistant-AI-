"""Outils communs aux serveurs MCP."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Literal, cast

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings


class Refus(Exception):
    """Refus prévu (entrée hors liste, date invalide…). Le message est lu par l'agent."""


@contextmanager
def refus_en_erreur_outil() -> Iterator[None]:
    """Convertit un Refus en ToolError : l'agent reçoit le motif, pas une trace."""
    try:
        yield
    except Refus as e:
        raise ToolError(str(e)) from e


def lancer(serveur: MCPServer) -> None:
    """Lance un serveur selon SAWTI_MCP_TRANSPORT (stdio par défaut, ou streamable-http)."""
    transport = os.environ.get("SAWTI_MCP_TRANSPORT", "stdio")
    if transport == "stdio":
        serveur.run("stdio")
        return
    if transport != "streamable-http":
        raise ValueError(f"transport inconnu : {transport}")
    host = os.environ.get("SAWTI_MCP_HOST", "127.0.0.1")
    port = int(os.environ.get("SAWTI_MCP_PORT", "8000"))
    # Protection DNS rebinding : seuls ces en-têtes Host sont acceptés (ex. « mcp-dossier:8000 »).
    hotes = [
        h.strip() for h in os.environ.get("SAWTI_MCP_ALLOWED_HOSTS", "").split(",") if h.strip()
    ]
    securite = (
        TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=hotes)
        if hotes
        else None
    )
    serveur.run(
        cast(Literal["streamable-http"], transport),
        host=host,
        port=port,
        transport_security=securite,
    )
