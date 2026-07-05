"""
DiscoveryAgent: queries OpenAlex for candidate papers matching a research
question, and (best-effort) tags each with a Q1-journal flag.

OpenAlex is free, requires no API key, and its usage policy asks only for
a contact email in the User-Agent (the "polite pool") — this satisfies the
competition's "reasonably accessible to all / minimal cost" external-tool
rule.
"""
from __future__ import annotations

import csv
import os
import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from utils.memory import cache_get, cache_set  # noqa: E402

OPENALEX_BASE = "https://api.openalex.org/works"
CONTACT_EMAIL = "researchpulse-capstone@example.com"  # TODO: swap in a real contact email
DATA_DIR = Path(__file__).resolve().parent.parent / "data"
SJR_SEED_CSV = DATA_DIR / "sjr_q1_seed.csv"

# OpenAlex's `search=` endpoint intermittently returns 503 ("Search
# temporarily unavailable") for anonymous traffic — an OpenAlex-side issue,
# not a bug here. Retry with backoff rather than failing the whole request.
MAX_RETRIES = 4
RETRY_BACKOFF_SECONDS = 3


def _load_q1_issn_set() -> set[str]:
    """
    Loads a starter seed list of known Q1 journals (ag/health/dev economics)
    by ISSN. This is a SEED list for demo purposes, not a full SCImago
    export — for production, download the real quartile table from
    scimagojr.com and replace data/sjr_q1_seed.csv (same column format).
    """
    issns: set[str] = set()
    if not SJR_SEED_CSV.exists():
        return issns
    with open(SJR_SEED_CSV, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            for issn in (row.get("issn") or "").split(";"):
                issn = issn.strip()
                if issn:
                    issns.add(issn)
    return issns


def _is_q1(work: dict, q1_issns: set[str]) -> bool:
    source = (work.get("primary_location") or {}).get("source") or {}
    issn_l = source.get("issn_l")
    issn_list = source.get("issn") or []
    if issn_l and issn_l in q1_issns:
        return True
    return any(i in q1_issns for i in issn_list)


def _get_with_retry(params: dict) -> dict:
    """GET OPENALEX_BASE with retries/backoff on 503 (search temporarily unavailable)."""
    last_exc: Exception | None = None
    for attempt in range(MAX_RETRIES):
        try:
            resp = requests.get(OPENALEX_BASE, params=params, timeout=20)
            if resp.status_code == 503 and attempt < MAX_RETRIES - 1:
                time.sleep(RETRY_BACKOFF_SECONDS * (attempt + 1))
                continue
            resp.raise_for_status()
            return resp.json()
        except requests.RequestException as exc:
            last_exc = exc
            if attempt < MAX_RETRIES - 1:
                time.sleep(RETRY_BACKOFF_SECONDS * (attempt + 1))
    raise last_exc if last_exc else RuntimeError("OpenAlex request failed after retries")


def search_papers(query: str, per_page: int = 15) -> list[dict]:
    """
    Search OpenAlex for a query string. Returns a list of normalized
    paper dicts: id, title, doi, abstract, journal, issn_l, year,
    cited_by_count, is_q1 (best-effort), oa_url.
    """
    cache_key = f"openalex::{query}::{per_page}"
    cached = cache_get(cache_key)
    if cached is not None:
        return cached

    params = {
        "search": query,
        "per-page": per_page,
        "mailto": CONTACT_EMAIL,
        "sort": "cited_by_count:desc",
    }
    api_key = os.environ.get("OPENALEX_API_KEY")
    if api_key:
        params["api_key"] = api_key

    data = _get_with_retry(params)

    q1_issns = _load_q1_issn_set()
    results = []
    for work in data.get("results", []):
        source = (work.get("primary_location") or {}).get("source") or {}
        abstract = _reconstruct_abstract(work.get("abstract_inverted_index"))
        results.append(
            {
                "id": work.get("id"),
                "title": work.get("title") or work.get("display_name") or "",
                "doi": work.get("doi"),
                "journal": source.get("display_name"),
                "issn_l": source.get("issn_l"),
                "year": work.get("publication_year"),
                "cited_by_count": work.get("cited_by_count", 0),
                "abstract": abstract,
                "is_q1_seed_match": _is_q1(work, q1_issns),
                "oa_url": (work.get("open_access") or {}).get("oa_url"),
            }
        )

    cache_set(cache_key, results)
    return results


def _reconstruct_abstract(inverted_index: dict | None) -> str:
    """OpenAlex returns abstracts as an inverted index (word -> [positions])."""
    if not inverted_index:
        return ""
    positions: dict[int, str] = {}
    for word, idxs in inverted_index.items():
        for i in idxs:
            positions[i] = word
    if not positions:
        return ""
    return " ".join(positions[i] for i in sorted(positions))


if __name__ == "__main__":
    # Live smoke test against the real OpenAlex API
    results = search_papers("agricultural subsidies poverty reduction Mekong Delta", per_page=5)
    print(f"Got {len(results)} results")
    for r in results[:3]:
        print("-", r["title"][:80], "|", r["journal"], "|", r["year"], "| cited:", r["cited_by_count"])
    assert len(results) > 0, "OpenAlex returned no results — check network/query"
    print("OK — discovery.py live self-test passed")
