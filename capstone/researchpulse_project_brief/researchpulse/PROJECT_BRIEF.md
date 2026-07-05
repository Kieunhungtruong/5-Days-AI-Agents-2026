# ResearchPulse — Full Project Build Brief

> **Cover note (for whoever picks this up):** this is a capstone submission
> for Kaggle's "AI Agents: Intensive Vibe Coding Capstone Project"
> (Google/Kaggle). **Hard deadline: Jul 6, 2026, 11:59 PM PT** (= Jul 7,
> 1:59 PM GMT+7). Three files in this repo are already written AND tested
> against live APIs — don't rewrite them, just build on top: `utils/fuzzy_match.py`,
> `utils/memory.py`, `agents/discovery.py`. Everything else below is a
> clear spec — follow it directly, no need to ask the project owner for
> clarification on architecture decisions, they're all made below.

---

## 1. What this is

**ResearchPulse** — a two-mode research intelligence agent for an
economics/social-science policy researcher (Vietnam/Southeast Asia
agricultural & health policy focus, HAPRI/UEH).

- **Mode A (on-demand)**: user submits a research question → agent finds
  Q1-journal evidence with verified, non-hallucinated citations → outputs
  an evidence table with a critique section.
- **Mode B (proactive)**: scheduled job scans authoritative sources for
  new research topics relevant to Vietnam/SEA ag & health policy →
  produces a digest of what's new since last run.

**Competition track:** Agents for Good.
**Submission needs:** public GitHub repo, 3–5 min demo video, Kaggle
Writeup (~1,200–1,500 words), CC BY 4.0 license.

---

## 2. Architecture — 6 agents, 2 modes

```
                     ┌───────────────┐
   user question ──▶ │  Coordinator  │◀── /run-digest (cron/manual)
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
│ VerifierAgent       │  ← 4-layer citation verification (spec below)
│ (4 layers)          │
└───────┬─────────────┘
        ▼
┌────────────────────┐
│ Reviewer/CriticAgent│  ← adversarial review ("phản biện")
│ (Gemini)            │
└───────┬─────────────┘
        ▼
┌────────────────────┐
│ ReportAgent          │  → Markdown / Word export, [UNVERIFIED] tagging
└────────────────────┘
```

### 2.1 Coordinator
Routes to Mode A (`/research` route, sync request/response) or Mode B
(`/run-digest` route, can be triggered manually or by cron). Maintains no
complex state — a thin router.

### 2.2 DiscoveryAgent — **✅ ALREADY BUILT & TESTED** (`agents/discovery.py`)
Queries OpenAlex `/works` endpoint (free, no key required, "polite pool"
via `mailto` param). Returns normalized paper dicts: `id, title, doi,
journal, issn_l, year, cited_by_count, abstract, is_q1_seed_match, oa_url`.
Caches results via `utils/memory.py` (`cache_get`/`cache_set`) keyed by
query string, 24h TTL.

**Known issue:** OpenAlex is currently rate-limiting anonymous search
(`503 Search temporarily unavailable`). Get a free key at
https://openalex.org/rest-api and add it to requests as `api_key=` param,
or just retry with backoff — this is an OpenAlex-side issue, not a bug in
the code. Verified the request shape is correct via direct `curl` test.

**Q1 filtering**: `is_q1_seed_match` checks the paper's ISSN against
`data/sjr_q1_seed.csv` (a **starter seed list** of ~13 well-known Q1
journals in ag/dev/health economics — NOT a full SCImago export). **Task
for you**: either (a) expand this CSV by downloading the real quartile
table from scimagojr.com (same 3-column format: `journal_name,issn,field`),
or (b) ship as-is and clearly label it a seed list in the writeup — both
are acceptable given the 5-day deadline, (a) is just more rigorous.

### 2.3 EvidenceExtractionAgent — **TODO, build this**
Input: a paper dict from DiscoveryAgent (with abstract text) + the
original research question.
Calls Gemini (via `google-genai` SDK, function calling) with a prompt like:

```
Given this research question: "{question}"
And this paper abstract: "{abstract}" (from: {title}, {journal}, {year})

Extract 1-3 specific evidence claims that are directly relevant to the
research question. For each claim, quote the exact supporting sentence
fragment from the abstract (verbatim, under 15 words) and state the
claim in your own words. Return JSON:
[{"claim": "...", "source_snippet": "...", "relevance": "high|medium|low"}]

If the abstract does not actually support any claim relevant to the
question, return an empty list — do not force a connection.
```

