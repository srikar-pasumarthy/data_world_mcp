"""MCP tools that wrap the data.world REST client."""

from __future__ import annotations

import os
from typing import Any

from server.data_world import DataWorldClient, DataWorldError


def _format_error(e: DataWorldError) -> dict:
    return {"success": False, "status": e.status, "error": e.body}


async def _with_client(fn):
    client = DataWorldClient()
    try:
        return await fn(client)
    except DataWorldError as e:
        return _format_error(e)
    finally:
        await client.aclose()


def load_tools(mcp):
    """Register every MCP tool with the FastMCP server instance."""

    @mcp.tool
    def health() -> dict:
        """Liveness check for the MCP server and configured data.world token."""
        token = os.environ.get("DATA_WORLD_TOKEN") or os.environ.get("DW_AUTH_TOKEN")
        token_set = bool(token) and token != "REPLACE_VIA_APP_SETTINGS_OR_SECRET"
        return {
            "status": "healthy",
            "service": "data-world-mcp",
            "data_world_token_configured": token_set,
            "data_world_base": os.environ.get("DATA_WORLD_API_BASE", "https://api.data.world/v0"),
        }

    # ---------- Identity ----------
    @mcp.tool
    async def whoami() -> dict:
        """Return the authenticated data.world user profile."""
        return await _with_client(lambda c: c.get_user())

    # ---------- Discovery ----------
    @mcp.tool
    async def list_my_datasets(limit: int = 25) -> dict:
        """List datasets owned by the authenticated user."""
        return await _with_client(lambda c: c.list_my_datasets(limit=limit))

    @mcp.tool
    async def list_contributing_datasets(limit: int = 25) -> dict:
        """List datasets the authenticated user contributes to (accessible)."""
        return await _with_client(lambda c: c.list_contributing_datasets(limit=limit))

    @mcp.tool
    async def get_dataset(owner: str, dataset_id: str) -> dict:
        """Get full metadata for a single dataset.

        Args:
            owner: data.world owner/agent id (e.g. "jonloyens")
            dataset_id: dataset slug (e.g. "an-intro-to-dataworld-dataset")
        """
        return await _with_client(lambda c: c.get_dataset(owner, dataset_id))

    # ---------- Business glossary (ground-truth term definitions) ----------
    @mcp.tool
    async def lookup_term(term: str) -> dict:
        """Look up the canonical definition, formula, source table, and owner
        of a business term from data.world's business glossary.

        Call this BEFORE answering any analytical question that uses
        business-specific terminology (churn, MRR, active customer, CAC, LTV,
        ACV, retention, etc.) so the organization's definition is applied
        rather than a generic one. The returned `canonical_table` is the
        authoritative source to query for the metric; the returned `formula`
        tells you how to compute it.

        Returns {"found": false, ...} if the term is not in the glossary —
        in that case, surface the gap to the user instead of guessing.
        """
        owner = os.environ.get("GLOSSARY_OWNER", "srikarpasumarthy")
        dataset = os.environ.get("GLOSSARY_DATASET", "business-glossary")
        return await _with_client(lambda c: c.lookup_term(term, owner, dataset))

    # ---------- Catalog discovery ----------
    @mcp.tool
    async def search_catalog(
        query: str,
        limit: int = 25,
        category: str | None = None,
    ) -> dict:
        """Search the public data.world catalog across all owners.

        Args:
            query: free-text query (e.g. "US unemployment by state")
            limit: max records to return from the full match set
            category: optional client-side filter on record category
                (common values: "dataset", "project", "insight", "file")

        Returns:
            {"total_matches": int, "returned": int, "records": [{...}, ...]}
            Each record has fields: category, owner, id, title, description,
            resourceLink, numLikes, created, updated.
        """
        return await _with_client(
            lambda c: c.search_public_catalog(query, limit=limit, category=category)
        )

    @mcp.tool
    async def list_metadata_properties(
        owner: str,
        category_label: str | None = None,
        type_label: str | None = None,
    ) -> dict:
        """List custom metadata properties registered under an owner. Returns
        an empty list if the owner has no custom catalog properties (typical
        on free-tier accounts).
        """
        return await _with_client(
            lambda c: c.get_metadata_properties(owner, category_label, type_label)
        )

    # ---------- Query ----------
    @mcp.tool
    async def run_sql(owner: str, dataset_id: str, query: str) -> Any:
        """Execute a SQL query against a data.world dataset or project.

        Args:
            owner: dataset owner
            dataset_id: dataset slug
            query: SQL query string (data.world SQL dialect)
        """
        return await _with_client(lambda c: c.run_sql(owner, dataset_id, query))

    @mcp.tool
    async def run_sparql(owner: str, dataset_id: str, query: str) -> Any:
        """Execute a SPARQL query against a data.world dataset.

        Args:
            owner: dataset owner
            dataset_id: dataset slug
            query: SPARQL query string
        """
        return await _with_client(lambda c: c.run_sparql(owner, dataset_id, query))

    # ---------- Capture findings ----------
    @mcp.tool
    async def create_insight(
        owner: str,
        project_id: str,
        title: str,
        description: str,
        embed_url: str | None = None,
        image_url: str | None = None,
        source_link: str | None = None,
    ) -> dict:
        """Persist a finding to a data.world project as an Insight so it shows
        up in the catalog for human review next session.

        Args:
            owner: project owner
            project_id: project slug
            title: short title
            description: markdown body describing the finding
            embed_url: optional URL to embed (chart, notebook, etc.)
            image_url: optional image URL (used if embed_url not provided)
            source_link: optional link back to source data/query
        """
        return await _with_client(
            lambda c: c.create_insight(
                owner, project_id, title, description, embed_url, image_url, source_link
            )
        )
