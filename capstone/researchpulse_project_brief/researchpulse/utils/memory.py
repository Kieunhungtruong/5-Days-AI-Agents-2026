"""
Persistent memory layer for ResearchPulse.

- query_cache.sqlite : caches fetched papers per search query, to avoid
  redundant API calls (helps "minimal cost" compliance for the Kaggle
  competition's external-tool rule, and speeds up repeat demos).
- seen_topics.json    : list of paper IDs/titles already surfaced by
  Mode B (proactive digest), so we never repeat a digest item.
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DATA_DIR.mkdir(exist_ok=True)

DB_PATH = DATA_DIR / "query_cache.sqlite"
SEEN_TOPICS_PATH = DATA_DIR / "seen_topics.json"


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS query_cache (
            query_key TEXT PRIMARY KEY,
            response_json TEXT NOT NULL,
            fetched_at REAL NOT NULL
        )
        """
    )
    return conn


def cache_get(query_key: str, max_age_seconds: int = 86400) -> list | None:
    """Return cached results for a query key if fresh enough, else None."""
    conn = _get_conn()
    try:
        row = conn.execute(
            "SELECT response_json, fetched_at FROM query_cache WHERE query_key = ?",
            (query_key,),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    response_json, fetched_at = row
    if time.time() - fetched_at > max_age_seconds:
        return None
    return json.loads(response_json)


def cache_set(query_key: str, results: list) -> None:
    conn = _get_conn()
    try:
        conn.execute(
            "INSERT OR REPLACE INTO query_cache (query_key, response_json, fetched_at) VALUES (?, ?, ?)",
            (query_key, json.dumps(results), time.time()),
        )
        conn.commit()
    finally:
        conn.close()


def load_seen_topics() -> dict:
    if not SEEN_TOPICS_PATH.exists():
        return {"seen_ids": [], "last_run": None}
    return json.loads(SEEN_TOPICS_PATH.read_text(encoding="utf-8"))


def save_seen_topics(state: dict) -> None:
    SEEN_TOPICS_PATH.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")


def mark_seen(paper_ids: list[str]) -> None:
    state = load_seen_topics()
    seen = set(state.get("seen_ids", []))
    seen.update(paper_ids)
    state["seen_ids"] = sorted(seen)
    state["last_run"] = time.time()
    save_seen_topics(state)


if __name__ == "__main__":
    # Smoke test
    cache_set("test-query", [{"title": "hello"}])
    assert cache_get("test-query") == [{"title": "hello"}]
    mark_seen(["W123", "W456"])
    state = load_seen_topics()
    assert "W123" in state["seen_ids"]
    print("OK — memory.py self-test passed:", state)
