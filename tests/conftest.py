"""Pytest configuration and shared fixtures."""
import os

import pytest


@pytest.fixture(autouse=True)
def _stub_env(monkeypatch):
    """Provide stub values for any env vars that pydantic-settings requires."""
    stubs = {
        "CONVEX_EMAIL": "ci@example.com",
        "CONVEX_PASSWORD": "ci-stub",
        "OLLAMA_HOST": "http://localhost:11434",
        "FRED_API_KEY": "ci-stub",
        "DISCORD_WEBHOOK_URL": "https://example.com/webhook",
        "DATABASE_URL": "postgresql+psycopg://intel:intel@localhost:5432/trading_intel",
    }
    for k, v in stubs.items():
        monkeypatch.setenv(k, v)
    # 2026-12-20: the post list (trading_intel/posts) uses its starting values in tests - no database, no saved copy
    monkeypatch.setenv("TI_POSTS_DB", "off")
    from trading_intel.posts import routes

    routes.forget()
    yield
    routes.forget()
