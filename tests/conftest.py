"""Shared pytest fixtures for RepoRead AI."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app import create_app  # noqa: E402  (path is configured above)


@pytest.fixture
def app(tmp_path):
    database_path = tmp_path / "reporead-test.db"
    application = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-secret",
            "DATABASE_PATH": str(database_path),
            "LLM_PROVIDER": "none",
            "LLM_API_KEY": "",
            "LLM_MODEL": "",
            "LLM_BASE_URL": "",
            # Never let a developer's real credentials change test expectations.
            "GITHUB_TOKEN": "",
            "GEMINI_API_KEY": "",
        }
    )
    yield application


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def app_context(app):
    with app.app_context():
        yield app

