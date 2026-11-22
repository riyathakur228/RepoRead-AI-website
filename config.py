"""Application configuration for RepoRead AI.

All secrets are read from environment variables (or a local .env file).
No API key is ever sent to the browser.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent

# Load local env files when present. Values already in the process environment
# always win; .env.local is read first so it takes precedence over .env.
load_dotenv(BASE_DIR / ".env.local")
load_dotenv(BASE_DIR / ".env")


def _as_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _as_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


class Config:
    """Flask configuration object."""

    SECRET_KEY = os.getenv("SECRET_KEY", "reporead-local-development-key")
    JSON_SORT_KEYS = False
    MAX_CONTENT_LENGTH = 32 * 1024  # 32 KB is plenty for a repository URL.

    # Persistence
    DATABASE_PATH = os.getenv("DATABASE_PATH", str(BASE_DIR / "instance" / "reporead.db"))

    # GitHub REST API
    GITHUB_API_BASE = os.getenv("GITHUB_API_BASE", "https://api.github.com")
    GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "").strip()
    GITHUB_TIMEOUT = _as_int("GITHUB_TIMEOUT", 20)
    # Private repositories are only analysed when explicitly enabled AND a
    # token is configured. The default stays public-only.
    ALLOW_PRIVATE_REPOS = _as_bool("ALLOW_PRIVATE_REPOS", False)

    # Gemini (official @google/genai JavaScript SDK, running in a local sidecar)
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
    GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    GEMINI_SERVICE_URL = os.getenv("GEMINI_SERVICE_URL", "http://127.0.0.1:5051").strip().rstrip("/")
    GEMINI_SERVICE_PORT = _as_int("GEMINI_SERVICE_PORT", 5051)
    GEMINI_SERVICE_AUTOSTART = _as_bool("GEMINI_SERVICE_AUTOSTART", True)
    GEMINI_NODE_BIN = os.getenv("GEMINI_NODE_BIN", "").strip()
    GEMINI_REQUEST_TIMEOUT = _as_int("GEMINI_REQUEST_TIMEOUT", 120)

    # AI provider (OpenAI-compatible by default, or Anthropic Messages API)
    LLM_PROVIDER = os.getenv("LLM_PROVIDER", "none").strip().lower()
    LLM_API_KEY = os.getenv("LLM_API_KEY", "").strip()
    LLM_MODEL = os.getenv("LLM_MODEL", "").strip()
    LLM_BASE_URL = os.getenv("LLM_BASE_URL", "").strip()
    LLM_TIMEOUT = _as_int("LLM_TIMEOUT", 60)
    LLM_MAX_CONTEXT_CHARS = _as_int("LLM_MAX_CONTEXT_CHARS", 48000)

    # Safe analysis limits
    MAX_TREE_ENTRIES = _as_int("MAX_TREE_ENTRIES", 8000)
    MAX_SOURCE_FILES = _as_int("MAX_SOURCE_FILES", 18)
    MAX_FILE_BYTES = _as_int("MAX_FILE_BYTES", 220000)
    MAX_CONTENT_FILE_BYTES = _as_int("MAX_CONTENT_FILE_BYTES", 90000)
    MAX_AI_FILES = _as_int("MAX_AI_FILES", 10)

    # The "Try a Sample Repository" button loads this real public repository.
    # It is analysed live through the GitHub API; no sample data is hardcoded.
    SAMPLE_REPO_URL = os.getenv(
        "SAMPLE_REPO_URL", "https://github.com/pallets/flask"
    ).strip()
    SAMPLE_REPO_LABEL = os.getenv("SAMPLE_REPO_LABEL", "pallets/flask").strip()

    @staticmethod
    def ensure_runtime_dirs() -> None:
        """Create folders that the application needs at runtime."""
        Path(Config.DATABASE_PATH).expanduser().resolve().parent.mkdir(
            parents=True, exist_ok=True
        )
