"""API route, persistence and security tests.

GitHub access is replaced with in-memory fakes so these tests never depend on
network availability or the unauthenticated GitHub rate limit.
"""

from __future__ import annotations

import pytest

import database
import routes.api_routes as api_routes
from services.github_service import GitHubServiceError


def _fake_result(*, analysis_mode: str = "heuristic") -> dict:
    tree = {
        "name": "demo",
        "path": "",
        "type": "folder",
        "owner": "owner",
        "children": [
            {
                "name": "src",
                "path": "src",
                "type": "folder",
                "children": [
                    {"name": "app.py", "path": "src/app.py", "type": "file", "size": 42},
                ],
            },
            {"name": "README.md", "path": "README.md", "type": "file", "size": 24},
            {"name": ".env", "path": ".env", "type": "file", "size": 12},
        ],
    }
    overview = {
        "owner": "owner",
        "repo_name": "demo",
        "full_name": "owner/demo",
        "repo_url": "https://github.com/owner/demo",
        "html_url": "https://github.com/owner/demo",
        "description": "A tiny demo repository.",
        "default_branch": "main",
        "analysis_mode": analysis_mode,
        "architecture_summary": "A small Python application.",
        "architecture_summary_source": "heuristic",
        "languages": {"Python": 1200},
        "language_breakdown": [{"name": "Python", "bytes": 1200, "percent": 100.0}],
        "primary_language": "Python",
        "file_count": 3,
        "folder_count": 1,
        "tree_truncated": False,
        "important_folders": [],
        "readme_path": "README.md",
        "stargazers_count": 10,
        "forks_count": 2,
        "open_issues_count": 0,
        "license": "MIT",
        "topics": ["demo"],
        "created_at": "2020-01-01T00:00:00Z",
        "updated_at": "2024-01-01T00:00:00Z",
        "pushed_at": "2024-01-01T00:00:00Z",
        "archived": False,
        "important_file_count": 1,
        "setup_unknown_count": 0,
        "flow_node_count": 2,
        "generated_at": "2024-01-01T00:00:00Z",
    }
    important_files = [
        {
            "path": "src/app.py",
            "reason": "Likely entry point.",
            "score": 90,
            "is_likely_entry_point": True,
            "size": 42,
        }
    ]
    execution_flow = {
        "nodes": [
            {"id": "src/app.py", "label": "app.py", "path": "src/app.py", "kind": "entry"},
            {"id": "README.md", "label": "README.md", "path": "README.md", "kind": "docs"},
        ],
        "edges": [],
        "startup": [],
        "notes": [],
        "stats": {"node_count": 2, "edge_count": 0, "languages": ["Python"]},
        "legend": {"solid": "Detected import", "dashed": "Inferred startup"},
        "disclaimer": "Static analysis only. Not a runtime trace.",
    }
    setup_guide = {
        "steps": [
            {
                "order": 1,
                "title": "Required prerequisites",
                "kind": "prerequisites",
                "description": "Runtime facts.",
                "facts": [
                    {"text": "Python 3.11", "source": "pyproject.toml", "unknown": False}
                ],
                "commands": [],
                "notes": [],
                "sources": ["pyproject.toml"],
                "unknown": False,
            },
            {
                "order": 2,
                "title": "Install dependencies",
                "kind": "install",
                "description": "Documented commands.",
                "facts": [],
                "commands": [
                    {
                        "command": "pip install -r requirements.txt",
                        "source": "README.md",
                        "documented": True,
                        "derived": False,
                        "note": "Documented in repository documentation.",
                    }
                ],
                "notes": [],
                "sources": ["README.md"],
                "unknown": False,
            },
        ],
        "environment_variables": [],
        "entry_point_candidates": ["src/app.py"],
        "unknowns": [],
        "notes": ["RepoRead AI never executes commands."],
        "sources": ["README.md", "pyproject.toml"],
        "has_readme": True,
        "documented_command_count": 1,
    }
    file_summaries = [
        {
            "path": "src/app.py",
            "file_type": "Python",
            "purpose": "Application entry point.",
            "summary": "Defines main().",
            "important_symbols": [{"name": "main", "kind": "function", "line": 1}],
            "imports": [],
            "related_files": [],
            "importance_reason": "Likely entry point.",
            "confidence": "high",
            "is_ai": False,
        }
    ]
    ai_metadata = {
        "enabled": False,
        "provider": "none",
        "model": None,
        "attempted": False,
        "succeeded": False,
        "mode": "heuristic",
        "file_explanations": 0,
        "setup_commands_added": 0,
        "rejected_setup_commands": 0,
    }
    return {
        "overview": overview,
        "tree": tree,
        "important_files": important_files,
        "execution_flow": execution_flow,
        "setup_guide": setup_guide,
        "setup_guide_text": "RUN THIS PROJECT LOCALLY\n...",
        "warnings": [],
        "file_summaries": file_summaries,
        "analysis_mode": analysis_mode,
        "ai_metadata": ai_metadata,
    }


