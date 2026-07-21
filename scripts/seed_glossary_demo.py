"""Generate + upload the business glossary demo datasets to data.world.

Creates two datasets under the authenticated user:
  - business-glossary       (the term dictionary lookup_term reads)
  - customer-metrics-demo   (synthetic backing data for churn / MRR queries)

Idempotent: if a dataset already exists, files are overwritten.
"""

from __future__ import annotations

import csv
import io
import os
import random
import sys
import urllib.error
import urllib.request

API_BASE = "https://api.data.world/v0"
OWNER = os.environ.get("DW_OWNER", "srikarpasumarthy")
TOKEN = os.environ.get("DATA_WORLD_TOKEN")
if not TOKEN:
    sys.exit("set DATA_WORLD_TOKEN")


# ---------------------- HTTP helpers ----------------------
def _req(method: str, path: str, body: bytes | None = None, ctype: str = "application/json") -> tuple[int, str]:
    req = urllib.request.Request(
        f"{API_BASE}{path}",
        data=body,
        method=method,
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "Content-Type": ctype,
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode() if e.fp else ""


def ensure_dataset(slug: str, title: str, summary: str) -> None:
    status, body = _req(
        "POST",
        f"/datasets/{OWNER}",
        ('{"title":"' + title + '","visibility":"PRIVATE","summary":"' + summary + '"}').encode(),
    )
    if status == 200:
        print(f"  created {OWNER}/{slug}")
    elif status == 409 or "already exists" in body.lower():
        print(f"  exists  {OWNER}/{slug}")
    else:
        print(f"  WARN    create {slug}: HTTP {status} {body[:200]}")


def upload_csv(dataset_slug: str, filename: str, rows: list[dict], fieldnames: list[str]) -> None:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fieldnames)
    w.writeheader()
    w.writerows(rows)
    status, body = _req(
        "PUT",
        f"/uploads/{OWNER}/{dataset_slug}/files/{filename}",
        buf.getvalue().encode(),
        ctype="application/octet-stream",
    )
    print(f"  upload  {filename:35s} -> HTTP {status} {body[:80]}")


# ---------------------- Glossary content ----------------------
GLOSSARY_ROWS = [
    {
        "term": "Customer Churn",
        "aliases": "churn|attrition|customer attrition",
        "definition": "Fraction of customers active in period N who did not transact in period N+1. Excludes free-tier users by default.",
        "formula": "1 - COUNT(active_in_both_N_and_Nplus1) / COUNT(active_in_N)",
        "canonical_table": "srikar_demo_workspace_catalog.glossary_demo.customer_churn_monthly",
        "owner": "sarah.chen@company.com",
        "last_reviewed": "2026-04-15",
        "notes": "30-day inactivity = churned. Reported monthly; quarterly = weighted avg of constituent months.",
    },
    {
        "term": "Monthly Recurring Revenue",
        "aliases": "MRR|recurring revenue",
        "definition": "Sum of normalized monthly subscription revenue from all active paying customers, excluding one-time and usage-based charges.",
        "formula": "SUM(subscription_amount_normalized_to_monthly) WHERE subscription_status='active'",
        "canonical_table": "srikar_demo_workspace_catalog.glossary_demo.subscription_mrr_monthly",
        "owner": "finance-team@company.com",
        "last_reviewed": "2026-05-01",
        "notes": "Net MRR = new + expansion - contraction - churn. Annual contracts amortized.",
    },
    {
        "term": "Active Customer",
        "aliases": "active|active customer|MAU",
        "definition": "A paying customer who had at least one billable event in the last 30 days OR has an active subscription as of the report date.",
        "formula": "DISTINCT customer_id WHERE last_billable_event >= now() - 30 days OR subscription_status='active'",
        "canonical_table": "srikar_demo_workspace_catalog.glossary_demo.customer_churn_monthly",
        "owner": "sarah.chen@company.com",
        "last_reviewed": "2026-04-15",
        "notes": "Trial users are NOT active. Paused subscriptions are NOT active.",
    },
    {
        "term": "Customer Acquisition Cost",
        "aliases": "CAC|acquisition cost",
        "definition": "Fully-loaded sales and marketing spend in a period divided by net new paying customers acquired in that period.",
        "formula": "(sales_spend + marketing_spend) / new_paying_customers",
        "canonical_table": "",
        "owner": "finance-team@company.com",
        "last_reviewed": "2026-03-20",
        "notes": "No backing table populated yet - request via #data-platform.",
    },
    {
        "term": "Customer Lifetime Value",
        "aliases": "LTV|CLV|lifetime value",
        "definition": "Average gross margin contribution from a customer over their full tenure. Computed as ARPA * gross_margin / churn_rate.",
        "formula": "AVG(arpa) * gross_margin_pct / monthly_churn_rate",
        "canonical_table": "",
        "owner": "finance-team@company.com",
        "last_reviewed": "2026-03-20",
        "notes": "Pairs with CAC; ratio <3 considered unhealthy.",
    },
    {
        "term": "Annual Contract Value",
        "aliases": "ACV|contract value",
        "definition": "Annualized value of a single customer contract, excluding one-time fees.",
        "formula": "subscription_amount * 12 if monthly else contract_total",
        "canonical_table": "",
        "owner": "rev-ops@company.com",
        "last_reviewed": "2026-02-10",
        "notes": "Differs from ARR (sum across all customers).",
    },
]


