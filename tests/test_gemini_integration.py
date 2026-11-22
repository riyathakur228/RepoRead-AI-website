"""Tests for the Gemini-backed Q&A, PR Studio routes and persistence.

The real Gemini SDK is never called here: the Flask-to-sidecar client is
replaced with a recorder so routing, grounding filters and database writes can
be verified without credentials or network access.
"""

from __future__ import annotations

import pytest

import database
import routes.api_routes as api_routes
from app import create_app
from services import gemini_client as gemini_module
from services.context_builder import load_repo_context
from services.gemini_client import GeminiClient, GeminiServiceError
from services.github_service import GitHubServiceError


def _analysis_result() -> dict:
    tree = {
        "name": "demo",
        "path": "",
        "type": "folder",
        "owner": "owner",
        "children": [
            {"name": "README.md", "path": "README.md", "type": "file", "size": 40},
            {
                "name": "src",
                "path": "src",
                "type": "folder",
                "children": [
                    {"name": "app.py", "path": "src/app.py", "type": "file", "size": 60},
                ],
            },
        ],
    }
    context = {
        "capturedAt": "2026-01-01T00:00:00Z",
        "repository": {
            "owner": "owner",
            "repo_name": "demo",
            "full_name": "owner/demo",
            "description": "A tiny demo repository.",
            "branch": "main",
        },
        "tree": tree,
        "fileTree": ["README.md", "src/app.py"],
        "allowedPaths": ["README.md", "src/app.py"],
        "readme": {"path": "README.md", "content": "# Demo\nA tiny demo repository."},
        "configFiles": [],
        "selectedFiles": [
            {"path": "src/app.py", "content": "def main():\n    print('hello')\n"}
        ],
        "analysis": {
            "architecture_summary": "One small Python entry point.",
            "important_files": [{"path": "src/app.py"}],
            "setup_guide": {},
            "setup_guide_text": "Run python src/app.py",
            "warnings": [],
        },
        "limitations": ["Only listed file contents were loaded."],
    }
    return {
        "overview": {
            "owner": "owner",
            "repo_name": "demo",
            "full_name": "owner/demo",
            "repo_url": "https://github.com/owner/demo",
            "html_url": "https://github.com/owner/demo",
            "description": "A tiny demo repository.",
            "default_branch": "main",
            "analysis_mode": "heuristic",
            "architecture_summary": "One small Python entry point.",
            "architecture_summary_source": "heuristic",
            "primary_language": "Python",
            "languages": {"Python": 100},
            "file_count": 2,
            "folder_count": 1,
            "tree_truncated": False,
            "readme_path": "README.md",
            "stargazers_count": 1,
            "forks_count": 0,
            "open_issues_count": 0,
            "license": "MIT",
            "topics": [],
            "created_at": "2020-01-01T00:00:00Z",
            "updated_at": "2024-01-01T00:00:00Z",
            "pushed_at": "2024-01-01T00:00:00Z",
            "archived": False,
            "important_file_count": 1,
            "setup_unknown_count": 0,
            "flow_node_count": 1,
            "generated_at": "2026-01-01T00:00:00Z",
        },
        "tree": tree,
        "important_files": [{"path": "src/app.py", "reason": "Entry point", "score": 90}],
        "execution_flow": {"nodes": [], "edges": [], "startup": [], "notes": []},
        "setup_guide": {"steps": [], "unknowns": [], "sources": ["README.md"]},
        "setup_guide_text": "Run python src/app.py",
        "warnings": [],
        "file_summaries": [],
        "analysis_mode": "heuristic",
        "ai_metadata": {
            "enabled": False,
            "provider": "none",
            "model": None,
            "attempted": False,
            "succeeded": False,
            "mode": "heuristic",
        },
        "repo_context": context,
    }


@pytest.fixture
def analysis_id(client, monkeypatch):
    monkeypatch.setattr(api_routes, "analyze_repository", lambda repo_url: _analysis_result())
    response = client.post("/api/analyze", json={"repo_url": "https://github.com/owner/demo"})
    assert response.status_code == 201
    return response.get_json()["analysis_id"]


class RecordingGeminiClient:
    def __init__(self, config, *, ask_result=None, pr_result=None, error=None):
        self.config = config
        self.ask_result = ask_result or {}
        self.pr_result = pr_result or {}
        self.error = error
        self.ask_calls = []
        self.pr_calls = []

    def public_status(self):
        return {"configured": True, "model": "gemini-2.5-flash", "runtime": "available"}

    def ask(self, **kwargs):
        self.ask_calls.append(kwargs)
        if self.error:
            raise self.error
        return self.ask_result

    def generate_pr(self, **kwargs):
        self.pr_calls.append(kwargs)
        if self.error:
            raise self.error
        return self.pr_result


def _patch_gemini(monkeypatch, *, ask_result=None, pr_result=None, error=None):
    recorder = RecordingGeminiClient(
        {}, ask_result=ask_result, pr_result=pr_result, error=error
    )
    monkeypatch.setattr(api_routes, "GeminiClient", lambda config: recorder)
    return recorder


