"""Role-based access control config for the Zigzag Data Agent.

No real auth system: for this playground, the caller's role is picked
via the ZIGZAG_ROLE environment variable (see .env.example).
"""

from __future__ import annotations

import os
from typing import TypedDict

ROLE_ENV_VAR = "ZIGZAG_ROLE"
DEFAULT_ROLE = "hq_analyst"


class RoleConfig(TypedDict):
    regions: list[str] | None  # None = all regions allowed
    pii: bool


ROLES: dict[str, RoleConfig] = {
    "regional_analyst_south": {"regions": ["South"], "pii": False},
    "regional_analyst_north": {"regions": ["North"], "pii": False},
    "hq_analyst": {"regions": None, "pii": False},
    "hq_manager": {"regions": None, "pii": True},
}


def get_current_role() -> str:
    """Resolves the active role for this session from the environment."""
    role = os.environ.get(ROLE_ENV_VAR, DEFAULT_ROLE)
    if role not in ROLES:
        raise ValueError(
            f"Unknown role {role!r} in {ROLE_ENV_VAR}. Valid roles: "
            f"{sorted(ROLES)}"
        )
    return role


def get_role_config(role: str) -> RoleConfig:
    if role not in ROLES:
        raise ValueError(f"Unknown role {role!r}. Valid roles: {sorted(ROLES)}")
    return ROLES[role]


if __name__ == "__main__":
    for name, cfg in ROLES.items():
        print(f"{name}: regions={cfg['regions']} pii={cfg['pii']}")
    os.environ[ROLE_ENV_VAR] = "hq_manager"
    assert get_current_role() == "hq_manager"
    os.environ.pop(ROLE_ENV_VAR)
    assert get_current_role() == DEFAULT_ROLE
    print("OK: config/roles.py smoke test passed.")
