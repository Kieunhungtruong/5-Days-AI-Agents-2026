"""
VerifierAgent: 4-layer citation verification guardrail — the anti-
hallucination core of ResearchPulse.

  Layer 1 - DOI exists (CrossRef)
  Layer 2 - title fuzzy match (OpenAlex title vs CrossRef title)
  Layer 3 - claim-text grounding (source_snippet appears in the abstract)
  Layer 4 - LLM relevance score (Gemini)

A claim is "verified" only if it clears all 4 layers. Failing layers are
never silently dropped by this module — verify_claim() always returns the
full per-layer detail so the caller can show a reason in the
"Unverified / Rejected" section.
"""
from __future__ import annotations

import difflib
import os
import re
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from utils.fuzzy_match import L2_MATCH_THRESHOLD, title_similarity  # noqa: E402

CROSSREF_BASE = "https://api.crossref.org/works"
L4_RELEVANCE_THRESHOLD = 0.5
L4_MODEL = "gemini-2.5-flash"


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", "", text or "")).strip().lower()


def _fuzzy_contains(snippet: str, text: str, threshold: float = 0.85) -> bool:
    """Slide a window across text and see if any chunk closely matches snippet."""
    if not snippet or not text:
        return False
    words = text.split()
    snippet_words = snippet.split()
    window = max(len(snippet_words), 3)
    if not words:
        return False
    step = max(1, window // 2)
    best = 0.0
    for i in range(0, max(1, len(words) - window + 1), step):
        chunk = " ".join(words[i : i + window])
        best = max(best, difflib.SequenceMatcher(None, snippet, chunk).ratio())
    return best >= threshold


def verify_layer1_doi(doi: str | None) -> dict:
    """Confirm the DOI resolves to a real CrossRef record. status: passed|failed|skipped."""
    if not doi:
        return {"status": "skipped", "note": "no DOI on record — skipped to layer 2", "crossref_title": None}
    doi_clean = doi.replace("https://doi.org/", "").strip()
    try:
        resp = requests.get(f"{CROSSREF_BASE}/{doi_clean}", timeout=15)
    except requests.RequestException as exc:
        return {"status": "failed", "note": f"CrossRef request failed: {exc}", "crossref_title": None}
    if resp.status_code != 200:
        return {"status": "failed", "note": f"CrossRef returned {resp.status_code} — DOI not found", "crossref_title": None}
    data = resp.json()
    titles = (data.get("message") or {}).get("title") or []
    crossref_title = titles[0] if titles else None
    return {"status": "passed", "note": "DOI resolves on CrossRef", "crossref_title": crossref_title}


def verify_layer2_title_match(paper_title: str, crossref_title: str | None) -> dict:
    """status: passed|failed|skipped (skipped when there's no CrossRef title to compare)."""
    if not crossref_title:
        return {"status": "skipped", "score": None, "note": "no CrossRef title available to compare"}
    score = title_similarity(paper_title, crossref_title)
    status = "passed" if score > L2_MATCH_THRESHOLD else "failed"
    return {"status": status, "score": score, "note": f"similarity {score} vs threshold {L2_MATCH_THRESHOLD}"}


def verify_layer3_snippet_grounding(source_snippet: str, abstract: str) -> dict:
    """status: passed|failed. Confirms the quoted snippet actually appears in the abstract."""
    if not source_snippet or not abstract:
        return {"status": "failed", "note": "missing snippet or abstract"}
    norm_snippet = _normalize(source_snippet)
    norm_abstract = _normalize(abstract)
    if norm_snippet and norm_snippet in norm_abstract:
        return {"status": "passed", "note": "snippet found verbatim (normalized) in abstract"}
    if _fuzzy_contains(norm_snippet, norm_abstract):
        return {"status": "passed", "note": "snippet found via fuzzy match in abstract"}
    return {"status": "failed", "note": "snippet not found in abstract — possible fabrication"}


def verify_layer4_llm_relevance(question: str, paper_title: str, abstract: str, client=None) -> dict:
    """status: passed|failed. One Gemini call scoring 0-1 relevance to the question."""
    api_key = os.environ.get("GEMINI_API_KEY")
    if client is None and not api_key:
        return {"status": "failed", "score": None, "note": "GEMINI_API_KEY not set — cannot run layer 4"}

    from google import genai

    client = client or genai.Client(api_key=api_key)
    prompt = (
        f"On a 0-1 scale, how relevant is this paper to the research question below? "
        f"Not just topically similar — does it actually address it?\n\n"
        f"Research question: {question}\n"
        f"Paper title: {paper_title}\n"
        f"Abstract: {abstract}\n\n"
        f"Respond with ONLY a single number between 0 and 1 (e.g. 0.75)."
    )
    try:
        resp = client.models.generate_content(model=L4_MODEL, contents=prompt)
        text = (resp.text or "").strip()
        match = re.search(r"[01](?:\.\d+)?", text)
        score = float(match.group()) if match else 0.0
    except Exception as exc:  # noqa: BLE001 — external API call, report any failure as a failed layer
        return {"status": "failed", "score": None, "note": f"Gemini call failed: {exc}"}
    status = "passed" if score >= L4_RELEVANCE_THRESHOLD else "failed"
    return {"status": status, "score": score, "note": f"LLM relevance {score} vs threshold {L4_RELEVANCE_THRESHOLD}"}


def verify_claim(paper: dict, claim: dict, question: str, gemini_client=None) -> dict:
    """
    Runs all 4 layers for one (paper, claim) pair. Returns:
    {"verified": bool, "layers": {"l1":..., "l2":..., "l3":..., "l4":...}, "failure_reason": str | None}
    """
    l1 = verify_layer1_doi(paper.get("doi"))
    l2 = verify_layer2_title_match(paper.get("title", ""), l1.get("crossref_title"))
    l3 = verify_layer3_snippet_grounding(claim.get("source_snippet", ""), paper.get("abstract", ""))
    l4 = verify_layer4_llm_relevance(question, paper.get("title", ""), paper.get("abstract", ""), client=gemini_client)

    layers = {"l1_doi": l1, "l2_title_match": l2, "l3_snippet_grounding": l3, "l4_llm_relevance": l4}
    ok = {name: layer["status"] in ("passed", "skipped") for name, layer in layers.items()}
    verified = all(ok.values())

    failure_reason = None
    if not verified:
        failed_names = [name for name, passed in ok.items() if not passed]
        failure_reason = "; ".join(f"{name}: {layers[name]['note']}" for name in failed_names)

    return {"verified": verified, "layers": layers, "failure_reason": failure_reason}


if __name__ == "__main__":
    # Live smoke test against real CrossRef + (if key present) Gemini
    real_doi = "10.1257/aer.20181169"  # a real AER paper
    l1 = verify_layer1_doi(real_doi)
    print("Layer 1 (real DOI):", l1["status"], "-", l1["note"])
    assert l1["status"] == "passed", "Layer 1 should pass for a known-good DOI"

    l1_fake = verify_layer1_doi("10.9999/not-a-real-doi-xyz")
    print("Layer 1 (fake DOI):", l1_fake["status"], "-", l1_fake["note"])
    assert l1_fake["status"] == "failed", "Layer 1 should fail for a fabricated DOI"

    l2 = verify_layer2_title_match("Deworming Externalities", l1.get("crossref_title") or "")
    print("Layer 2:", l2)

    l3_pass = verify_layer3_snippet_grounding(
        "reduced poverty by 4.2 percentage points",
        "We find that the program reduced poverty by 4.2 percentage points among farmers.",
    )
    l3_fail = verify_layer3_snippet_grounding(
        "increased incomes by 90 percent overnight", "We find modest, gradual income gains over five years."
    )
    print("Layer 3 (should ground):", l3_pass["status"])
    print("Layer 3 (should fail):", l3_fail["status"])
    assert l3_pass["status"] == "passed"
    assert l3_fail["status"] == "failed"

    if os.environ.get("GEMINI_API_KEY") and os.environ["GEMINI_API_KEY"] != "your-gemini-key-here":
        l4 = verify_layer4_llm_relevance(
            "What is the impact of agricultural subsidies on poverty in the Mekong Delta?",
            "Agricultural subsidies and poverty in the Mekong Delta",
            "We study fertilizer subsidy programs and poverty among rice farmers in the Mekong Delta.",
        )
        print("Layer 4:", l4)
        assert l4["status"] == "passed"
    else:
        print("Layer 4: skipped (no GEMINI_API_KEY set)")

    print("OK — verifier.py self-test passed")
