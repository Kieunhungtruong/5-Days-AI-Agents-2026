"""
EvidenceExtractionAgent: pulls specific, quotable evidence claims out of a
paper's abstract that are relevant to the research question, using Gemini.

Output feeds VerifierAgent — each claim must carry a verbatim
source_snippet so Layer 3 (claim-text grounding) has something to check
against.
"""
from __future__ import annotations

import json
import os
import re

EXTRACTION_MODEL = "gemini-2.5-flash"

_PROMPT_TEMPLATE = """Given this research question: "{question}"
And this paper abstract: "{abstract}" (from: {title}, {journal}, {year})

Extract 1-3 specific evidence claims that are directly relevant to the
research question. For each claim, quote the exact supporting sentence
fragment from the abstract (verbatim, under 15 words) and state the
claim in your own words. Return JSON:
[{{"claim": "...", "source_snippet": "...", "relevance": "high|medium|low"}}]

If the abstract does not actually support any claim relevant to the
question, return an empty list — do not force a connection."""


def _get_client():
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not set — required for evidence extraction")
    from google import genai

    return genai.Client(api_key=api_key)


def extract_evidence(paper: dict, question: str, client=None) -> list[dict]:
    """
    Returns a list of {"claim", "source_snippet", "relevance"} dicts, or []
    if the abstract doesn't actually support the question.
    """
    abstract = paper.get("abstract") or ""
    if not abstract.strip():
        return []

    client = client or _get_client()
    prompt = _PROMPT_TEMPLATE.format(
        question=question,
        abstract=abstract,
        title=paper.get("title", ""),
        journal=paper.get("journal", ""),
        year=paper.get("year", ""),
    )
    response = client.models.generate_content(model=EXTRACTION_MODEL, contents=prompt)
    raw = (response.text or "").strip()
    claims = _parse_claims(raw)

    cleaned = []
    for c in claims:
        snippet = (c.get("source_snippet") or "").strip()
        claim_text = (c.get("claim") or "").strip()
        if not snippet or not claim_text:
            continue
        relevance = c.get("relevance") if c.get("relevance") in ("high", "medium", "low") else "medium"
        cleaned.append({"claim": claim_text, "source_snippet": snippet, "relevance": relevance})
    return cleaned


def _parse_claims(raw: str) -> list[dict]:
    """Gemini sometimes wraps JSON in ```json fences — strip those before parsing."""
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip())
    try:
        data = json.loads(text)
        if isinstance(data, list):
            return data
    except json.JSONDecodeError:
        pass
    match = re.search(r"\[.*\]", raw, re.DOTALL)
    if match:
        try:
            data = json.loads(match.group())
            if isinstance(data, list):
                return data
        except json.JSONDecodeError:
            pass
    return []


if __name__ == "__main__":
    sample_paper = {
        "title": "Agricultural subsidies and poverty in the Mekong Delta",
        "journal": "World Development",
        "year": 2022,
        "abstract": (
            "Using panel data from 2010-2020, we find that fertilizer subsidy "
            "programs reduced the poverty headcount ratio by 4.2 percentage "
            "points among smallholder rice farmers in the Mekong Delta, though "
            "effects were concentrated among households with irrigated land."
        ),
    }
    question = "What is the impact of agricultural subsidies on poverty reduction in the Mekong Delta?"
    claims = extract_evidence(sample_paper, question)
    print(f"Got {len(claims)} claims")
    for c in claims:
        print("-", c)
    assert claims, "expected at least one claim from a clearly on-topic abstract"
    assert all(c["source_snippet"] for c in claims)
    print("OK — evidence_extraction.py live self-test passed")