@pytest.fixture
def completed_analysis(client, monkeypatch):
    """Create one completed analysis through the real POST route."""
    monkeypatch.setattr(api_routes, "analyze_repository", lambda repo_url: _fake_result())
    response = client.post("/api/analyze", json={"repo_url": "https://github.com/owner/demo"})
    assert response.status_code == 201
    return response.get_json()


def test_health_and_public_config_do_not_leak_secrets(client):
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.get_json()["status"] == "ok"

    config = client.get("/api/config").get_json()
    assert config["ai"]["enabled"] is False
    assert config["ai"]["label"] == "Deterministic fallback"
    assert config["github_token_configured"] is False
    assert "LLM_API_KEY" not in config
    assert "GITHUB_TOKEN" not in config


@pytest.mark.parametrize(
    "body",
    [
        None,
        {},
        {"repo_url": 123},
        {"repo_url": ""},
        {"repo_url": "http://github.com/owner/repo"},
        {"repo_url": "https://gitlab.com/owner/repo"},
        {"repo_url": "https://github.com/owner/repo/issues/1"},
    ],
)
def test_analyze_rejects_invalid_requests(client, body):
    response = client.post("/api/analyze", json=body)
    assert response.status_code == 400
    payload = response.get_json()
    assert payload["error"]["code"] in {"invalid_request", "invalid_repo_url"}


def test_analyze_rejects_non_json_body(client):
    response = client.post("/api/analyze", data="not json", content_type="text/plain")
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "invalid_request"


def test_analyze_success_persists_every_payload(client, completed_analysis):
    payload = completed_analysis
    assert payload["status"] == "completed"
    assert payload["owner"] == "owner"
    assert payload["repo_name"] == "demo"
    assert payload["analysis_mode"] == "heuristic"
    assert payload["ai"]["label"] == "Deterministic fallback"
    assert payload["overview"]["full_name"] == "owner/demo"
    assert payload["important_files"][0]["path"] == "src/app.py"
    assert payload["setup_guide"]["steps"][1]["commands"][0]["command"] == "pip install -r requirements.txt"
    assert payload["execution_flow"]["disclaimer"].startswith("Static analysis only")

    analysis_id = payload["analysis_id"]

    saved = client.get(f"/api/analysis/{analysis_id}")
    assert saved.status_code == 200
    saved_payload = saved.get_json()
    assert saved_payload["analysis_id"] == analysis_id
    assert saved_payload["overview"]["description"] == "A tiny demo repository."
    assert saved_payload["warnings"] == []

    tree = client.get(f"/api/analysis/{analysis_id}/tree")
    assert tree.status_code == 200
    tree_payload = tree.get_json()
    assert tree_payload["tree"]["path"] == ""
    assert tree_payload["file_count"] == 3
    assert tree_payload["folder_count"] == 1

    setup = client.get(f"/api/analysis/{analysis_id}/setup")
    assert setup.status_code == 200
    setup_payload = setup.get_json()
    assert setup_payload["analysis_id"] == analysis_id
    assert "steps" in setup_payload["setup_guide"]
    assert "RUN THIS PROJECT LOCALLY" in setup_payload["setup_guide_text"]

    history = client.get("/api/history")
    assert history.status_code == 200
    history_payload = history.get_json()
    assert history_payload["total"] == 1
    assert history_payload["stats"] == {"total": 1, "completed": 1, "repositories": 1}
    assert history_payload["items"][0]["id"] == analysis_id


