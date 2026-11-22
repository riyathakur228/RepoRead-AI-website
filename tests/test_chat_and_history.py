"""Tests for the repository chatbot, history management and detailed explanations.

These tests never touch the network: the analysis is created through the real
POST route with the GitHub layer replaced by an in-memory fake, exactly like
the other API tests in this suite.
"""

from __future__ import annotations

import pytest

import database
import routes.api_routes as api_routes


def _analysis_payload() -> dict:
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
                    {"name": "database.py", "path": "src/database.py", "type": "file", "size": 24},
                ],
            },
            {"name": "README.md", "path": "README.md", "type": "file", "size": 24},
            {"name": "requirements.txt", "path": "requirements.txt", "type": "file", "size": 10},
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
        "analysis_mode": "heuristic",
        "architecture_summary": "A small Python application with a single src package.",
        "architecture_summary_source": "heuristic",
        "languages": {"Python": 1200},
        "language_breakdown": [{"name": "Python", "bytes": 1200, "percent": 100.0}],
        "primary_language": "Python",
        "file_count": 4,
        "folder_count": 1,
        "tree_truncated": False,
        "important_folders": [
            {
                "path": "src",
                "file_count": 2,
                "description": "Application source code.",
                "documented": True,
            }
        ],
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
        "important_file_count": 2,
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
        },
        {
            "path": "src/database.py",
            "reason": "Database access module.",
            "score": 70,
            "is_likely_entry_point": False,
            "size": 24,
        },
    ]
    execution_flow = {
        "nodes": [
            {
                "id": "n1",
                "label": "app.py",
                "path": "src/app.py",
                "kind": "entry",
                "role": "Entry-point candidate",
            },
            {
                "id": "n2",
                "label": "database.py",
                "path": "src/database.py",
                "kind": "file",
                "role": "Module",
            },
        ],
        "edges": [
            {
                "from": "n1",
                "to": "n2",
                "type": "import",
                "label": "import",
                "evidence": "src/app.py",
            }
        ],
        "startup": {
            "command": "python src/app.py",
            "entry_path": "src/app.py",
            "source": "README.md",
            "documented": True,
        },
        "notes": [],
        "stats": {
            "node_count": 2,
            "detected_import_edges": 1,
            "inferred_edges": 0,
            "languages": ["Python"],
        },
        "legend": {"import": "Detected import", "inferred": "Inferred startup"},
        "disclaimer": "Static analysis only. Not a runtime trace.",
    }
    setup_guide = {
        "steps": [
            {
                "order": 1,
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
            }
        ],
        "environment_variables": [],
        "entry_point_candidates": ["src/app.py"],
        "unknowns": [],
        "notes": ["RepoRead AI never executes commands."],
        "sources": ["README.md", "requirements.txt"],
        "has_readme": True,
        "documented_command_count": 1,
    }
    return {
        "overview": overview,
        "tree": tree,
        "important_files": important_files,
        "execution_flow": execution_flow,
        "setup_guide": setup_guide,
        "setup_guide_text": "RUN THIS PROJECT LOCALLY\n1. pip install -r requirements.txt",
        "warnings": [],
        "file_summaries": [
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
        ],
        "analysis_mode": "heuristic",
        "ai_metadata": {
            "enabled": False,
            "provider": "none",
            "model": None,
            "attempted": False,
            "succeeded": False,
            "mode": "heuristic",
        },
    }


@pytest.fixture
def analysis_id(client, monkeypatch):
    def fake_analyze(repo_url):
        payload = _analysis_payload()
        # Keep the stored metadata in step with the URL that was submitted so
        # that history search has something meaningful to match against.
        owner, repo = repo_url.rstrip("/").split("/")[-2:]
        payload["overview"]["owner"] = owner
        payload["overview"]["repo_name"] = repo
        payload["overview"]["full_name"] = f"{owner}/{repo}"
        return payload

    monkeypatch.setattr(api_routes, "analyze_repository", fake_analyze)
    response = client.post("/api/analyze", json={"repo_url": "https://github.com/owner/demo"})
    assert response.status_code == 201
    return response.get_json()["analysis_id"]


