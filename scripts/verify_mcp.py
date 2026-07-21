"""End-to-end verification: call run_sql through the deployed MCP server."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

APP_URL = "https://mcp-data-world-7474657144537237.aws.databricksapps.com"
MCP_URL = f"{APP_URL}/mcp"


def get_databricks_token(profile: str) -> str:
    out = subprocess.check_output(
        ["databricks", "auth", "token", "-p", profile], text=True
    )
    return json.loads(out)["access_token"]


def parse_sse(body: str) -> dict | None:
    """Pull the first JSON-RPC payload out of an SSE stream."""
    for line in body.splitlines():
        if line.startswith("data:"):
            payload = line[len("data:"):].strip()
            if payload and payload != "[DONE]":
                try:
                    return json.loads(payload)
                except json.JSONDecodeError:
                    pass
    return None


def post(url: str, body: dict, headers: dict) -> tuple[int, dict, str]:
    data = json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, dict(resp.headers), resp.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {}), (e.read().decode() if e.fp else "")


def main() -> int:
    db_token = get_databricks_token(os.environ.get("DATABRICKS_PROFILE", "srikar.pasumarthy"))
    base_headers = {
        "Authorization": f"Bearer {db_token}",
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }

    print(">> POST initialize")
    status, headers, body = post(
        MCP_URL,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "verify_mcp.py", "version": "0.1"},
            },
        },
        base_headers,
    )
    print(f"   status={status}")
    session_id = headers.get("Mcp-Session-Id") or headers.get("mcp-session-id")
    print(f"   session_id={session_id}")
    payload = parse_sse(body) or (json.loads(body) if body.strip().startswith("{") else {})
    print(f"   server_info={payload.get('result', {}).get('serverInfo')}")

    sess_headers = {**base_headers}
    if session_id:
        sess_headers["Mcp-Session-Id"] = session_id

    print(">> notifications/initialized")
    post(
        MCP_URL,
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        sess_headers,
    )

    print(">> tools/list")
    status, _, body = post(
        MCP_URL,
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        sess_headers,
    )
    payload = parse_sse(body) or json.loads(body)
    tools = [t["name"] for t in payload.get("result", {}).get("tools", [])]
    print(f"   tools registered ({len(tools)}): {tools}")

    print(">> tools/call run_sql")
    sql = (
        "SELECT region, SUM(revenue) AS total_revenue "
        "FROM mcp_demo_sales GROUP BY region ORDER BY total_revenue DESC"
    )
    status, _, body = post(
        MCP_URL,
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "run_sql",
                "arguments": {
                    "owner": "srikarpasumarthy",
                    "dataset_id": "mcp-demo-sales",
                    "query": sql,
                },
            },
        },
        sess_headers,
    )
    print(f"   status={status}")
    payload = parse_sse(body) or json.loads(body)
    print(f"   result: {json.dumps(payload.get('result'), indent=2)[:1000]}")

    print(">> tools/call lookup_term('churn') — the glossary demo flow")
    status, _, body = post(
        MCP_URL,
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "lookup_term", "arguments": {"term": "churn"}},
        },
        sess_headers,
    )
    print(f"   status={status}")
    payload = parse_sse(body) or json.loads(body)
    text = (payload.get("result", {}).get("content") or [{}])[0].get("text", "")
    try:
        body_obj = json.loads(text)
        if body_obj.get("found"):
            print(f"   term: {body_obj.get('term')}")
            print(f"   definition: {body_obj.get('definition')}")
            print(f"   formula: {body_obj.get('formula')}")
            print(f"   canonical_table: {body_obj.get('canonical_table')}")
            print(f"   owner: {body_obj.get('owner')}  reviewed: {body_obj.get('last_reviewed')}")
        else:
            print(f"   not found: {body_obj}")
    except Exception:
        print(f"   raw text: {text[:500]}")

    print(">> tools/call run_sql — Q1 2026 churn using the glossary-provided formula+table")
    status, _, body = post(
        MCP_URL,
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {
                "name": "run_sql",
                "arguments": {
                    "owner": "srikarpasumarthy",
                    "dataset_id": "customer-metrics-demo",
                    "query": (
                        "SELECT segment, ROUND(AVG(churn_rate)*100, 2) AS avg_churn_pct "
                        "FROM customer_churn_monthly "
                        "WHERE month >= '2026-01' AND month <= '2026-03' "
                        "GROUP BY segment ORDER BY avg_churn_pct DESC"
                    ),
                },
            },
        },
        sess_headers,
    )
    print(f"   status={status}")
    payload = parse_sse(body) or json.loads(body)
    text = (payload.get("result", {}).get("content") or [{}])[0].get("text", "")
    print(f"   rows: {text[:500]}")

    print(">> tools/call search_catalog (rewired to public /v0/search)")
    status, _, body = post(
        MCP_URL,
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "search_catalog",
                "arguments": {
                    "query": "US unemployment by state",
                    "limit": 3,
                    "category": "dataset",
                },
            },
        },
        sess_headers,
    )
    print(f"   status={status}")
    payload = parse_sse(body) or json.loads(body)
    text = (payload.get("result", {}).get("content") or [{}])[0].get("text", "")
    try:
        body_obj = json.loads(text)
        print(f"   total_matches={body_obj.get('total_matches')}  returned={body_obj.get('returned')}")
        for rec in body_obj.get("records", []):
            print(f"     - {rec.get('owner')}/{rec.get('id')}: {rec.get('title')}")
    except Exception:
        print(f"   raw text: {text[:500]}")

    return 0 if status == 200 else 1


if __name__ == "__main__":
    sys.exit(main())
