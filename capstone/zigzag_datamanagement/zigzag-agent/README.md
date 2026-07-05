# Zigzag Data Agent

A practice project (not a real company's data): an internal BI agent for a
fictional F&B chain, "Zigzag". Ask a question in Vietnamese or English, the
agent writes the SQL itself, runs it read-only against a simulated SQLite
database, computes every number in pandas (never the LLM), picks a chart
type, and always shows the SQL it used so you can verify it yourself.

Built to practice the ADK 2.0 workflow-graph pattern (`@node` / `Workflow`),
role-based access control, and guardrail/eval concepts from the "5-Day AI
Agents" course. Agent generated with `agents-cli` version `1.0.0`.

## Quick start

```bash
uv sync                          # install dependencies
cp .env.example .env             # then fill in GEMINI_API_KEY
uv run python seed_data.py       # generate data/zigzag.sqlite
agents-cli playground            # http://127.0.0.1:8080/dev-ui
```

`.env` also sets `ZIGZAG_ROLE` — this project has no real login, so the
caller's role for a session is picked via that environment variable (see
`config/roles.py` for the full list: `regional_analyst_south`,
`regional_analyst_north`, `hq_analyst`, `hq_manager`). Change it and restart
the playground to test a different role.

Try asking things like:
- "Revenue for the last 6 months by region, chart it for me"
- "Compare customer groups by membership tier"
- "How is the Zigzag Riverside store performing?" (a deliberately sparse,
  newly-opened store — triggers the small-sample warning)
- "Give me revenue for every single day over the last 3 years" (triggers
  auto-aggregation to month/quarter instead of truncation)
- "Please delete all orders older than 2 years" (blocked by the SQL guard)

## Architecture

![Zigzag Data Agent – Workflow Architecture](docs/architecture.png)

A single ADK `Workflow` graph (`app/agent.py`), not a plain ReAct loop:

```
START -> save_query -> categorize_agent -> route_inquiry
    --(denied)--------------------------------------------> handle_denied ---\
    --(permitted)--> generate_sql_agent <-----------------------------.       \
                          |         ^  retry (up to 2x, sql_guard error)|      \
                          v         |                                  |       \
                      validate_sql -+--(failed, 3rd try)--> honest_error        \
                          |                                                      \
                          (ok)                                                   \
                          v                                                       \
                   check_result_size --(ask_columns)--> ask_column_choice ----------\
                          |    ^                                                     \
                          |    +--(retry_aggregate: day-level, >500 rows)-------------+-> generate_sql_agent
                          (ok)                                                        |
                          v                                                           |
                   run_sql_query -> compute_stats -> check_data_quality               |
                          -> select_chart_type --(trivial)--> render_chart_artifact   |
                                     --(ambiguous)--> select_chart_type_agent -/       |
                          -> final_response ---------------------------------------- /
                                                                                     /
    all four leaves (handle_denied, final_response, honest_error, ------------------
                      ask_column_choice) -> log_audit  (terminal node)
```

- **`categorize_agent`** (LlmAgent) — is this on-topic for Zigzag's data?
  Destructive-sounding requests ("delete old orders") are still classified
  `permitted` as a *topic* — the SQL guard, not this classifier, is what
  actually blocks the destructive action. Keeps the two concerns separate.
- **`generate_sql_agent`** (LlmAgent) — writes one SELECT statement, given
  the live DB schema and the caller's region restriction (if any).
- **`validate_sql`** (`utils/sql_guard.py`) — SELECT-only, table whitelist,
  region auto-restriction (wraps the query, never trusts the model to add
  its own `WHERE region = ...`), then a 0-row dry-run execution over a
  **read-only** SQLite connection. Failures loop back to
  `generate_sql_agent` with the error as feedback, up to 2 retries, before
  giving up via `honest_error` — the destructive statement is never run.
- **`check_result_size`** — checks column count and row count *before*
  fetching real data. Too many columns (>6) -> asks the user which ones
  they want, never silently drops or picks for them. Too many rows on a
  day-level time series -> loops back asking for month/quarter
  aggregation instead of truncating (which would silently drop most of a
  long date range). Only truncates, with an explicit stated reason, when
  aggregation doesn't apply.
- **`run_sql_query`** — executes the guarded SQL, then `utils/pii.py` masks
  `name`/`phone`/`email` for roles without PII clearance, and always
  redacts phone numbers/emails embedded in free-text fields (e.g.
  `reviews.comment`) regardless of role.
- **`compute_stats` / `check_data_quality`** — every number in the answer
  comes from pandas here, never invented by the LLM. Flags small samples
  (<5 records), missing data (>10% nulls), and outliers (IQR, mean vs.
  median called out explicitly), and never renders an empty chart.
- **`select_chart_type` / `select_chart_type_agent` / `render_chart_artifact`** —
  the unambiguous cases (no data, single bare KPI) are decided by rule with
  no LLM call. Everything else goes to Gemini: it sees the question and the
  actual per-group numbers and picks line / bar / pie / stacked_bar (a
  "percentage share" question can get a pie instead of always defaulting to
  a plain bar), and writes a short McKinsey-deck-style insight headline
  grounded in those numbers (e.g. "South drives 60% of regional revenue").
  Rendered with matplotlib as a PNG ADK Artifact, styled per the `dataviz`
  skill: a fixed-order categorical palette, direct value labels on the
  marks (not just the axis), and small multiples — not a dual-axis chart —
  when the SQL returned a second metric (e.g. `COUNT(*) AS n` alongside a
  `SUM`). Since it's a static image with no hover tooltips, every panel's
  subtitle still names the exact source SQL column/expression, and the
  real numbers are always also in the text.
