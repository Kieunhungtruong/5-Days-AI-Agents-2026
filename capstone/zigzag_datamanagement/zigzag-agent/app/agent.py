# ruff: noqa
"""Zigzag Data Agent — natural-language BI over a simulated F&B chain DB.

Graph (see README for the full write-up):

    START -> save_query -> categorize_agent -> route_inquiry
        --(denied)--> handle_denied ------------------------------\
        --(permitted)--> generate_sql_agent <-> validate_sql        \
                              (retry loop, up to 2x)                 \
                          validate_sql --(failed)--> honest_error -----\
                          validate_sql --(ok)--> check_result_size      \
                              --(ask_columns)--> ask_column_choice -------\
                              --(retry_aggregate)--> generate_sql_agent   |
                              --(ok)--> run_sql_query -> compute_stats -> |
                                  check_data_quality -> select_chart_type |
                                      --(trivial: no data / single KPI)--> render_chart_artifact
                                      --(ambiguous)--> select_chart_type_agent -> render_chart_artifact
                                  -> final_response
                                                                          |
        all four leaves ---------------------------------------------> log_audit (terminal)
"""

from __future__ import annotations

from dotenv import load_dotenv
load_dotenv()

from google.adk.apps import App
from google.adk.workflow import Workflow

from app.nodes.analysis import check_data_quality, compute_stats
from app.nodes.charts import render_chart_artifact, select_chart_type
from app.nodes.intake import handle_denied, route_inquiry, save_query
from app.nodes.llm_agents import categorize_agent, generate_sql_agent, select_chart_type_agent
from app.nodes.respond import final_response, log_audit
from app.nodes.sql_pipeline import (
    ask_column_choice,
    check_result_size,
    honest_error,
    run_sql_query,
    validate_sql,
)

root_agent = Workflow(
    name="zigzag_data_agent",
    edges=[
        (
            "START",
            save_query,
            categorize_agent,
            route_inquiry,
            {"permitted": generate_sql_agent, "denied": handle_denied},
        ),
        (generate_sql_agent, validate_sql),
        (
            validate_sql,
            {
                "retry": generate_sql_agent,
                "ok": check_result_size,
                "failed": honest_error,
            },
        ),
        (
            check_result_size,
            {
                "ask_columns": ask_column_choice,
                "retry_aggregate": generate_sql_agent,
                "ok": run_sql_query,
            },
        ),
        (
            run_sql_query,
            compute_stats,
            check_data_quality,
            select_chart_type,
        ),
        (
            select_chart_type,
            {"trivial": render_chart_artifact, "ambiguous": select_chart_type_agent},
        ),
        (select_chart_type_agent, render_chart_artifact),
        (render_chart_artifact, final_response),
        (handle_denied, log_audit),
        (final_response, log_audit),
        (honest_error, log_audit),
        (ask_column_choice, log_audit),
    ],
)

app = App(
    root_agent=root_agent,
    name="app",
)