Output feeds into VerifierAgent.

### 2.4 VerifierAgent — **TODO, build this — 4-layer citation verification**

This is the most important agent for the "Agents for Good" narrative —
implement it carefully, it's the anti-hallucination guardrail.

- **Layer 1 — DOI exists**: call CrossRef API
  (`https://api.crossref.org/works/{doi}`, free, no key) — confirm the DOI
  resolves to a real record. If no DOI on the OpenAlex record, skip to
  Layer 2 with a note.
- **Layer 2 — title fuzzy-match**: use `utils/title_similarity()` from
  **`utils/fuzzy_match.py` (already built & tested)** — compare the
  paper's OpenAlex title against the CrossRef record's title. Threshold:
  **similarity > 70** (constant `L2_MATCH_THRESHOLD` already defined in
  that file — reuse it, don't hardcode a new number).
- **Layer 3 — claim-text grounding**: confirm the `source_snippet` from
  EvidenceExtractionAgent actually appears (near-verbatim, allow minor
  whitespace/punctuation differences) in the paper's abstract text. Simple
  substring/fuzzy check is fine — doesn't need Gemini for this layer.
- **Layer 4 — LLM relevance score**: one Gemini call — "On a 0-1 scale,
  how relevant is this paper to the research question '{question}'? Not
  just topically similar — does it actually address it?" Reject/flag
  anything below 0.5.

A citation is marked `"verified": true` only if it clears **all 4
layers**. Anything that fails is dropped from the main evidence table and
shown in a separate "Unverified / Rejected" section — never silently
dropped, always visible so the researcher can manually check it.

### 2.5 Reviewer/CriticAgent — **TODO, build this — the "phản biện" step**

One Gemini call over the *verified* evidence set (not per-paper, over the
whole set at once, so it can compare across papers):

```
You are a skeptical peer reviewer. Given this research question and this
set of verified evidence claims [...], critically assess:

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

Return a structured critique: a short paragraph + a list of flagged
claims with the specific issue.
```

Output is a "Critique Notes" section attached to the final report — this
is what most competing submissions in this space skip, so it's the
differentiator. Don't over-engineer it into a multi-agent debate (that's
overkill for the timeline) — one well-designed adversarial prompt is
enough.

### 2.6 DigestAgent (Mode B) — **TODO, build this, can be simplest/last priority**

- Pulls recent items from: World Bank API, NBER new working papers RSS,
  OpenAlex (filtered to keywords: agricultural economics, health policy,
  Vietnam, Southeast Asia, poverty, relative deprivation).
- Compares against `utils/memory.py`'s `load_seen_topics()` /
  `mark_seen()` (**already built & tested**) — only surfaces items not
  already seen.
- One Gemini call to summarize the new items into 3–5 ranked bullet
  points.
- Calls `mark_seen()` with the new item IDs at the end of the run.

### 2.7 ReportAgent — **TODO, build this**

- Renders the verified evidence table + critique notes + unverified
  section as both an HTML page (Flask template) and an exportable Word
  doc (`python-docx`).
- **Sanitization rule**: any number/statistic in the final report that
  isn't traceable to a specific `source_snippet` gets rendered as
  `[UNVERIFIED]` instead of included as fact. This applies even to
  numbers Gemini might add during summarization — the Report layer is the
  last line of defense, don't trust upstream agents blindly here.

---

## 3. Tech stack

- Python 3.11, Flask (server-rendered HTML, no JS framework needed)
- Gemini via `google-genai` SDK — get a free key at https://aistudio.google.com/
- OpenAlex, CrossRef, Semantic Scholar APIs — all free, no auth required
  for basic use (see rate-limit note above for OpenAlex)
- SQLite (`data/query_cache.sqlite`) + JSON (`data/seen_topics.json`) for
  memory — already implemented in `utils/memory.py`
- `python-docx` for Word export

---

## 4. Folder structure (target)

