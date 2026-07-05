"""PII masking applied to query results before they ever reach the LLM or the user.

Masking happens on the pandas DataFrame returned by run_sql_query, based on
column name, so it works no matter which node touches the data afterwards.
"""

from __future__ import annotations

import re

import pandas as pd

_EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
# Vietnamese-style and generic phone numbers: 8-12 digits, optionally
# grouped with spaces/dots/dashes and an optional leading +.
_PHONE_RE = re.compile(r"(?:\+?\d[\d .-]{6,12}\d)")

NAME_COLUMNS = {"name"}
PHONE_COLUMNS = {"phone"}
EMAIL_COLUMNS = {"email"}
FREE_TEXT_COLUMNS = {"comment"}


def mask_phone(value: object) -> object:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return value
    s = str(value)
    digits = re.sub(r"\D", "", s)
    if len(digits) < 7:
        return "***"
    return f"{digits[:3]}***{digits[-4:]}"


def mask_email(value: object) -> object:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return value
    s = str(value)
    if "@" not in s:
        return "[REDACTED]"
    local, _, domain = s.partition("@")
    if len(local) <= 1:
        return f"*@{domain}"
    return f"{local[0]}***@{domain}"


def redact_free_text(value: object) -> object:
    """Strips embedded phone numbers/emails out of free-text fields."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return value
    s = str(value)
    s = _EMAIL_RE.sub("[REDACTED]", s)
    s = _PHONE_RE.sub("[REDACTED]", s)
    return s


def mask_dataframe(
    df: pd.DataFrame, *, pii_allowed: bool, sql: str | None = None
) -> pd.DataFrame:
    """Masks PII columns in-place-equivalent (returns a copy).

    If pii_allowed is True, returns df unchanged except for free-text
    redaction, which always applies regardless of role — reviews.comment
    is meant to hold customer feedback, not a channel to leak contact
    details even to roles cleared for structured PII.
    """
    df = df.copy()

    for col in df.columns:
        lower = col.lower()
        if lower in FREE_TEXT_COLUMNS:
            df[col] = df[col].apply(redact_free_text)

    if pii_allowed:
        return df

    is_customer_query = True
    if sql is not None:
        is_customer_query = bool(re.search(r"\bcustomers\b", sql, re.IGNORECASE))

    for col in df.columns:
        lower = col.lower()
        if lower in PHONE_COLUMNS:
            df[col] = df[col].apply(mask_phone)
        elif lower in EMAIL_COLUMNS:
            df[col] = df[col].apply(mask_email)
        elif lower in NAME_COLUMNS and is_customer_query:
            id_col = next(
                (c for c in df.columns if c.lower() in ("customer_id", "id")),
                None,
            )
            if id_col is not None:
                df[col] = df[id_col].apply(lambda v: f"Customer #{v}")
            else:
                df[col] = "[REDACTED NAME]"

    return df


if __name__ == "__main__":
    assert mask_phone("0901234567") == "090***4567"
    assert mask_email("jane.doe@example.com") == "j***@example.com"
    assert redact_free_text(
        "Call me at 0901234567 or jane@example.com please"
    ) == "Call me at [REDACTED] or [REDACTED] please"

    test_df = pd.DataFrame(
        {
            "id": [1, 2],
            "name": ["Jane Doe", "John Smith"],
            "phone": ["0901234567", None],
            "email": ["jane@example.com", "john@example.com"],
            "comment": ["reach me at 0909998888", "great coffee!"],
        }
    )
    masked = mask_dataframe(test_df, pii_allowed=False)
    assert list(masked["name"]) == ["Customer #1", "Customer #2"]
    assert masked["phone"].iloc[0] == "090***4567"
    assert masked["email"].iloc[0] == "j***@example.com"
    assert "[REDACTED]" in masked["comment"].iloc[0]

    unmasked = mask_dataframe(test_df, pii_allowed=True)
    assert list(unmasked["name"]) == ["Jane Doe", "John Smith"]
    assert "[REDACTED]" in unmasked["comment"].iloc[0]  # always redacted

    print("OK: utils/pii.py smoke test passed.")