def test_missing_analysis_returns_404(client):
    for url in (
        "/api/analysis/9999",
        "/api/analysis/9999/tree",
        "/api/analysis/9999/setup",
        "/api/analysis/9999/file?path=README.md",
    ):
        response = client.get(url)
        assert response.status_code == 404, url
        assert response.get_json()["error"]["code"] == "analysis_not_found"


def test_file_endpoint_returns_cached_explanation(client, completed_analysis):
    analysis_id = completed_analysis["analysis_id"]
    response = client.get(f"/api/analysis/{analysis_id}/file?path=src/app.py")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["source"] == "cache"
    assert payload["file"]["path"] == "src/app.py"
    assert payload["file"]["cached"] is True
    assert payload["file"]["source_url"].endswith("/blob/main/src/app.py")
    assert payload["file"]["important_symbols"][0]["name"] == "main"


@pytest.mark.parametrize("path", [".env", "config/id_rsa", "certs/server.pem", "keys/app.key"])
def test_file_endpoint_blocks_sensitive_files(client, completed_analysis, path):
    analysis_id = completed_analysis["analysis_id"]
    response = client.get(f"/api/analysis/{analysis_id}/file", query_string={"path": path})
    assert response.status_code == 403
    assert response.get_json()["error"]["code"] == "sensitive_file"


def test_file_endpoint_rejects_unknown_and_empty_paths(client, completed_analysis):
    analysis_id = completed_analysis["analysis_id"]

    empty = client.get(f"/api/analysis/{analysis_id}/file")
    assert empty.status_code == 400
    assert empty.get_json()["error"]["code"] == "invalid_path"

    unknown = client.get(
        f"/api/analysis/{analysis_id}/file", query_string={"path": "src/missing.py"}
    )
    assert unknown.status_code == 404
    assert unknown.get_json()["error"]["code"] == "file_not_found"


def test_explain_fetches_content_and_stores_heuristic_summary(client, completed_analysis, monkeypatch):
    class FakeClient:
        def __init__(self, config, branch=None):
            self.branch = branch

        def get_file(self, owner, repo, branch, path, max_bytes):
            return {
                "path": path,
                "text": "def main():\n    return 'hello'\n",
                "size": 32,
                "binary": False,
                "too_large": False,
            }

    monkeypatch.setattr(api_routes, "GitHubClient", FakeClient)
    analysis_id = completed_analysis["analysis_id"]

    response = client.post(
        f"/api/analysis/{analysis_id}/explain", json={"path": "src/app.py"}
    )
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["source"] == "heuristic"
    assert payload["file"]["cached"] is False
    assert payload["file"]["is_ai"] is False

    # The forced explanation updates the cache used by later GET requests.
    cached = client.get(f"/api/analysis/{analysis_id}/file?path=src/app.py")
    assert cached.status_code == 200
    assert cached.get_json()["file"]["cached"] is True


def test_explain_rejects_binary_payload(client, completed_analysis, monkeypatch):
    class BinaryClient:
        def __init__(self, config, branch=None):
            pass

        def get_file(self, owner, repo, branch, path, max_bytes):
            return {"path": path, "text": "", "size": 8, "binary": True, "too_large": False}

    monkeypatch.setattr(api_routes, "GitHubClient", BinaryClient)
    analysis_id = completed_analysis["analysis_id"]

    response = client.post(
        f"/api/analysis/{analysis_id}/explain", json={"path": "src/app.py"}
    )
    assert response.status_code == 415
    assert response.get_json()["error"]["code"] == "unsupported_file_type"


