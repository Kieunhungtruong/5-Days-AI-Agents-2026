"""
Coordinator: thin router between Mode A (on-demand /research) and Mode B
(proactive /run-digest). No complex state — app.py calls straight into
run_research()/run_digest_mode(); this module exists so the Flask layer
stays free of orchestration logic.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agents.critic import critique_evidence  # noqa: E402
from agents.digest import run_digest  # noqa: E402
from agents.discovery import search_papers  # noqa: E402
from agents.evidence_extraction import extract_evidence  # noqa: E402
from agents.verifier import verify_claim  # noqa: E402

CANDIDATE_PAPERS_PER_QUERY = 10


def run_research(question: str) -> dict:
    """Mode A: full on-demand pipeline for a single research question."""
    papers = search_papers(question, per_page=CANDIDATE_PAPERS_PER_QUERY)

    verified: list[dict] = []
    unverified: list[dict] = []
    for paper in papers:
        if not paper.get("abstract"):
            continue
        try:
            claims = extract_evidence(paper, question)
        except Exception as exc:  # noqa: BLE001 — a single paper's Gemini call failing (e.g. transient 503) shouldn't kill the whole request
            unverified.append(
                {
                    "claim": "(evidence extraction failed for this paper)",
                    "source_snippet": "",
                    "relevance": "n/a",
                    "paper": paper,
                    "rejection_reason": f"evidence extraction error: {exc}",
                }
            )
            continue
        for claim in claims:
            try:
                result = verify_claim(paper, claim, question)
            except Exception as exc:  # noqa: BLE001 — same rationale as above, for the verifier's own external calls
                unverified.append(
                    {
                        "claim": claim["claim"],
                        "source_snippet": claim["source_snippet"],
                        "relevance": claim["relevance"],
                        "paper": paper,
                        "rejection_reason": f"verification error: {exc}",
                    }
                )
                continue
            entry = {
                "claim": claim["claim"],
                "source_snippet": claim["source_snippet"],
                "relevance": claim["relevance"],
                "paper": paper,
                "verification": result["layers"],
            }
            if result["verified"]:
                verified.append(entry)
            else:
                entry["rejection_reason"] = result["failure_reason"]
                unverified.append(entry)

    try:
        critique = critique_evidence(question, verified)
    except Exception as exc:  # noqa: BLE001 — same rationale: a transient Gemini failure shouldn't 500 the whole request
        critique = f"Critique step failed ({exc}) — verified evidence table above is unaffected."
    return {
        "question": question,
        "verified": verified,
        "unverified": unverified,
        "critique": critique,
        "papers_scanned": len(papers),
    }


def run_digest_mode() -> dict:
    """Mode B: proactive scan for new relevant research since last run."""
    return run_digest()