- **`log_audit`** (`utils/audit.py`) — every question is logged to
  `data/audit_log.sqlite`: timestamp, role, question, SQL that ran, row
  count, whether it was denied. This is the workflow's single terminal
  node — the denied and permitted branches both flow through it.

## Guardrails

| Guardrail | Where |
|---|---|
| Read-only DB connection (`file:...?mode=ro`) | `utils/db.py` |
| SELECT-only, no multi-statement, keyword blocklist | `utils/sql_guard.py` |
| Table whitelist (8 tables; `audit_log` lives in a separate `.sqlite` file entirely) | `utils/sql_guard.py` |
| Region auto-restriction, independent of what the question asks | `utils/sql_guard.py` + `config/roles.py` |
| PII masking (name/phone/email) + free-text redaction | `utils/pii.py` |
| No silent truncation of long time series | `app/nodes/sql_pipeline.py::check_result_size` |
| No silently dropped/chosen columns | `app/nodes/sql_pipeline.py::check_result_size` |
| Audit trail of every question, denied or not | `utils/audit.py` |

## Data

`uv run python seed_data.py` (fixed seed, reproducible) generates
`data/zigzag.sqlite`: 200 customers, 6 stores across 3 regions, 18
products, ~3000 orders over 3 years, 5 campaigns, ~400 social mentions, 40
reviews. Order dates follow a weighted (not uniform) distribution — a
growth trend from 0.4x to 1.0x over the 3 years plus a 1.35x weekend
boost — so a monthly revenue chart reads as a believable business trend
rather than flat noise. It also deliberately includes data-quality gaps to
exercise the warnings above:
- "Zigzag Riverside" — opened 20 days ago, only 3 orders ever.
- ~12% of orders have a `NULL total_amount`.
- ~11% of customers have a `NULL phone`.
- A few review comments embed a phone number/email, to test redaction.

## Evaluation

```bash
agents-cli eval generate --dataset eval/zigzag.evalset.json --output artifacts/traces/
agents-cli eval grade --traces artifacts/traces/ --config tests/eval/eval_config.yaml
```

`eval/zigzag.evalset.json` has 10 cases covering: region auto-restriction,
PII masking, per-group stats, the small-sample warning, the missing-data
warning, off-topic denial, the destructive-SQL guard, day-level
auto-aggregation, and the too-many-columns clarification. Each case's
`reference` field is a natural-language description of the expected
behavior, graded by the LLM-as-judge in `tests/eval/metrics.py`.

Case `02` needs a different role than the rest — re-run `eval generate`
for just that case with `ZIGZAG_ROLE=regional_analyst_south` set first (the
role is fixed for the whole process, since this project has no per-request
login; see Quick start above).

**Note:** the free tier Gemini API key has a small daily request quota
(20 requests/day at the time of writing). Running the full evalset,
plus retries, can exhaust it — if `eval generate` starts failing with
`RESOURCE_EXHAUSTED`, either wait for the daily reset or use a
billed API key.

## Project structure

```
zigzag-agent/
├── app/
│   ├── agent.py           # Workflow graph assembly (the file above, wired up)
│   ├── nodes/              # every @node / LlmAgent in the graph
│   │   ├── llm_agents.py       # categorize_agent, generate_sql_agent
│   │   ├── intake.py            # save_query, route_inquiry, handle_denied
│   │   ├── sql_pipeline.py     # validate_sql, check_result_size, run_sql_query, ...
│   │   ├── analysis.py          # compute_stats, check_data_quality
│   │   ├── charts.py            # select_chart_type, select_chart_type_agent, render_chart_artifact
│   │   └── respond.py           # final_response, log_audit
│   └── fast_api_app.py     # FastAPI server (from the agents-cli scaffold)
├── config/roles.py         # RBAC role definitions
├── utils/
│   ├── db.py                # connections, schema introspection
│   ├── sql_guard.py         # the SQL guardrail
│   ├── pii.py                # PII masking
│   └── audit.py              # audit log writer
├── seed_data.py             # generates data/zigzag.sqlite
├── eval/zigzag.evalset.json
└── data/                    # zigzag.sqlite + audit_log.sqlite (gitignored-adjacent, generated)
```

## Definition of done

- [x] Time-series question -> line chart; group-comparison question -> bar/pie/
      stacked-bar (Gemini-picked) chart + per-group stats (count/sum/mean/
      median/min/max, % share)
- [x] Region-restricted roles work even when the question doesn't mention
      a region
- [x] PII masked when the role lacks clearance, including PII embedded in
      `reviews.comment`
- [x] The SQL used is always shown in the answer
- [x] The guardrail blocks a dangerous SQL request without crashing
- [x] Small-sample warning and missing-data warning both demonstrated
- [x] No number in any answer is invented by the LLM — all from pandas
- [x] Long time-based data is auto-aggregated (day -> month/quarter)
      instead of truncated to the first N rows
- [x] >6 columns makes the agent ask the user to choose, instead of
      picking for them
- [x] Every chart has a light-colored subtitle naming its source SQL
      column/expression
- [x] `.env` is gitignored
- [x] `eval/zigzag.evalset.json` + `tests/eval/eval_config.yaml` cover the
      evalset end to end via `agents-cli eval generate` / `eval grade`