def test_failed_github_analysis_is_persisted_and_retrievable(client, monkeypatch):
    def raise_not_found(repo_url):
        raise GitHubServiceError(404, "repo_not_found", "Repository not found.")

    monkeypatch.setattr(api_routes, "analyze_repository", raise_not_found)
    response = client.post(
        "/api/analyze", json={"repo_url": "https://github.com/owner/missing"}
    )
    assert response.status_code == 404
    assert response.get_json()["error"]["code"] == "repo_not_found"

    history = client.get("/api/history").get_json()
    assert history["total"] == 1
    failed = history["items"][0]
    assert failed["status"] == "failed"
    assert failed["error_code"] == "repo_not_found"
    assert history["stats"] == {"total": 1, "completed": 0, "repositories": 1}

    detail = client.get(f"/api/analysis/{failed['id']}")
    assert detail.status_code == 200
    detail_payload = detail.get_json()
    assert detail_payload["status"] == "failed"
    assert detail_payload["error"]["code"] == "repo_not_found"

    tree = client.get(f"/api/analysis/{failed['id']}/tree")
    assert tree.status_code == 409
    assert tree.get_json()["error"]["code"] == "analysis_not_ready"


def test_unexpected_analysis_failure_returns_safe_error(client, monkeypatch):
    def explode(repo_url):
        raise RuntimeError("secret internal detail")

    monkeypatch.setattr(api_routes, "analyze_repository", explode)
    response = client.post(
        "/api/analyze", json={"repo_url": "https://github.com/owner/demo"}
    )
    assert response.status_code == 500
    payload = response.get_json()
    assert payload["error"]["code"] == "analysis_failed"
    assert "secret internal detail" not in payload["error"]["message"]


def test_history_pagination_validation_and_clamping(client, completed_analysis):
    default = client.get("/api/history").get_json()
    assert default["limit"] == 50
    assert default["offset"] == 0

    clamped_low = client.get("/api/history?limit=0&offset=-5").get_json()
    assert clamped_low["limit"] == 1
    assert clamped_low["offset"] == 0

    clamped_high = client.get("/api/history?limit=1000").get_json()
    assert clamped_high["limit"] == 100

    for query in ("limit=abc", "offset=abc"):
        response = client.get(f"/api/history?{query}")
        assert response.status_code == 400
        assert response.get_json()["error"]["code"] == "invalid_query"


def test_unknown_api_endpoint_and_method_return_json_errors(client):
    missing = client.get("/api/does-not-exist")
    assert missing.status_code == 404
    assert missing.get_json()["error"]["code"] == "not_found"

    wrong_method = client.get("/api/analyze")
    assert wrong_method.status_code == 405
    assert wrong_method.get_json()["error"]["code"] == "method_not_allowed"


def test_analyze_rejects_oversized_payload(client):
    response = client.post(
        "/api/analyze",
        data=b"x" * (33 * 1024),
        content_type="application/json",
    )
    assert response.status_code == 413
    assert response.get_json()["error"]["code"] == "payload_too_large"


def test_database_direct_persistence_round_trip(app_context):
    analysis_id = database.create_analysis(
        "owner", "demo", "https://github.com/owner/demo", "main"
    )
    assert database.get_analysis(analysis_id)["status"] == "processing"

    database.save_analysis(
        analysis_id,
        overview=_fake_result()["overview"],
        tree=_fake_result()["tree"],
        important_files=_fake_result()["important_files"],
        execution_flow=_fake_result()["execution_flow"],
        setup_guide=_fake_result()["setup_guide"],
        setup_guide_text="guide",
        warnings=[{"code": "demo", "message": "Demo warning.", "severity": "info"}],
        file_summaries=_fake_result()["file_summaries"],
        ai_metadata=_fake_result()["ai_metadata"],
    )

    log = database.get_analysis(analysis_id)
    assert log["status"] == "completed"
    assert log["file_count"] == 3
    assert log["folder_count"] == 1
    assert log["primary_language"] == "Python"

    outputs = database.get_outputs(analysis_id)
    assert outputs["setup_guide_text"] == "guide"
    assert '"Demo warning."' in outputs["warnings_json"]

    summary = database.get_file_summary(analysis_id, "src/app.py")
    assert summary["summary"] == "Defines main()."
    assert summary["symbols"][0]["name"] == "main"

    items, total = database.list_history()
    assert total == 1
    assert items[0]["id"] == analysis_id
    assert database.history_stats()["completed"] == 1