# --------------------------------------------------------------------------
# Chatbot
# --------------------------------------------------------------------------


def test_chat_answers_from_repository_evidence_without_an_ai_key(client, analysis_id):
    response = client.post(
        f"/api/analysis/{analysis_id}/chat",
        json={"question": "How can I run this project?"},
    )
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["answer"]
    assert "pip install -r requirements.txt" in payload["answer"]
    assert "README.md" in payload["references"]
    assert payload["source"] == "evidence"
    assert payload["ai_enabled"] is False
    assert payload["suggested_questions"]


def test_chat_reports_missing_information_instead_of_guessing(client, analysis_id):
    response = client.post(
        f"/api/analysis/{analysis_id}/chat",
        json={"question": "Which cloud provider does this deploy to?"},
    )
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["answer"]
    # The answer must not claim a provider that the repository does not mention.
    assert "aws" not in payload["answer"].lower()
    assert "gcp" not in payload["answer"].lower()


def test_chat_rejects_an_empty_question(client, analysis_id):
    response = client.post(f"/api/analysis/{analysis_id}/chat", json={"question": "   "})
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "invalid_question"


def test_chat_requires_a_json_body(client, analysis_id):
    response = client.post(
        f"/api/analysis/{analysis_id}/chat",
        data="not json",
        content_type="text/plain",
    )
    assert response.status_code == 400


def test_chat_stores_the_conversation_for_the_session(client, analysis_id):
    client.post(
        f"/api/analysis/{analysis_id}/chat",
        json={"question": "What does this project do?"},
    )
    stored = client.get(f"/api/analysis/{analysis_id}/chat")
    assert stored.status_code == 200
    messages = stored.get_json()["messages"]
    assert len(messages) == 2
    assert messages[0]["role"] == "user"
    assert messages[1]["role"] == "assistant"
    assert messages[0]["message"] == "What does this project do?"


def test_chat_can_be_cleared(client, analysis_id):
    client.post(
        f"/api/analysis/{analysis_id}/chat",
        json={"question": "What does this project do?"},
    )
    cleared = client.delete(f"/api/analysis/{analysis_id}/chat")
    assert cleared.status_code == 200
    assert client.get(f"/api/analysis/{analysis_id}/chat").get_json()["messages"] == []


def test_chat_on_an_unknown_analysis_returns_404(client):
    response = client.post("/api/analysis/999999/chat", json={"question": "Hello?"})
    assert response.status_code == 404


def test_chat_reference_paths_must_exist_in_the_repository_tree():
    """A model that cites a file which is not in the tree must be filtered out."""
    from services.ai_service import _normalize_chat_payload

    payload = _normalize_chat_payload(
        {
            "answer": "The entry point is src/app.py.",
            "references": ["src/app.py", "does/not/exist.py"],
            "available": True,
            "confidence": "high",
        },
        {"src/app.py", "README.md"},
    )
    assert payload["references"] == ["src/app.py"]


# --------------------------------------------------------------------------
# History: search and delete
# --------------------------------------------------------------------------


def test_history_search_filters_by_repository_name(client, analysis_id):
    client.post("/api/analyze", json={"repo_url": "https://github.com/other/project"})
    found = client.get("/api/history?q=other/project").get_json()
    assert found["total"] == 1
    assert found["items"][0]["repo_name"] == "project"
    assert found["items"][0]["owner"] == "other"
    assert found["query"] == "other/project"


def test_history_search_with_no_match_returns_an_empty_list(client, analysis_id):
    found = client.get("/api/history?q=zzzznothing").get_json()
    assert found["total"] == 0
    assert found["items"] == []


