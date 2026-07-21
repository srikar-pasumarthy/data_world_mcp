"""Smoke tests that don't require a data.world token."""

import os

import pytest


def test_app_module_imports():
    os.environ.setdefault("DATA_WORLD_TOKEN", "smoke-test-placeholder")
    from server import app as app_module  # noqa: F401
    assert app_module.combined_app is not None
    assert app_module.mcp_server.name == "data-world-mcp"


def test_health_endpoint():
    os.environ["DATA_WORLD_TOKEN"] = "smoke-test-placeholder"
    from fastapi.testclient import TestClient
    from server.app import combined_app

    client = TestClient(combined_app)
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


@pytest.mark.asyncio
async def test_tools_are_registered():
    os.environ.setdefault("DATA_WORLD_TOKEN", "smoke-test-placeholder")
    from server.app import mcp_server

    tools = await mcp_server.get_tools()
    names = set(tools.keys()) if isinstance(tools, dict) else {t.name for t in tools}
    expected = {
        "health",
        "whoami",
        "list_my_datasets",
        "list_contributing_datasets",
        "get_dataset",
        "search_catalog",
        "list_metadata_properties",
        "lookup_term",
        "run_sql",
        "run_sparql",
        "create_insight",
    }
    missing = expected - names
    assert not missing, f"missing tools: {missing}"
    dropped = {"get_resource", "resolve_glossary_term", "sparql_catalog"}
    leftover = dropped & names
    assert not leftover, f"unexpectedly registered: {leftover}"
