"""Manual end-to-end smoke test against a running RepoRead AI server.

Usage (server already running on http://127.0.0.1:5000):
    .venv\\Scripts\\python.exe scripts\\smoke_test.py https://github.com/pallets/flask

This performs real GitHub API requests. It is intentionally not part of the
pytest suite because it depends on network access and the GitHub rate limit.
"""

from __future__ import annotations

import json
import sys

import requests

BASE = "http://127.0.0.1:5000"
DEFAULT_REPO = "https://github.com/pallets/flask"


def check(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)
    print(f"OK  {message}")


def main() -> int:
    repo_url = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_REPO
    session = requests.Session()

    health = session.get(f"{BASE}/api/health", timeout=10)
    check(health.status_code == 200 and health.json()["status"] == "ok", "health endpoint")

    config = session.get(f"{BASE}/api/config", timeout=10).json()
    check("ai" in config and "github_token_configured" in config, "public config endpoint")
    print(f"    AI mode: {config['ai']['label']}")

    print(f"POST /api/analyze {repo_url} (real GitHub calls, please wait)")
    response = session.post(
        f"{BASE}/api/analyze", json={"repo_url": repo_url}, timeout=240
    )
    payload = response.json()
    check(response.status_code == 201, f"analysis created (HTTP {response.status_code})")
    check(payload["status"] == "completed", "analysis completed")
    analysis_id = payload["analysis_id"]
    check(bool(analysis_id), f"analysis_id = {analysis_id}")
    overview = payload["overview"]
    check(overview["file_count"] > 0, f"file count = {overview['file_count']}")
    check(overview["folder_count"] >= 0, f"folder count = {overview['folder_count']}")
    check(bool(payload["important_files"]), f"important files = {len(payload['important_files'])}")
    check(bool(payload["execution_flow"]["nodes"]), f"flow nodes = {len(payload['execution_flow']['nodes'])}")
    check(bool(payload["setup_guide"]["steps"]), "setup guide steps present")
    check(
        payload["ai"]["label"] == "Deterministic fallback",
        "deterministic fallback disclosed",
    )
    check(
        any(w["code"] == "fallback_mode" for w in payload["warnings"]),
        "fallback warning included",
    )

    tree = session.get(f"{BASE}/api/analysis/{analysis_id}/tree", timeout=20).json()
    check(tree["tree"]["path"] == "", "tree root returned")
    check(tree["file_count"] == overview["file_count"], "tree count matches overview")

    setup = session.get(f"{BASE}/api/analysis/{analysis_id}/setup", timeout=20).json()
    check("RUN THIS PROJECT LOCALLY" in setup["setup_guide_text"], "setup text rendered")

    history = session.get(f"{BASE}/api/history", timeout=20).json()
    check(any(item["id"] == analysis_id for item in history["items"]), "analysis appears in history")

    # Walk the tree for the first text file and load its explanation.
    first_file = None

    def walk(node):
        nonlocal first_file
        for child in node.get("children", []):
            if child["type"] == "file":
                if first_file is None and child["path"].lower().endswith((".py", ".md", ".toml")):
                    first_file = child["path"]
            else:
                walk(child)

    walk(tree["tree"])
    check(first_file is not None, f"found sample file: {first_file}")
    file_response = session.get(
        f"{BASE}/api/analysis/{analysis_id}/file",
        params={"path": first_file},
        timeout=60,
    )
    check(file_response.status_code == 200, f"file explanation HTTP {file_response.status_code}")
    file_payload = file_response.json()["file"]
    check(bool(file_payload["summary"]), "file explanation has a summary")
    check(file_payload["source_url"].startswith("https://github.com/"), "source URL provided")

    out = {
        "analysis_id": analysis_id,
        "repo_url": repo_url,
        "file_checked": first_file,
        "overview": {
            "full_name": overview["full_name"],
            "file_count": overview["file_count"],
            "folder_count": overview["folder_count"],
            "primary_language": overview["primary_language"],
            "analysis_mode": payload["analysis_mode"],
        },
        "counts": {
            "important_files": len(payload["important_files"]),
            "flow_nodes": len(payload["execution_flow"]["nodes"]),
            "flow_edges": len(payload["execution_flow"]["edges"]),
            "setup_steps": len(payload["setup_guide"]["steps"]),
            "warnings": len(payload["warnings"]),
        },
    }
    print("\nSMOKE_RESULT")
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
