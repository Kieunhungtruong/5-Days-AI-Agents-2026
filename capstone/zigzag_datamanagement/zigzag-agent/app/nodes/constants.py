"""Tunable thresholds shared across the workflow's nodes."""

MAX_SQL_RETRIES = 2  # up to 2 retries -> 3 attempts total before honest_error
MAX_AGGREGATE_RETRIES = 2
MAX_RESULT_COLUMNS = 6
ROW_LIMIT = 500
SMALL_SAMPLE_THRESHOLD = 5
MISSING_DATA_THRESHOLD = 0.10
