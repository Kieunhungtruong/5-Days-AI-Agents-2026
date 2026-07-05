# ResearchPulse

A two-mode research intelligence agent for an economics/social-science
policy researcher (Vietnam/Southeast Asia agricultural & health policy
focus, HAPRI/UEH).

- **Mode A (on-demand)** — submit a research question, get back Q1-journal
  evidence with citations that have passed a 4-layer, non-hallucination
  verification pipeline, plus an adversarial critique of the evidence set.
- **Mode B (proactive)** — scan World Bank / NBER / OpenAlex for new
  research relevant to Vietnam/SEA ag & health policy, producing a digest
  of what's new since the last run.

Built for Kaggle's *AI Agents: Intensive Vibe Coding Capstone Project*
(Google/Kaggle), track: **Agents for Good**.

## Why

Researchers doing rapid literature scans risk two failure modes: missing
relevant Q1 evidence, or trusting an LLM-generated citation that doesn't
actually exist or doesn't actually say what it's claimed to say.
ResearchPulse's core bet is that the guardrail (the Verifier + Critic
agents) matters more than the summarization — every claim in the final
report traces to a resolvable DOI and a verbatim quote from the source
abstract, or it's shown separately as unverified/rejected rather than
silently dropped or presented as fact.

## Architecture

```
                     ┌───────────────┐
   user question ──▶ │  Coordinator  │◀── /run-digest (manual/cron)
                     └───────┬───────┘
                Mode A       │       Mode B
        ┌────────────────────┴────────────────────┐
        ▼                                          ▼
┌───────────────┐                         ┌─────────────────┐
│ DiscoveryAgent │                         │  DigestAgent     │
│ (OpenAlex API) │                         │ (WB/NBER/OpenAlex│
└───────┬────────┘                         │  + seen_topics)  │
        ▼                                  └────────┬─────────┘
┌────────────────────┐                              ▼
│ EvidenceExtraction  │                     new-topics digest
│ Agent (Gemini)      │
└───────┬─────────────┘
        ▼
┌────────────────────┐
│ VerifierAgent       │  ← 4-layer citation verification
│ (4 layers)          │
└───────┬─────────────┘
        ▼
┌────────────────────┐
│ Reviewer/CriticAgent│  ← adversarial review ("phản biện")
│ (Gemini)            │
└───────┬─────────────┘
        ▼
┌────────────────────┐
│ ReportAgent          │  → HTML page / Word export, [UNVERIFIED] tagging
└────────────────────┘
```

### The 4-layer citation verifier (`agents/verifier.py`)

A claim only reaches the "Verified Evidence" table if it clears all four:

1. **DOI exists** — resolved against the live CrossRef API.
2. **Title fuzzy-match** — OpenAlex title vs. CrossRef title, Levenshtein
   similarity > 70 (`utils/fuzzy_match.py`).
3. **Claim-text grounding** — the quoted snippet actually appears
   (near-verbatim) in the paper's abstract.
4. **LLM relevance** — one Gemini call scoring 0-1 relevance to the
   research question; anything below 0.5 is rejected.

Anything that fails any layer is never silently dropped — it's shown in a
separate "Unverified / Rejected" section with the specific reason, so the
researcher can manually check it.

### The critique step (`agents/critic.py`)

One adversarial Gemini call over the *whole* verified evidence set (not
per-paper), checking for single-study claims, causal language that
outruns the study design, and evidence gaps — the "phản biện" step most
comparable literature-scan tools skip.

### The report layer's sanitization rule (`agents/report.py`)

Any number in a claim that isn't traceable to its `source_snippet` is
rendered as `[UNVERIFIED]` rather than presented as fact — even if Gemini
introduced it during summarization. This is a deliberate last line of
defense independent of the Verifier.

## Prior art

Two narrow mechanisms are adapted from larger open-source projects (both
cited with their arXiv IDs, both MIT-licensed, both much larger in scope
than this project — full paper-writing / experiment pipelines):

- **PaperOrchestra** ([arXiv:2604.05018](https://arxiv.org/abs/2604.05018),
  [github.com/Ar9av/PaperOrchestra](https://github.com/Ar9av/PaperOrchestra))
  — the Levenshtein title-matching approach in `utils/fuzzy_match.py`
  (`L2_MATCH_THRESHOLD = 70`) is adapted from their `literature-review-agent`
  skill. This is an independent implementation, not copied code.
- **AutoResearchClaw** ([arXiv:2605.20025](https://arxiv.org/abs/2605.20025),
  [github.com/aiming-lab/AutoResearchClaw](https://github.com/aiming-lab/AutoResearchClaw))
  — the 4-layer citation verification structure and the
  "methodology-evidence consistency check" naming in `agents/critic.py`
  are adapted from their citation-verify and peer-review pipeline stages.

## Tech stack

- Python 3.11+, Flask (server-rendered HTML)
- Gemini via the `google-genai` SDK
- OpenAlex, CrossRef, World Bank, NBER APIs — all free, no auth required
  for basic use
- SQLite + JSON for caching/memory (`utils/memory.py`)
- `python-docx` for Word export

## Setup

```bash
pip install -r requirements.txt
cp .env.example .env
# edit .env and add your Gemini API key (free at https://aistudio.google.com/)
python app.py
```

Then open http://127.0.0.1:5000.

**Test question** (matches the researcher's actual geography/field):
> What is the impact of agricultural subsidies on poverty reduction in the Mekong Delta?

Mode B digest: click "Run proactive digest" from the home page, or visit
`/run-digest` directly.

## Known limitations

- `data/sjr_q1_seed.csv` is a **starter seed list** of ~13 well-known Q1
  journals in ag/dev/health economics, not a full SCImago export — the
  `is_q1_seed_match` flag on discovery results should be read as "matches
  a known Q1 journal in this seed list," not as an exhaustive quartile
  classification.
- OpenAlex occasionally rate-limits anonymous search traffic
  (`503 Search temporarily unavailable`); adding a free OpenAlex API key
  or a `mailto` contact (already set in `agents/discovery.py`) mitigates
  this but retries may still be needed under load.
- Layer 4 relevance scoring and the critique step depend on the Gemini
  API being reachable; both fail closed (claim is treated as unverified /
  digest falls back to raw titles) rather than fabricating a result.

## License

CC BY 4.0 — see `LICENSE`.