def test_history_entry_can_be_deleted(client, app_context, analysis_id):
    response = client.delete(f"/api/history/{analysis_id}")
    assert response.status_code == 200
    assert response.get_json()["status"] == "deleted"

    assert client.get("/api/history").get_json()["total"] == 0
    assert client.get(f"/api/analysis/{analysis_id}").status_code == 404
    # Child rows must be removed as well.
    with database.get_db() as conn:
        summaries = conn.execute(
            "SELECT COUNT(*) AS n FROM file_summaries WHERE analysis_id = ?", (analysis_id,)
        ).fetchone()["n"]
        outputs = conn.execute(
            "SELECT COUNT(*) AS n FROM analysis_outputs WHERE analysis_id = ?", (analysis_id,)
        ).fetchone()["n"]
    assert summaries == 0
    assert outputs == 0


def test_deleting_an_unknown_history_entry_returns_404(client):
    assert client.delete("/api/history/999999").status_code == 404


# --------------------------------------------------------------------------
# Detailed explanations
# --------------------------------------------------------------------------


def test_explain_endpoint_accepts_a_detailed_level(client, analysis_id, monkeypatch):
    captured = {}

    def fake_explain(path, content, **kwargs):
        captured["detail"] = kwargs.get("detail")
        return {
            "path": path,
            "file_type": "Python",
            "purpose": "Application entry point.",
            "summary": "A longer walkthrough of the file.",
            "important_symbols": [],
            "imports": [],
            "related_files": [],
            "importance_reason": "Likely entry point.",
            "confidence": "medium",
            "is_ai": False,
            "detail_level": kwargs.get("detail"),
        }

    monkeypatch.setattr(api_routes, "analyse_single_file", fake_explain)
    monkeypatch.setattr(
        api_routes.GitHubClient,
        "get_file",
        lambda self, owner, repo, branch, path, limit: {"text": "print('hi')", "binary": False},
    )

    response = client.post(
        f"/api/analysis/{analysis_id}/explain",
        json={"path": "src/app.py", "detail": "detailed"},
    )
    assert response.status_code == 200
    assert captured["detail"] == "detailed"
    assert response.get_json()["file"]["detail_level"] == "detailed"


def test_explain_endpoint_defaults_to_the_brief_level(client, analysis_id, monkeypatch):
    captured = {}

    def fake_explain(path, content, **kwargs):
        captured["detail"] = kwargs.get("detail")
        return {
            "path": path,
            "file_type": "Python",
            "purpose": "Application entry point.",
            "summary": "Short summary.",
            "important_symbols": [],
            "imports": [],
            "related_files": [],
            "importance_reason": "Likely entry point.",
            "confidence": "medium",
            "is_ai": False,
        }

    monkeypatch.setattr(api_routes, "analyse_single_file", fake_explain)
    monkeypatch.setattr(
        api_routes.GitHubClient,
        "get_file",
        lambda self, owner, repo, branch, path, limit: {"text": "print('hi')", "binary": False},
    )

    response = client.post(f"/api/analysis/{analysis_id}/explain", json={"path": "src/app.py"})
    assert response.status_code == 200
    assert captured["detail"] == "brief"


def test_explain_rejects_an_unknown_detail_level(client, analysis_id, monkeypatch):
    captured = {}

    def fake_explain(path, content, **kwargs):
        captured["detail"] = kwargs.get("detail")
        return {
            "path": path,
            "file_type": "Python",
            "purpose": "Application entry point.",
            "summary": "Short summary.",
            "important_symbols": [],
            "imports": [],
            "related_files": [],
            "importance_reason": "Likely entry point.",
            "confidence": "medium",
            "is_ai": False,
        }

    monkeypatch.setattr(api_routes, "analyse_single_file", fake_explain)
    monkeypatch.setattr(
        api_routes.GitHubClient,
        "get_file",
        lambda self, owner, repo, branch, path, limit: {"text": "print('hi')", "binary": False},
    )

    response = client.post(
        f"/api/analysis/{analysis_id}/explain",
        json={"path": "src/app.py", "detail": "exhaustive"},
    )
    assert response.status_code == 200
    assert captured["detail"] == "brief"


# --------------------------------------------------------------------------
# Sample repository configuration
# --------------------------------------------------------------------------


def test_public_config_exposes_the_sample_repository(client):
    config = client.get("/api/config").get_json()
    assert config["sample_repository"]["url"].startswith("https://github.com/")
    assert config["sample_repository"]["label"]
