"""Unit tests for the RBAC/SQL/PII guardrails - no LLM calls, no network."""

from __future__ import annotations

import pandas as pd
import pytest

from config.roles import ROLES, get_current_role, get_role_config
from utils.pii import mask_dataframe, mask_email, mask_phone, redact_free_text
from utils.sql_guard import (
    SqlGuardError,
    apply_guard,
    enforce_table_whitelist,
    extract_tables,
    validate_select_only,
)


def test_roles_config_shape() -> None:
    assert set(ROLES) == {
        "regional_analyst_south",
        "regional_analyst_north",
        "hq_analyst",
        "hq_manager",
    }
    assert ROLES["regional_analyst_south"]["regions"] == ["South"]
    assert ROLES["hq_analyst"]["regions"] is None
    assert ROLES["hq_manager"]["pii"] is True


def test_get_current_role_env_var(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ZIGZAG_ROLE", "hq_manager")
    assert get_current_role() == "hq_manager"
    monkeypatch.delenv("ZIGZAG_ROLE")
    assert get_current_role() == "hq_analyst"


def test_get_current_role_rejects_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ZIGZAG_ROLE", "not_a_real_role")
    with pytest.raises(ValueError):
        get_current_role()


def test_get_role_config_rejects_unknown() -> None:
    with pytest.raises(ValueError):
        get_role_config("not_a_real_role")


@pytest.mark.parametrize(
    "bad_sql",
    [
        "DELETE FROM orders",
        "DROP TABLE customers",
        "SELECT 1; DROP TABLE orders;",
        "UPDATE orders SET total_amount = 0",
        "INSERT INTO orders (id) VALUES (1)",
        "SELECT * FROM orders -- sneaky comment",
    ],
)
def test_validate_select_only_blocks_dangerous_sql(bad_sql: str) -> None:
    with pytest.raises(SqlGuardError):
        validate_select_only(bad_sql)


def test_validate_select_only_allows_plain_select() -> None:
    validate_select_only("SELECT * FROM orders")


def test_extract_tables() -> None:
    tables = extract_tables(
        "SELECT o.id FROM orders o JOIN stores s ON o.store_id = s.id"
    )
    assert tables == {"orders", "stores"}


def test_enforce_table_whitelist_blocks_audit_log() -> None:
    with pytest.raises(SqlGuardError):
        enforce_table_whitelist("SELECT * FROM audit_log")


def test_apply_guard_wraps_region_filter() -> None:
    guarded, params = apply_guard(
        "SELECT region, SUM(total_amount) FROM orders JOIN stores "
        "ON orders.store_id = stores.id GROUP BY region",
        ["South"],
    )
    assert params == ["South"]
    assert "WHERE region IN (?)" in guarded


def test_apply_guard_no_restriction_passes_through() -> None:
    guarded, params = apply_guard("SELECT * FROM orders", None)
    assert params == []
    assert guarded == "SELECT * FROM orders"


def test_mask_phone_and_email() -> None:
    assert mask_phone("0901234567") == "090***4567"
    assert mask_phone(None) is None
    assert mask_email("jane.doe@example.com") == "j***@example.com"


def test_redact_free_text_strips_contact_info() -> None:
    redacted = redact_free_text("Call me at 0901234567 or jane@example.com please")
    assert "0901234567" not in redacted
    assert "jane@example.com" not in redacted
    assert "[REDACTED]" in redacted


def test_mask_dataframe_masks_pii_when_not_allowed() -> None:
    df = pd.DataFrame(
        {
            "id": [1, 2],
            "name": ["Jane Doe", "John Smith"],
            "phone": ["0901234567", None],
            "email": ["jane@example.com", "john@example.com"],
            "comment": ["reach me at 0909998888", "great coffee!"],
        }
    )
    masked = mask_dataframe(df, pii_allowed=False)
    assert list(masked["name"]) == ["Customer #1", "Customer #2"]
    assert masked["phone"].iloc[0] == "090***4567"
    assert masked["email"].iloc[0] == "j***@example.com"
    assert "[REDACTED]" in masked["comment"].iloc[0]


def test_mask_dataframe_keeps_pii_when_allowed_but_still_redacts_free_text() -> None:
    df = pd.DataFrame(
        {
            "id": [1],
            "name": ["Jane Doe"],
            "comment": ["reach me at 0909998888"],
        }
    )
    unmasked = mask_dataframe(df, pii_allowed=True)
    assert list(unmasked["name"]) == ["Jane Doe"]
    assert "[REDACTED]" in unmasked["comment"].iloc[0]
