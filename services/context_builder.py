"""Build the bounded repository context used by Gemini Q&A and PR Studio.

Everything in this module comes from evidence that was actually fetched from
GitHub during an analysis. Nothing here invents repository content.
"""

from __future__ import annotations

import json
import posixpath
from datetime import datetime, timezone
from typing import Any

from .file_analyzer import MANIFEST_NAMES
from .tree_utils import flatten_tree_paths

MAX_CONTEXT_CHARS = 48000
MAX_README_CHARS = 16000
MAX_FILE_CHARS = 6000
MAX_CONFIG_FILES = 10
MAX_SOURCE_FILES = 10

CONFIG_NAMES = {
    "tsconfig.json", "jsconfig.json", "vite.config.js", "vite.config.ts",
    "next.config.js", "next.config.mjs", "webpack.config.js", "babel.config.js",
    "dockerfile", "docker-compose.yml", "docker-compose.yaml", "compose.yml",
    "compose.yaml", "makefile", "tox.ini", "pytest.ini", "setup.cfg",
    "pyproject.toml", "requirements.txt", "package.json", "go.mod", "cargo.toml",
    "pom.xml", "build.gradle", "build.gradle.kts", "composer.json", "gemfile",
    ".env.example", ".env.sample", ".env.template",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _name(path: str) -> str:
    return posixpath.basename(path).lower()


def _load(value: Any, default: Any) -> Any:
    if not value:
        return default
    try:
        parsed = json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return default
    return parsed if parsed is not None else default


def _is_config(path: str) -> bool:
    name = _name(path)
    return name in CONFIG_NAMES or name in MANIFEST_NAMES or name.startswith("requirements")


def capture_repo_context(
    *,
    overview: dict[str, Any],
    tree: dict[str, Any],
    contents: dict[str, str],
    readme_path: str | None,
    important_files: list[dict[str, Any]],
    execution_flow: dict[str, Any],
    setup_guide: dict[str, Any],
    setup_guide_text: str,
    warnings: list[dict[str, Any]],
) -> dict[str, Any]:
    """Capture a bounded snapshot of loaded repository evidence."""
    # ``flatten_tree_paths`` returns a set for fast membership checks, but the
    # captured context is persisted as JSON. Keep a stable list for the stored
    # ``fileTree`` field.
    flat_paths = sorted(flatten_tree_paths(tree))
    allowed = set(flat_paths)
    readme = None
    if readme_path and readme_path in contents:
        readme = {"path": readme_path, "content": contents[readme_path][:MAX_README_CHARS]}

    important_paths = [item.get("path") for item in important_files if item.get("path") in allowed]
    configs: list[dict[str, str]] = []
    sources: list[dict[str, str]] = []
    budget = MAX_CONTEXT_CHARS - len(readme["content"] if readme else "")
    for path in sorted(contents):
        if path == readme_path or path not in allowed or budget <= 0:
            continue
        text = str(contents.get(path) or "")
        if not text.strip():
            continue
        excerpt = text[:MAX_FILE_CHARS]
        entry = {"path": path, "content": excerpt}
        if _is_config(path):
            if len(configs) < MAX_CONFIG_FILES:
                configs.append(entry)
                budget -= len(excerpt)
        elif path in important_paths and len(sources) < MAX_SOURCE_FILES:
            sources.append(entry)
            budget -= len(excerpt)
    # Keep the most relevant source files first (important-file order).
    rank = {path: index for index, path in enumerate(important_paths)}
    sources.sort(key=lambda item: rank.get(item["path"], 999))

    return {
        "capturedAt": _now(),
        "repository": {
            "owner": overview.get("owner"),
            "repo_name": overview.get("repo_name"),
            "full_name": overview.get("full_name"),
            "repo_url": overview.get("repo_url") or overview.get("html_url"),
            "html_url": overview.get("html_url"),
            "description": overview.get("description"),
            "branch": overview.get("default_branch"),
            "primary_language": overview.get("primary_language"),
            "languages": overview.get("languages", {}),
            "stars": overview.get("stargazers_count", 0),
            "license": overview.get("license"),
        },
        "tree": tree,
        "fileTree": flat_paths,
        "allowedPaths": sorted(allowed),
        "readme": readme,
        "configFiles": configs,
        "selectedFiles": sources,
        "analysis": {
            "architecture_summary": overview.get("architecture_summary") or "",
            "architecture_summary_source": overview.get("architecture_summary_source"),
            "analysis_mode": overview.get("analysis_mode"),
            "important_files": important_files,
            "important_folders": overview.get("important_folders", []),
            "execution_flow": execution_flow,
            "setup_guide": setup_guide,
            "setup_guide_text": setup_guide_text,
            "warnings": warnings,
        },
        "limitations": [
            "Only the file contents listed in selectedFiles, configFiles and readme were loaded.",
            "Paths in fileTree are known to exist, but their contents are UNKNOWN unless listed above.",
            "Execution flow is statically inferred from parsed imports, not verified runtime behaviour.",
        ],
    }


def load_repo_context(
    analysis_id: int,
    outputs: dict[str, Any],
    *,
    overview: dict[str, Any] | None = None,
    tree: dict[str, Any] | None = None,
    important_files: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Load stored context, with a graceful reconstruction for older analyses."""
    stored = _load((outputs or {}).get("repo_context_json"), None)
    if isinstance(stored, dict) and stored.get("allowedPaths"):
        return stored

    overview = overview or _load((outputs or {}).get("overview_json"), {})
    tree = tree or _load((outputs or {}).get("tree_json"), {})
    important_files = important_files or _load((outputs or {}).get("important_files_json"), [])
    flat_paths = sorted(flatten_tree_paths(tree))
    flow = _load((outputs or {}).get("execution_flow_json"), {})
    setup = _load((outputs or {}).get("setup_json"), {})
    return {
        "capturedAt": _now(),
        "repository": {
            "owner": overview.get("owner"),
            "repo_name": overview.get("repo_name"),
            "full_name": overview.get("full_name"),
            "repo_url": overview.get("repo_url"),
            "html_url": overview.get("html_url"),
            "description": overview.get("description"),
            "branch": overview.get("default_branch"),
            "primary_language": overview.get("primary_language"),
            "languages": overview.get("languages", {}),
            "stars": overview.get("stargazers_count", 0),
            "license": overview.get("license"),
        },
        "tree": tree,
        "fileTree": flat_paths,
        "allowedPaths": sorted(set(flat_paths)),
        "readme": None,
        "configFiles": [],
        "selectedFiles": [],
        "analysis": {
            "architecture_summary": overview.get("architecture_summary") or "",
            "architecture_summary_source": overview.get("architecture_summary_source"),
            "analysis_mode": overview.get("analysis_mode"),
            "important_files": important_files,
            "important_folders": overview.get("important_folders", []),
            "execution_flow": flow,
            "setup_guide": setup,
            "setup_guide_text": (outputs or {}).get("setup_guide_text") or "",
            "warnings": _load((outputs or {}).get("warnings_json"), []),
        },
        "limitations": [
            "This analysis was saved before repository contents were captured; file contents are UNKNOWN.",
            "Only the stored file tree and analysis results are available for grounding.",
        ],
    }


def context_size(context: dict[str, Any]) -> int:
    return len(json.dumps(context, ensure_ascii=False))