def test_ask_returns_real_gemini_result_and_persists_metadata(app, client, analysis_id, monkeypatch):
    recorder = _patch_gemini(
        monkeypatch,
        ask_result={
            "answer": "The entry point is `src/app.py` but `src/ghost.py` is unknown.",
            "references": ["src/app.py", "src/ghost.py"],
            "assumptions": ["Entry-point status is inferred from static analysis."],
            "unknown": ["Runtime behaviour"],
            "warnings": ["Removed an ungrounded path citation: src/ghost.py"],
            "model": "gemini-2.5-flash",
        },
    )

    response = client.post(
        "/api/ask",
        json={
            "analysis_id": analysis_id,
            "question": "Where does the application start?",
            "role": "mentor",
            "chatHistory": [
                {"role": "user", "message": "Hello"},
                {"role": "assistant", "message": "Ask me about the repository."},
            ],
        },
    )
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["source"] == "gemini"
    assert payload["mode"] == "ai"
    assert payload["role"] == "mentor"
    assert payload["references"] == ["src/app.py"]
    assert payload["unknown"] == ["Runtime behaviour"]
    assert payload["reference_details"] == [{"path": "src/app.py", "type": "file"}]

    assert len(recorder.ask_calls) == 1
    call = recorder.ask_calls[0]
    assert call["role"] == "mentor"
    assert call["chat_history"][0]["message"] == "Hello"
    selected = {item["path"]: item["content"] for item in call["repo_context"]["selectedFiles"]}
    assert "def main():" in selected["src/app.py"]

    with app.app_context():
        messages = database.get_chat_messages(analysis_id)
    assert [item["role"] for item in messages] == ["user", "assistant"]
    assert messages[-1]["role_mode"] == "mentor"
    assert messages[-1]["unknown"] == ["Runtime behaviour"]
    assert messages[-1]["references"] == ["src/app.py"]


def test_ask_accepts_explicit_repo_context_without_analysis(client, monkeypatch):
    recorder = _patch_gemini(
        monkeypatch,
        ask_result={"answer": "Grounded answer.", "references": ["src/app.py"]},
    )
    context = _analysis_result()["repo_context"]
    response = client.post(
        "/api/ask",
        json={"question": "What does this do?", "role": "student", "repoContext": context},
    )
    assert response.status_code == 200
    assert response.get_json()["analysis_id"] is None
    assert recorder.ask_calls[0]["repo_context"] == context


@pytest.mark.parametrize(
    "body,code",
    [
        ({"analysis_id": 1}, "invalid_question"),
        ({"analysis_id": 1, "question": "   "}, "invalid_question"),
        ({"analysis_id": 1, "question": "Why?", "role": "admin"}, "invalid_role"),
        ({"question": "Why?", "repoContext": {}}, "missing_context"),
    ],
)
def test_ask_rejects_invalid_requests(client, body, code):
    response = client.post("/api/ask", json=body)
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == code


def test_ask_surfaces_gemini_errors_without_saving_fake_answers(app, client, analysis_id, monkeypatch):
    _patch_gemini(
        monkeypatch,
        error=GeminiServiceError(503, "gemini_key_missing", "Add your Gemini key."),
    )
    response = client.post(
        "/api/ask",
        json={"analysis_id": analysis_id, "question": "Why?"},
    )
    assert response.status_code == 503
    assert response.get_json()["error"]["code"] == "gemini_key_missing"
    with app.app_context():
        assert database.get_chat_messages(analysis_id) == []


def test_pr_generation_and_crud_round_trip(client, analysis_id, monkeypatch):
    recorder = _patch_gemini(
        monkeypatch,
        pr_result={
            "content": "# Demo\nA tiny demo repository.",
            "verifiedFacts": ["`src/app.py` defines main()."],
            "unknowns": ["No screenshots were supplied."],
            "userClaimsUsed": ["Created for a class project."],
        },
    )
    response = client.post(
        "/api/pr/generate",
        json={
            "analysis_id": analysis_id,
            "module": "press_release",
            "tone": "professional",
            "length": "standard",
            "userDetails": "Created for a class project.",
        },
    )
    assert response.status_code == 201
    payload = response.get_json()
    assert payload["source"] == "gemini"
    assert payload["user_claims_used"] == ["Created for a class project."]
    content_id = payload["id"]
    assert content_id

    assert recorder.pr_calls[0]["module"] == "press_release"
    assert recorder.pr_calls[0]["user_details"] == "Created for a class project."

    listing = client.get(f"/api/pr/content?analysis_id={analysis_id}").get_json()
    assert len(listing["items"]) == 1
    assert listing["items"][0]["verified_facts"] == ["`src/app.py` defines main()."]

    updated = client.put(
        f"/api/pr/content/{content_id}",
        json={"content": "Edited copy", "tone": "technical"},
    )
    assert updated.status_code == 200
    item = updated.get_json()["item"]
    assert item["content"] == "Edited copy"
    assert item["tone"] == "technical"

    deleted = client.delete(f"/api/pr/content/{content_id}")
    assert deleted.status_code == 200
    assert client.get(f"/api/pr/content?analysis_id={analysis_id}").get_json()["items"] == []


