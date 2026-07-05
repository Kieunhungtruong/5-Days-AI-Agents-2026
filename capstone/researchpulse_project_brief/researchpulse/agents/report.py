"""
ReportAgent: renders the final evidence table + critique + unverified
section, and exports a Word doc.

Also the last line of defense against Gemini-introduced numbers that
aren't actually grounded in a source snippet (sanitize_claim_numbers) —
upstream agents are not trusted blindly here, even though evidence
claims are already Verifier-approved by the time they reach this layer.
"""
from __future__ import annotations

import re
from pathlib import Path

from docx import Document

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
EXPORT_DIR = DATA_DIR / "exports"


def sanitize_claim_numbers(claim_text: str, source_snippet: str) -> str:
    """
    Any number in claim_text that doesn't also appear in source_snippet is
    replaced with "[UNVERIFIED]".
    """
    snippet_numbers = set(re.findall(r"\d+(?:\.\d+)?%?", source_snippet or ""))

    def _replace(match: re.Match) -> str:
        num = match.group()
        return num if num in snippet_numbers else "[UNVERIFIED]"

    return re.sub(r"\d+(?:\.\d+)?%?", _replace, claim_text or "")


def build_report_data(question: str, verified: list[dict], unverified: list[dict], critique: str) -> dict:
    """
    verified / unverified items shaped like:
    {"claim", "source_snippet", "relevance", "paper": {...}, "verification"/"rejection_reason"}
    Returns a dict ready to hand to the Flask template or export_docx().
    """
    sanitized = [
        {**item, "claim": sanitize_claim_numbers(item.get("claim", ""), item.get("source_snippet", ""))}
        for item in verified
    ]
    return {"question": question, "verified": sanitized, "unverified": unverified, "critique": critique}


def export_docx(report_data: dict, output_path: Path | str | None = None) -> Path:
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    output_path = Path(output_path) if output_path else EXPORT_DIR / "researchpulse_report.docx"

    doc = Document()
    doc.add_heading("ResearchPulse — Evidence Report", level=1)
    doc.add_paragraph(f"Research question: {report_data['question']}")

    doc.add_heading("Verified Evidence", level=2)
    if report_data["verified"]:
        table = doc.add_table(rows=1, cols=4)
        table.style = "Light Grid Accent 1"
        hdr = table.rows[0].cells
        hdr[0].text, hdr[1].text, hdr[2].text, hdr[3].text = "Claim", "Source", "DOI", "Snippet"
        for item in report_data["verified"]:
            paper = item.get("paper", {})
            row = table.add_row().cells
            row[0].text = item.get("claim", "")
            row[1].text = f"{paper.get('title', '')} ({paper.get('journal', '')}, {paper.get('year', '')})"
            row[2].text = paper.get("doi") or "(no DOI)"
            row[3].text = item.get("source_snippet", "")
    else:
        doc.add_paragraph("No claims passed all 4 verification layers for this question.")

    doc.add_heading("Critique Notes", level=2)
    doc.add_paragraph(report_data["critique"])

    doc.add_heading("Unverified / Rejected", level=2)
    if report_data["unverified"]:
        for item in report_data["unverified"]:
            paper = item.get("paper", {})
            p = doc.add_paragraph()
            p.add_run(item.get("claim") or "(no claim text)").bold = True
            doc.add_paragraph(f"Source: {paper.get('title', '')} ({paper.get('journal', '')}, {paper.get('year', '')})")
            doc.add_paragraph(f"Reason rejected: {item.get('rejection_reason', 'failed one or more verification layers')}")
    else:
        doc.add_paragraph("None.")

    doc.save(output_path)
    return output_path


if __name__ == "__main__":
    sample = build_report_data(
        question="What is the impact of agricultural subsidies on poverty reduction in the Mekong Delta?",
        verified=[
            {
                "claim": "Fertilizer subsidies reduced poverty by 4.2 percentage points among smallholder rice farmers.",
                "source_snippet": "reduced the poverty headcount ratio by 4.2 percentage points",
                "relevance": "high",
                "paper": {
                    "title": "Agricultural subsidies and poverty in the Mekong Delta",
                    "journal": "World Development",
                    "year": 2022,
                    "doi": "10.1016/j.worlddev.2022.100000",
                },
            },
            {
                "claim": "Subsidies boosted incomes by 90 percentage points.",
                "source_snippet": "boosted incomes modestly",
                "relevance": "medium",
                "paper": {"title": "Another paper", "journal": "Food Policy", "year": 2021, "doi": None},
            },
        ],
        unverified=[
            {
                "claim": "Unverified claim example",
                "paper": {"title": "Some paper", "journal": "X", "year": 2020},
                "rejection_reason": "snippet not found in abstract",
            }
        ],
        critique="Sample critique text.",
    )
    assert "[UNVERIFIED]" in sample["verified"][1]["claim"], "sanitization did not catch the ungrounded number"
    assert "4.2" in sample["verified"][0]["claim"], "sanitization incorrectly stripped a grounded number"
    path = export_docx(sample)
    print("Wrote", path)
    assert path.exists()
    print("OK — report.py self-test passed")
