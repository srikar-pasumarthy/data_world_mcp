"""Create UC schema + churn/MRR tables so Genie Code can query them natively.

Uses the same generators as scripts/seed_glossary_demo.py so the numbers in UC
match the numbers in the data.world customer-metrics-demo dataset.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time

from seed_glossary_demo import gen_churn_monthly, gen_mrr_monthly

PROFILE = "srikar.pasumarthy"
WAREHOUSE = "8b8039ad2af66ae2"  # Serverless Starter
CATALOG = "srikar_demo_workspace_catalog"
SCHEMA = "glossary_demo"


def run_sql(statement: str) -> dict:
    payload = json.dumps(
        {"statement": statement, "warehouse_id": WAREHOUSE, "wait_timeout": "30s"}
    )
    result = subprocess.run(
        ["databricks", "api", "post", "/api/2.0/sql/statements", "-p", PROFILE, "--json", payload],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if result.returncode != 0:
        raise RuntimeError(f"sql cli failed: {result.stderr or result.stdout}")
    return json.loads(result.stdout)


def expect_ok(resp: dict, label: str) -> None:
    state = resp.get("status", {}).get("state")
    if state != "SUCCEEDED":
        raise RuntimeError(f"{label} -> {state}: {json.dumps(resp.get('status'), indent=2)}")
    print(f"  OK  {label}")


def sql_str(v) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, str):
        return "'" + v.replace("'", "''") + "'"
    return str(v)


def chunked(rows: list[dict], size: int):
    for i in range(0, len(rows), size):
        yield rows[i : i + size]


def insert_rows(table: str, rows: list[dict], columns: list[str], chunk_size: int = 30) -> None:
    for chunk in chunked(rows, chunk_size):
        values_clauses = []
        for r in chunk:
            vals = ", ".join(sql_str(r[c]) for c in columns)
            values_clauses.append(f"({vals})")
        stmt = (
            f"INSERT INTO {CATALOG}.{SCHEMA}.{table} ({', '.join(columns)}) "
            f"VALUES {', '.join(values_clauses)}"
        )
        expect_ok(run_sql(stmt), f"insert {len(chunk)} rows into {table}")


def main() -> int:
    print(f"[1/6] schema {CATALOG}.{SCHEMA}")
    expect_ok(run_sql(f"CREATE SCHEMA IF NOT EXISTS {CATALOG}.{SCHEMA} COMMENT 'Demo data for data.world glossary-driven Genie Code flow'"), "create schema")

    print(f"[2/6] reset {CATALOG}.{SCHEMA}.customer_churn_monthly")
    expect_ok(run_sql(f"DROP TABLE IF EXISTS {CATALOG}.{SCHEMA}.customer_churn_monthly"), "drop churn")
    expect_ok(
        run_sql(
            f"""CREATE TABLE {CATALOG}.{SCHEMA}.customer_churn_monthly (
                month STRING,
                segment STRING,
                active_customers BIGINT,
                churned_customers BIGINT,
                new_customers BIGINT,
                ending_active_customers BIGINT,
                churn_rate DOUBLE
            ) USING DELTA
            COMMENT 'Monthly churn snapshot by segment. Defined in data.world business glossary (term=Customer Churn).'"""
        ),
        "create churn table",
    )

    print("[3/6] insert churn rows")
    churn_rows = gen_churn_monthly()
    insert_rows(
        "customer_churn_monthly",
        churn_rows,
        ["month", "segment", "active_customers", "churned_customers",
         "new_customers", "ending_active_customers", "churn_rate"],
    )

    print(f"[4/6] reset {CATALOG}.{SCHEMA}.subscription_mrr_monthly")
    expect_ok(run_sql(f"DROP TABLE IF EXISTS {CATALOG}.{SCHEMA}.subscription_mrr_monthly"), "drop mrr")
    expect_ok(
        run_sql(
            f"""CREATE TABLE {CATALOG}.{SCHEMA}.subscription_mrr_monthly (
                month STRING,
                segment STRING,
                new_mrr DOUBLE,
                expansion_mrr DOUBLE,
                contraction_mrr DOUBLE,
                churned_mrr DOUBLE,
                ending_mrr DOUBLE
            ) USING DELTA
            COMMENT 'Monthly MRR movement by segment. Defined in data.world business glossary (term=Monthly Recurring Revenue).'"""
        ),
        "create mrr table",
    )

    print("[5/6] insert MRR rows")
    mrr_rows = gen_mrr_monthly()
    insert_rows(
        "subscription_mrr_monthly",
        mrr_rows,
        ["month", "segment", "new_mrr", "expansion_mrr",
         "contraction_mrr", "churned_mrr", "ending_mrr"],
    )

    print("[6/6] verify counts")
    for table, expected in (("customer_churn_monthly", len(churn_rows)),
                            ("subscription_mrr_monthly", len(mrr_rows))):
        resp = run_sql(f"SELECT COUNT(*) AS n FROM {CATALOG}.{SCHEMA}.{table}")
        actual = int(resp["result"]["data_array"][0][0])
        ok = "OK" if actual == expected else "MISMATCH"
        print(f"  {ok}  {table}: {actual} rows (expected {expected})")

    print()
    print(f"UC tables ready at {CATALOG}.{SCHEMA}.{{customer_churn_monthly, subscription_mrr_monthly}}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
