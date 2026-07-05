"""
ResearchPulse Flask app.

  GET  /             Mode A form
  POST /research      Mode A: run the full pipeline for a question
  GET  /export-docx   Download the last-generated report as .docx
  GET/POST /run-digest  Mode B: proactive digest
"""
from __future__ import annotations

import os

import requests
from dotenv import load_dotenv
from flask import Flask, render_template, request, send_file

load_dotenv()

from agents.coordinator import run_digest_mode, run_research  # noqa: E402
from agents.report import build_report_data, export_docx  # noqa: E402

app = Flask(__name__)

_LAST_REPORT: dict = {}


@app.route("/", methods=["GET"])
def index():
    return render_template("index.html")


@app.route("/research", methods=["POST"])
def research():
    question = request.form.get("question", "").strip()
    if not question:
        return render_template("index.html", error="Please enter a research question.")

    try:
        result = run_research(question)
    except requests.RequestException as exc:
        return render_template(
            "index.html",
            error=(
                "Discovery step failed — the OpenAlex search API is temporarily "
                f"unavailable ({exc}). This is an external outage, not a bug — "
                "please try again in a few minutes."
            ),
        )

    report_data = build_report_data(
        question=result["question"],
        verified=result["verified"],
        unverified=result["unverified"],
        critique=result["critique"],
    )
    global _LAST_REPORT
    _LAST_REPORT = report_data
    return render_template("results.html", report=report_data, papers_scanned=result["papers_scanned"])


@app.route("/export-docx", methods=["GET"])
def export_docx_route():
    if not _LAST_REPORT:
        return "No report generated yet — run a query first.", 400
    path = export_docx(_LAST_REPORT)
    return send_file(path, as_attachment=True)


@app.route("/run-digest", methods=["GET", "POST"])
def run_digest_route():
    digest = run_digest_mode()
    return render_template("digest.html", digest=digest)


if __name__ == "__main__":
    app.run(debug=True, port=int(os.environ.get("PORT", 5000)))
