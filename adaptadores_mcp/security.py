"""MCP security layer — RBAC guard and input sanitisation.

For the MVP demo scope every tool requires user_id="demo".
Production multi-user auth is out of scope (Phase 8+).
"""

from config.settings import settings


def validate_user_id(user_id: str) -> None:
    """Raise PermissionError if user_id is not the demo user.

    This is the single entry point for RBAC across all MCP tools.
    """
    if user_id != settings.DEMO_USER_ID:
        raise PermissionError(f"unauthorized user_id: {user_id!r}")


def sanitise_ticker(ticker: str) -> str:
    """Return the uppercase, stripped ticker or raise ValueError if empty."""
    clean = ticker.strip().upper()
    if not clean:
        raise ValueError("ticker is required")
    return clean