# ---------------------- Synthetic churn + MRR tables ----------------------
def gen_churn_monthly() -> list[dict]:
    random.seed(7)
    rows = []
    segments = {
        "Enterprise": {"start_active": 480, "churn_mean": 0.018, "churn_sd": 0.004, "growth": 0.012},
        "SMB":        {"start_active": 4800, "churn_mean": 0.055, "churn_sd": 0.012, "growth": 0.020},
        "Self-Serve": {"start_active": 48000, "churn_mean": 0.120, "churn_sd": 0.020, "growth": 0.045},
    }
    months = []
    for y in (2024, 2025, 2026):
        for m in range(1, 13):
            if y == 2026 and m > 5:
                break
            months.append(f"{y}-{m:02d}")
    for seg, p in segments.items():
        active = p["start_active"]
        for ym in months:
            churn_rate = max(0.0, random.gauss(p["churn_mean"], p["churn_sd"]))
            churned = int(round(active * churn_rate))
            new = int(round(active * (p["growth"] + random.uniform(-0.005, 0.005))))
            ending = active - churned + new
            rows.append({
                "month": ym,
                "segment": seg,
                "active_customers": active,
                "churned_customers": churned,
                "new_customers": new,
                "ending_active_customers": ending,
                "churn_rate": round(churn_rate, 4),
            })
            active = ending
    return rows


def gen_mrr_monthly() -> list[dict]:
    random.seed(11)
    rows = []
    segments = {
        "Enterprise": {"start_mrr": 1_200_000, "growth": 0.025, "vol": 0.04},
        "SMB":        {"start_mrr":   720_000, "growth": 0.030, "vol": 0.05},
        "Self-Serve": {"start_mrr":   280_000, "growth": 0.045, "vol": 0.08},
    }
    months = []
    for y in (2024, 2025, 2026):
        for m in range(1, 13):
            if y == 2026 and m > 5:
                break
            months.append(f"{y}-{m:02d}")
    for seg, p in segments.items():
        mrr = p["start_mrr"]
        for ym in months:
            new_mrr = mrr * random.uniform(0.04, 0.08)
            expansion = mrr * random.uniform(0.01, 0.03)
            contraction = mrr * random.uniform(0.005, 0.015)
            churned = mrr * random.uniform(0.02, 0.06)
            net = new_mrr + expansion - contraction - churned
            ending = max(0.0, mrr + net + mrr * random.uniform(-p["vol"], p["vol"]) * 0.1)
            ending = ending * (1 + p["growth"] * random.uniform(0.5, 1.5))
            rows.append({
                "month": ym,
                "segment": seg,
                "new_mrr": round(new_mrr, 2),
                "expansion_mrr": round(expansion, 2),
                "contraction_mrr": round(-contraction, 2),
                "churned_mrr": round(-churned, 2),
                "ending_mrr": round(ending, 2),
            })
            mrr = ending
    return rows


# ---------------------- Run ----------------------
def main() -> int:
    print("[1/4] business-glossary dataset")
    ensure_dataset("business-glossary", "Business Glossary", "Canonical definitions of business terms used in analytics.")
    upload_csv(
        "business-glossary",
        "business_glossary.csv",
        GLOSSARY_ROWS,
        fieldnames=list(GLOSSARY_ROWS[0].keys()),
    )

    print("[2/4] customer-metrics-demo dataset")
    ensure_dataset("customer-metrics-demo", "Customer Metrics Demo", "Synthetic monthly churn + MRR by segment for glossary-driven query demos.")

    print("[3/4] customer_churn_monthly.csv")
    churn_rows = gen_churn_monthly()
    upload_csv(
        "customer-metrics-demo",
        "customer_churn_monthly.csv",
        churn_rows,
        fieldnames=list(churn_rows[0].keys()),
    )

    print("[4/4] subscription_mrr_monthly.csv")
    mrr_rows = gen_mrr_monthly()
    upload_csv(
        "customer-metrics-demo",
        "subscription_mrr_monthly.csv",
        mrr_rows,
        fieldnames=list(mrr_rows[0].keys()),
    )

    print()
    print(f"glossary:  https://data.world/{OWNER}/business-glossary")
    print(f"backing :  https://data.world/{OWNER}/customer-metrics-demo")
    return 0


if __name__ == "__main__":
    sys.exit(main())