@pytest.mark.parametrize(
    "body,code",
    [
        ({"module": "pull_request"}, "invalid_module"),
        ({"module": "pitch", "tone": "silly"}, "invalid_tone"),
        ({"module": "pitch", "length": "huge"}, "invalid_length"),
        ({"module": "pitch", "userDetails": "x" * 4001}, "invalid_request"),
    ],
)
def test_pr_rejects_invalid_requests(client, body, code):
    payload = dict(body)
    payload["repoContext"] = _analysis_result()["repo_context"]
    response = client.post("/api/pr/generate", json=payload)
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == code


def test_repo_context_and_records_survive_a_new_app_instance(tmp_path):
    config = {
        "TESTING": True,
        "SECRET_KEY": "test-secret",
        "DATABASE_PATH": str(tmp_path / "persistent.db"),
        "LLM_PROVIDER": "none",
    }
    first = create_app(config)
    result = _analysis_result()
    with first.app_context():
        analysis_id = database.create_analysis("owner", "demo", "https://github.com/owner/demo", "main")
        database.save_analysis(
            analysis_id,
            overview=result["overview"],
            tree=result["tree"],
            important_files=result["important_files"],
            execution_flow=result["execution_flow"],
            setup_guide=result["setup_guide"],
            setup_guide_text=result["setup_guide_text"],
            warnings=result["warnings"],
            file_summaries=result["file_summaries"],
            ai_metadata=result["ai_metadata"],
            repo_context=result["repo_context"],
        )
        database.save_chat_message(
            analysis_id, "assistant", "Grounded answer", ["src/app.py"], "high",
            role_mode="student", unknowns=["Runtime behaviour"],
        )
        database.create_pr_content(
            analysis_id,
            module="introduction",
            tone="professional",
            length="short",
            content="A tiny demo repository.",
            verified_facts=["`src/app.py` defines main()."],
        )

    second = create_app(config)
    with second.app_context():
        assert database.get_analysis(analysis_id)["status"] == "completed"
        outputs = database.get_outputs(analysis_id)
        context = load_repo_context(analysis_id, outputs)
        assert context["repository"]["full_name"] == "owner/demo"
        assert "def main():" in context["selectedFiles"][0]["content"]
        messages = database.get_chat_messages(analysis_id)
        assert messages[0]["role_mode"] == "student"
        assert messages[0]["unknown"] == ["Runtime behaviour"]
        assert len(database.list_pr_content(analysis_id)) == 1


def test_gemini_client_detects_portable_node_runtimes(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setattr(gemini_module, "BASE_DIR", project)
    monkeypatch.setattr(gemini_module.shutil, "which", lambda name: None)
    client = GeminiClient({"GEMINI_API_KEY": "test-key"})

    assert client._find_node() is None

    # A runtime shipped as a Python wheel may live one directory above the app.
    wheel_node = tmp_path / ".tools" / "pynode" / "nodejs_wheel" / "node.exe"
    wheel_node.parent.mkdir(parents=True)
    wheel_node.write_bytes(b"placeholder")
    assert client._find_node() == str(wheel_node)

    # A runtime beside the app takes precedence over the workspace copy.
    portable_node = project / ".tools" / "node-v22.20.0-win-x64" / "node.exe"
    portable_node.parent.mkdir(parents=True)
    portable_node.write_bytes(b"placeholder")
    assert client._find_node() == str(portable_node)
    assert client.public_status()["runtime"] == "available"


def test_availability_endpoint_reports_repository_state(client, analysis_id, monkeypatch):
    class AvailableGitHub:
        def __init__(self, config, branch=None):
            pass

        def get_repository(self, owner, repo):
            return {
                "full_name": f"{owner}/{repo}",
                "description": "Still here",
                "default_branch": "main",
                "pushed_at": "2026-01-01T00:00:00Z",
            }

    monkeypatch.setattr(api_routes, "GitHubClient", AvailableGitHub)
    response = client.get(f"/api/analysis/{analysis_id}/availability")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["available"] is True
    assert payload["full_name"] == "owner/demo"
    assert payload["saved_branch"] == "main"


def test_availability_endpoint_reports_github_errors(client, analysis_id, monkeypatch):
    class UnavailableGitHub:
        def __init__(self, config, branch=None):
            pass

        def get_repository(self, owner, repo):
            raise GitHubServiceError(404, "repo_not_found", "That repository was not found.")

    monkeypatch.setattr(api_routes, "GitHubClient", UnavailableGitHub)
    response = client.get(f"/api/analysis/{analysis_id}/availability")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["available"] is False
    assert payload["code"] == "repo_not_found"


def test_settings_endpoint_reports_status_without_secrets(client):
    response = client.get("/api/settings")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["storage"]["engine"] == "SQLite"
    assert payload["storage"]["analyses"] == 0
    assert payload["integrations"]["github_token_configured"] is False
    assert "GEMINI_API_KEY" not in str(payload)
    assert "GITHUB_TOKEN" not in str(payload)