```
researchpulse/
├── app.py                       # Flask routes — TODO
├── requirements.txt             # ✅ done
├── .env.example                 # ✅ done
├── README.md                    # write this last, points here
├── LICENSE                      # CC BY 4.0 — TODO, use standard CC BY 4.0 text
├── agents/
│   ├── __init__.py              # ✅ done (empty)
│   ├── coordinator.py           # TODO
│   ├── discovery.py             # ✅ done & tested
│   ├── evidence_extraction.py   # TODO
│   ├── verifier.py              # TODO
│   ├── critic.py                # TODO
│   ├── digest.py                # TODO
│   └── report.py                # TODO
├── utils/
│   ├── __init__.py              # ✅ done (empty)
│   ├── fuzzy_match.py           # ✅ done & tested
│   └── memory.py                # ✅ done & tested
├── data/
│   ├── sjr_q1_seed.csv          # ✅ done (seed list, 13 journals — expand if time allows)
│   ├── query_cache.sqlite       # auto-created on first run
│   └── seen_topics.json         # auto-created on first run
├── templates/
│   ├── index.html               # TODO — simple form: research question textbox
│   └── results.html             # TODO — evidence table + critique + unverified section
├── static/
│   └── style.css                # TODO — keep minimal, doesn't need to be fancy
└── tests/
    └── (optional — the `if __name__ == "__main__"` blocks in each
        already-built file serve as smoke tests; follow that same
        pattern for new agent files)
```

---

## 5. Build order (suggested, ~3-4 days of work)

1. `verifier.py` (Layers 1-3 don't need Gemini, build & test those first
   with real API calls; Layer 4 needs a Gemini key)
2. `evidence_extraction.py`
3. `app.py` + `templates/index.html` + `templates/results.html` — get
   Mode A working end-to-end on the test question below
4. `critic.py`
5. `report.py` (Word export + sanitization)
6. `digest.py` (Mode B) — lowest priority, cut this first if time runs out
7. `README.md`, `LICENSE`, record demo video, write Kaggle Writeup

**Test question to validate Mode A end-to-end:**
`"What is the impact of agricultural subsidies on poverty reduction in the Mekong Delta?"`
(chosen deliberately — it's specific to the researcher's actual
geography/field, makes for a more convincing demo video than a generic
example)

---

## 6. API cheat-sheet

**OpenAlex** (already wrapped in `discovery.py`):
`GET https://api.openalex.org/works?search={query}&mailto={email}`

**CrossRef** (for Verifier Layer 1):
`GET https://api.crossref.org/works/{doi}` → 200 + JSON if DOI is real,
404 if not.

**Semantic Scholar** (optional, alternative/backup abstract source):
`GET https://api.semanticscholar.org/graph/v1/paper/search?query={query}&fields=title,abstract,externalIds`
Unauthenticated = 1 QPS, add `SEMANTIC_SCHOLAR_API_KEY` header to raise
the limit.

**Gemini** (`google-genai` SDK):
```python
from google import genai
client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
response = client.models.generate_content(
    model="gemini-2.5-flash",
    contents="your prompt here",
)
```

---

## 7. Prior art this project deliberately borrows narrow ideas from

(cite both in the Kaggle Writeup with their arXiv IDs — see project owner's
notes on why this is good practice)

- **PaperOrchestra** (Google Research, arXiv:2604.05018) — the Levenshtein
  title-matching approach used in `fuzzy_match.py` (L2_MATCH_THRESHOLD =
  70) is adapted from their `literature-review-agent` skill.
- **AutoResearchClaw** (aiming-lab, arXiv:2605.20025) — the 4-layer
  citation verification structure and the "methodology-evidence
  consistency check" naming in the Critic agent are adapted from their
  citation-verify and peer-review pipeline stages.

Both are MIT-licensed, much larger in scope than this project (full
paper-writing/experiment pipelines) — this project intentionally borrows
two narrow mechanisms rather than depending on either framework.

---

## 8. Definition of done (acceptance checklist)

- [ ] Mode A runs end-to-end on the test question, produces a results
      page with: verified evidence table (claim, DOI, journal, all 4
      verification layers passed), critique notes section, unverified/
      rejected section
- [ ] Every claim in the verified table traces to a real DOI + a
      snippet that's actually in the source abstract
- [ ] Any unverified number renders as `[UNVERIFIED]`, never silently as fact
- [ ] Word export works
- [ ] Mode B produces at least a minimal digest (even 3-5 items is fine)
- [ ] `README.md` explains setup (`pip install -r requirements.txt`, copy
      `.env.example` → `.env`, add Gemini key, `python app.py`)
- [ ] `LICENSE` file with CC BY 4.0 text
- [ ] Pushed to a **public** GitHub repo
- [ ] 3-5 min demo video recorded (show Mode A live query end-to-end,
      then Mode B digest)
- [ ] Kaggle Writeup drafted (~1,200-1,500 words): problem → architecture
      → tools → guardrail results → track = **Agents for Good**
- [ ] Submitted on Kaggle before **Jul 6, 2026, 11:59 PM PT**
