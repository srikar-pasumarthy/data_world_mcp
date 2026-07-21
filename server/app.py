"""FastAPI + FastMCP entrypoint for the data.world MCP server.

Runs as a Databricks App; the MCP HTTP transport is hosted at /mcp.
"""

from __future__ import annotations

import os
from pathlib import Path

import yaml
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastmcp import FastMCP

from server.tools import load_tools


def _load_env_file(filepath: str) -> None:
    p = Path(filepath)
    if not p.exists():
        return
    for line in p.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, _, value = line.partition("=")
        if key and value:
            os.environ.setdefault(key, value)


_load_env_file(".env")
_load_env_file(".env.local")


def _load_servername() -> str:
    cfg = Path("config.yaml")
    if cfg.exists():
        data = yaml.safe_load(cfg.read_text()) or {}
        return data.get("servername", "data-world-mcp")
    return "data-world-mcp"


mcp_server = FastMCP(name=_load_servername())
load_tools(mcp_server)

# Genie Code (and other Databricks AI surfaces) require a stateless MCP
# transport — no Mcp-Session-Id handshake.
# https://docs.databricks.com/aws/en/genie-code/mcp
mcp_asgi_app = mcp_server.http_app(stateless_http=True, json_response=True)

app = FastAPI(
    title="data.world MCP server",
    description="MCP server wrapping data.world catalog, glossary, and query APIs",
    version="0.1.0",
    lifespan=mcp_asgi_app.lifespan,
)


@app.get("/")
def root() -> dict:
    return {
        "service": "data-world-mcp",
        "mcp_endpoint": "/mcp",
        "health_endpoint": "/health",
    }


@app.get("/health")
def health() -> dict:
    token = os.environ.get("DATA_WORLD_TOKEN") or os.environ.get("DW_AUTH_TOKEN")
    return {
        "status": "ok",
        "data_world_token_configured": bool(token)
        and token != "REPLACE_VIA_APP_SETTINGS_OR_SECRET",
    }


combined_app = FastAPI(
    title="data.world MCP (combined)",
    routes=[*mcp_asgi_app.routes, *app.routes],
    lifespan=mcp_asgi_app.lifespan,
)

_workspace_host = os.environ.get("DATABRICKS_HOST", "")
_workspace_origin = (
    f"https://{_workspace_host}" if _workspace_host and not _workspace_host.startswith("http")
    else _workspace_host
)
_allowed_origins = [o for o in [
    _workspace_origin,
    "https://fevm-srikar-demo-workspace.cloud.databricks.com",
    "http://localhost:8000",
    "http://localhost:3000",
] if o]

combined_app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("DATABRICKS_APP_PORT", 8000))
    uvicorn.run(combined_app, host="0.0.0.0", port=port)
