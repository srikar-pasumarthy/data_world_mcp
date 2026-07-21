"""Async REST client for the data.world public API."""

from __future__ import annotations

import os
from typing import Any

import httpx

DEFAULT_BASE = "https://api.data.world/v0"
DEFAULT_TIMEOUT = 30.0


class DataWorldError(RuntimeError):
    def __init__(self, status: int, body: Any):
        super().__init__(f"data.world API error {status}: {body}")
        self.status = status
        self.body = body


class DataWorldClient:
    def __init__(self, token: str | None = None, base_url: str | None = None):
        token = token or os.environ.get("DATA_WORLD_TOKEN") or os.environ.get("DW_AUTH_TOKEN")
        if not token or token == "REPLACE_VIA_APP_SETTINGS_OR_SECRET":
            raise RuntimeError(
                "DATA_WORLD_TOKEN env var is not set. Provision a data.world API "
                "token (https://data.world > Settings > Advanced) and configure it "
                "as an App env var or Databricks secret."
            )
        self._token = token
        self._base = (base_url or os.environ.get("DATA_WORLD_API_BASE") or DEFAULT_BASE).rstrip("/")
        self._client = httpx.AsyncClient(
            timeout=DEFAULT_TIMEOUT,
            headers={
                "Authorization": f"Bearer {self._token}",
                "Accept": "application/json",
                "User-Agent": "data-world-mcp/0.1",
            },
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        json: Any = None,
        data: Any = None,
        accept: str | None = None,
    ) -> Any:
        url = path if path.startswith("http") else f"{self._base}{path}"
        headers = {"Accept": accept} if accept else None
        resp = await self._client.request(
            method, url, params=params, json=json, data=data, headers=headers
        )
        if resp.status_code >= 400:
            try:
                body: Any = resp.json()
            except Exception:
                body = resp.text
            raise DataWorldError(resp.status_code, body)
        ctype = resp.headers.get("content-type", "")
        if "application/json" in ctype:
            return resp.json()
        return resp.text

    # ---------- Identity ----------
    async def get_user(self) -> dict:
        return await self._request("GET", "/user")

    # ---------- Datasets & projects ----------
    async def get_dataset(self, owner: str, dataset_id: str) -> dict:
        return await self._request("GET", f"/datasets/{owner}/{dataset_id}")

    async def list_my_datasets(self, limit: int = 25) -> dict:
        return await self._request("GET", "/user/datasets/own", params={"limit": limit})

    async def list_contributing_datasets(self, limit: int = 25) -> dict:
        return await self._request("GET", "/user/datasets/contributing", params={"limit": limit})

    async def get_project(self, owner: str, project_id: str) -> dict:
        return await self._request("GET", f"/projects/{owner}/{project_id}")

    # ---------- Query ----------
    async def run_sql(self, owner: str, dataset_id: str, query: str) -> Any:
        return await self._request(
            "POST",
            f"/sql/{owner}/{dataset_id}",
            json={"query": query},
            accept="application/json",
        )

    async def run_sparql(self, owner: str, dataset_id: str, query: str) -> Any:
        return await self._request(
            "POST",
            f"/sparql/{owner}/{dataset_id}",
            json={"query": query},
            accept="application/sparql-results+json",
        )

    # ---------- Catalog & metadata ----------
    async def get_metadata_properties(
        self, owner: str, category_label: str | None = None, type_label: str | None = None
    ) -> Any:
        params = {}
        if category_label:
            params["categorylabel"] = category_label
        if type_label:
            params["typelabel"] = type_label
        return await self._request("GET", f"/properties/{owner}", params=params or None)

    async def search_public_catalog(
        self,
        query: str,
        limit: int = 25,
        category: str | None = None,
    ) -> dict:
        """Search the public data.world catalog (POST /v0/search).

        Server returns {"count": int, "records": [{category, owner, id, title,
        description, resourceLink, numLikes, created, updated}, ...]}.
        Filtering is applied client-side because the endpoint only supports
        the `query` field; `category` here just slices the response.
        """
        raw = await self._request("POST", "/search", json={"query": query})
        records = raw.get("records", []) if isinstance(raw, dict) else []
        if category:
            records = [r for r in records if r.get("category") == category]
        return {
            "total_matches": raw.get("count", len(records)),
            "returned": min(len(records), limit),
            "records": records[:limit],
        }

    # ---------- Business glossary (CSV-backed) ----------
    async def lookup_term(
        self, term: str, glossary_owner: str, glossary_dataset: str
    ) -> dict:
        """Look up a term in a CSV-backed business glossary dataset.

        The glossary dataset must contain a file named `business_glossary.csv`
        (or `business_glossary` as the resulting table) with at minimum a
        `term` column and ideally `aliases`, `definition`, `formula`,
        `canonical_table`, `owner`, `last_reviewed`, `notes`.
        """
        safe = term.replace("'", "''")
        sql = (
            "SELECT term, aliases, definition, formula, canonical_table, "
            "owner, last_reviewed, notes "
            "FROM business_glossary "
            f"WHERE LOWER(term) = LOWER('{safe}') "
            f"   OR LOWER(aliases) LIKE LOWER('%{safe}%') "
            "LIMIT 1"
        )
        rows = await self.run_sql(glossary_owner, glossary_dataset, sql)
        if isinstance(rows, list) and rows:
            row = rows[0]
            row["_source"] = f"https://data.world/{glossary_owner}/{glossary_dataset}"
            return {"found": True, **row}
        return {
            "found": False,
            "term_searched": term,
            "hint": (
                f"No glossary entry for '{term}'. Browse the full glossary at "
                f"https://data.world/{glossary_owner}/{glossary_dataset}, "
                "or use search_catalog/list_my_datasets to find related assets."
            ),
        }

    # ---------- Insights ----------
    async def create_insight(
        self,
        owner: str,
        project_id: str,
        title: str,
        description: str,
        embed_url: str | None = None,
        image_url: str | None = None,
        source_link: str | None = None,
    ) -> dict:
        body: dict = {"title": title, "description": description}
        if embed_url:
            body["body"] = {"embedUrl": embed_url}
        elif image_url:
            body["body"] = {"imageUrl": image_url}
        if source_link:
            body["sourceLink"] = source_link
        return await self._request("POST", f"/insights/{owner}/{project_id}", json=body)
