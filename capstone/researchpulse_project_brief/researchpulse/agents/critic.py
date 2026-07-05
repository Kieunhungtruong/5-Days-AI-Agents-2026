"""
Reviewer/CriticAgent: a single adversarial ("phan bien") Gemini call over
the full verified evidence set — this is the differentiator most
comparable submissions skip. One call over the whole set (not per-paper)
so it can compare across papers.
"""
from __future__ import annotations

import os

CRITIC_MODEL = "gemini-2.5-flash"

_PROMPT_TEMPLATE = """You are a skeptical peer reviewer. Given this research question and this
set of verified evidence claims, critically assess:

1. Does this evidence set actually answer the research question, or are
   there gaps?
2. Is any claim resting on only ONE study? Flag it as "single-study,
   treat with caution."
3. Methodology-evidence consistency check: for each claim, does the
   causal/correlational language match what the study design would
   support? (You only have the abstract — flag anything that says
   "causes"/"leads to" when the abstract suggests an observational or
   cross-sectional design, not an RCT or natural experiment. Rewrite the
   claim as "is associated with" in that case and note why.)
4. Are there any well-known contradicting findings in this literature
   that this evidence set doesn't surface? (Use your training knowledge
   cautiously here — flag as "possible gap, verify manually" rather than
   stating it as fact.)

Research question: "{question}"

Verified evidence claims:
{claims_block}

Return a structured critique: a short paragraph + a list of flagged
claims with the specific issue."""


def _get_client():
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not set — required for the critic agent")
    from google import genai

    return genai.Client(api_key=api_key)


def _format_claims(evidence: list[dict]) -> str:
    lines = []
    for i, item in enumerate(evidence, start=1):
        paper = item.get("paper", {})
        lines.append(
            f"{i}. Claim: {item.get('claim')}\n"
            f"   Source: {paper.get('title')} ({paper.get('journal')}, {paper.get('year')})\n"
            f'   Snippet: "{item.get("source_snippet")}"'
        )
    return "\n".join(lines) if lines else "(no verified claims)"


def critique_evidence(question: str, verified_evidence: list[dict], client=None) -> str:
    """
    verified_evidence: list of dicts shaped like
    {"claim": ..., "source_snippet": ..., "paper": {title, journal, year, doi}}
    Returns the critique as raw text, rendered as-is in the report's
    Critique Notes section.
    """
    if not verified_evidence:
        return (
            "No verified evidence claims survived the citation verifier for this "
            "question. This likely means either (a) the query returned no closely "
            "relevant Q1-journal papers, or (b) candidate claims failed grounding/"
            "relevance checks — see the Unverified section below."
        )
    client = client or _get_client()
    prompt = _PROMPT_TEMPLATE.format(question=question, claims_block=_format_claims(verified_evidence))
    response = client.models.generate_content(model=CRITIC_MODEL, contents=prompt)
    return (response.text or "").strip()


if __name__ == "__main__":
    sample_evidence = [
        {
            "claim": "Fertilizer subsidies reduced poverty among smallholder rice farmers by 4.2pp.",
            "source_snippet": "reduced the poverty headcount ratio by 4.2 percentage points",
            "paper": {
                "title": "Agricultural subsidies and poverty in the Mekong Delta",
                "journal": "World Development",
                "year": 2022,
            },
        }
    ]
    critique = critique_evidence(
        "What is the impact of agricultural subsidies on poverty reduction in the Mekong Delta?",
        sample_evidence,
    )
    print(critique)
    assert critique.strip(), "critic.py returned an empty critique"
    print("\nOK — critic.py live self-test passed")
