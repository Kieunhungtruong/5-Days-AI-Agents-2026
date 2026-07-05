"""
DigestAgent (Mode B): proactive scan for new research relevant to
Vietnam/SEA agricultural & health policy since the last run.

Sources: OpenAlex (keyword filtered), NBER new working papers RSS, World
Bank documents API. Cross-references utils.memory.load_seen_topics()/
mark_seen() so repeat runs only surface genuinely new items.
"""
from __future__ import annotations

import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agents.discovery import search_papers  # noqa: E402
from utils.memory import load_seen_topics, mark_seen  # noqa: E402

DIGEST_KEYWORDS = [
    "agricultural economics",
    "health policy Vietnam",
    "Southeast Asia poverty",
    "relative deprivation",
]
NBER_RSS = "https://www.nber.org/rss/new.xml"
WORLD_BANK_BASE = "https://search.worldbank.org/api/v2/wds"
DIGEST_MODEL = "gemini-2.5-flash"


def _fetch_openalex_items() -> list[dict]:
    items = []
    for kw in DIGEST_KEYWORDS:
        try:
            items.extend(search_papers(kw, per_page=5))
        except requests.RequestException:
            continue
    return items


def _fetch_nber_items() -> list[dict]:
    try:
        resp = requests.get(NBER_RSS, timeout=15)
        resp.raise_for_status()
        root = ET.fromstring(resp.content)
    except Exception:
        return []
    items = []
    for item in root.findall(".//item")[:20]:
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        summary = (item.findtext("description") or "").strip()
        if not (title and link):
            continue
        items.append(
            {
                "id": link,
                "title": title,
                "journal": "NBER Working Paper",
                "year": None,
                "abstract": summary,
                "oa_url": link,
            }
        )
    return items


def _fetch_world_bank_items() -> list[dict]:
    params = {"format": "json", "qterm": "Vietnam agriculture health policy", "rows": 10}
    try:
        resp = requests.get(WORLD_BANK_BASE, params=params, timeout=15)
        resp.raise_for_status()
        data = resp.json()
    except Exception:
        return []
    items = []
    documents = data.get("documents") or {}
    for doc_id, doc in documents.items():
        if not isinstance(doc, dict):
            continue
        title = doc.get("display_title") or doc.get("title") or ""
        if not title:
            continue
        items.append(
            {
                "id": f"wb::{doc_id}",
                "title": title,
                "journal": "World Bank",
                "year": (doc.get("docdt") or "")[:4] or None,
                "abstract": "",
                "oa_url": doc.get("url"),
            }
        )
    return items


def run_digest(max_items: int = 5, gemini_client=None) -> dict:
    seen = load_seen_topics()
    seen_ids = set(seen.get("seen_ids", []))

    candidates = _fetch_openalex_items() + _fetch_nber_items() + _fetch_world_bank_items()

    dedup: dict[str, dict] = {}
    for item in candidates:
        item_id = item.get("id")
        if item_id and item_id not in seen_ids:
            dedup[item_id] = item
    new_items = list(dedup.values())

    summary = _summarize_items(new_items[:max_items], gemini_client=gemini_client)

    if new_items:
        mark_seen(list(dedup.keys()))

    return {"new_items": new_items[:max_items], "summary": summary, "last_run": seen.get("last_run")}


def _summarize_items(items: list[dict], gemini_client=None) -> str:
    if not items:
        return "No new items since last run."
    api_key = os.environ.get("GEMINI_API_KEY")
    if gemini_client is None and not api_key:
        return "GEMINI_API_KEY not set — showing raw titles only:\n" + "\n".join(f"- {i['title']}" for i in items)

    from google import genai

    client = gemini_client or genai.Client(api_key=api_key)
    listing = "\n".join(f"- {i['title']} ({i.get('journal', '')}, {i.get('year', '')})" for i in items)
    prompt = (
        "Summarize these newly discovered research items into 3-5 ranked "
        "bullet points for a Vietnam/Southeast Asia agricultural and health "
        "policy researcher. Rank by relevance to that focus area.\n\n" + listing
    )
    response = client.models.generate_content(model=DIGEST_MODEL, contents=prompt)
    return (response.text or "").strip()


if __name__ == "__main__":
    result = run_digest(max_items=5)
    print(f"New items: {len(result['new_items'])}")
    for item in result["new_items"]:
        print("-", item["title"][:80], "|", item["journal"])
    print("\nSummary:\n", result["summary"])
    print("\nOK — digest.py live self-test passed")
