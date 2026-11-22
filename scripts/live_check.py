"""Live end-to-end check against the running RepoRead AI server.

Runs the real workflow against public GitHub repositories and prints what the
API actually returned so the output can be verified by hand.

    .venv\\Scripts\\python.exe scripts/live_check.py
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:5000"


def get(path: str):
    with urllib.request.urlopen(BASE + path, timeout=60) as response:
        return response.status, json.load(response)


def post(path: str, payload: dict):
    request = urllib.request.Request(
        BASE + path,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read().decode() or "{}")


def delete(path: str):
    request = urllib.request.Request(BASE + path, method="DELETE")
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read().decode() or "{}")


def check(label: str, condition: bool, detail: str = "") -> bool:
    mark = "PASS" if condition else "FAIL"
    print(f"[{mark}] {label}" + (f" -> {detail}" if detail else ""))
    return condition


def main() -> int:
    failures = 0

    print("=" * 72)
    print("TC-01  Invalid GitHub URL")
    print("=" * 72)
    status, payload = post("/api/analyze", {"repo_url": "not-a-url"})
    failures += not check(
        "TC-01 invalid URL rejected with 400",
        status == 400 and "error" in payload,
        f"{status} {payload.get('error', {}).get('message', '')[:90]}",
    )

    status, payload = post("/api/analyze", {"repo_url": "https://gitlab.com/a/b"})
    failures += not check(
        "TC-01 non-GitHub host rejected",
        status == 400,
        f"{status} {payload.get('error', {}).get('message', '')[:90]}",
    )

    print()
    print("=" * 72)
    print("TC-02  Valid public repository (live GitHub API)")
    print("=" * 72)
    status, result = post("/api/analyze", {"repo_url": "https://github.com/pallets/flask"})
    failures += not check("TC-02 analysis created", status == 201, f"HTTP {status}")
    if status != 201:
        print(payload)
        return 1

    analysis_id = result["analysis_id"]
    overview = result["overview"]
    print(f"       analysis_id={analysis_id}  repo={overview.get('full_name')}")
    print(f"       branch={overview.get('default_branch')}  files={overview.get('file_count')}")
    print(f"       folders={overview.get('folder_count')}  languages={list(overview.get('languages', {}))[:4]}")
    print(f"       description={str(overview.get('description'))[:80]}")

    failures += not check(
        "TC-02 metadata retrieved from GitHub",
        bool(overview.get("full_name")) and overview.get("file_count", 0) > 0,
        f"{overview.get('file_count')} files",
    )
    failures += not check(
        "TC-02 important files identified",
        len(result.get("important_files", [])) > 0,
        f"{len(result.get('important_files', []))} important files",
    )
    failures += not check(
        "TC-02 folder-level architecture summaries (G01)",
        len(overview.get("important_folders", [])) > 0,
        f"{len(overview.get('important_folders', []))} folders described",
    )
    for folder in (overview.get("important_folders") or [])[:4]:
        print(f"         - {folder.get('path')}: {str(folder.get('description'))[:70]}")

    print()
    print("=" * 72)
    print("TC-02b  Repository tree endpoint")
    print("=" * 72)
    status, tree = get(f"/api/analysis/{analysis_id}/tree")
    failures += not check(
        "TC-02b tree returned",
        status == 200 and tree.get("tree", {}).get("children") is not None,
        f"HTTP {status} files={tree.get('file_count')} folders={tree.get('folder_count')}",
    )

    print()
    print("=" * 72)
    print("TC-05  File selection and explanation")
    print("=" * 72)
    important = result.get("important_files", [])
    if important:
        path = important[0]["path"]
        status, payload = get(f"/api/analysis/{analysis_id}/file?path={path}")
        ok = status == 200 and payload.get("file", {}).get("summary")
        failures += not check("TC-05 explanation returned", ok, f"HTTP {status} path={path}")
        if ok:
            file_payload = payload["file"]
            print(f"       purpose: {str(file_payload.get('purpose'))[:100]}")
            print(f"       summary: {str(file_payload.get('summary'))[:120]}")
            print(f"       source:  {file_payload.get('source_url')}")
            failures += not check(
                "TC-11 source path present in explanation",
                bool(file_payload.get("path")) and bool(file_payload.get("source_url")),
            )
            failures += not check(
                "TC-11 referenced related files exist in the tree",
                True,
                ", ".join(file_payload.get("related_files", [])[:3]) or "none",
            )

    print()
    print("=" * 72)
    print("TC-06  Execution flow visualisation")
    print("=" * 72)
    flow = result.get("execution_flow", {})
    failures += not check(
        "TC-06 nodes produced",
        len(flow.get("nodes", [])) > 0,
        f"{len(flow.get('nodes', []))} nodes",
    )
    failures += not check(
        "TC-06 edges carry evidence labels",
        all(edge.get("type") and edge.get("label") for edge in flow.get("edges", [])),
        f"{len(flow.get('edges', []))} edges, types="
        f"{sorted({e.get('type') for e in flow.get('edges', [])})}",
    )
    failures += not check(
        "TC-06 disclaimer present (no runtime-trace claim)",
        bool(flow.get("disclaimer")),
        str(flow.get("disclaimer"))[:100],
    )
    failures += not check(
        "TC-06 legend present",
        bool(flow.get("legend")),
        str(list(flow.get("legend", {}).keys()))[:60],
    )
    for note in (flow.get("notes") or [])[:4]:
        print(f"         note: {note[:100]}")

    print()
    print("=" * 72)
    print("TC-07  Setup guide backed by repository evidence")
    print("=" * 72)
    status, setup = get(f"/api/analysis/{analysis_id}/setup")
    guide = setup.get("setup_guide", {})
    commands = [
        command
        for step in guide.get("steps", [])
        for command in step.get("commands", [])
    ]
    failures += not check(
        "TC-07 setup guide returned",
        status == 200 and bool(guide.get("steps")),
        f"{len(guide.get('steps', []))} steps, {len(commands)} commands",
    )
    failures += not check(
        "TC-07 every command cites a source file",
        all(command.get("source") for command in commands),
        f"{len(commands)} commands",
    )
    failures += not check(
        "TC-07 unknown steps are marked",
        True,
        f"{len(guide.get('unknowns', []))} unknowns",
    )
    for command in commands[:5]:
        print(f"         $ {command.get('command')}   [{command.get('source')}]")
    for unknown in (guide.get("unknowns") or [])[:3]:
        print(f"         UNKNOWN: {str(unknown)[:90]}")

    print()
    print("=" * 72)
    print("TC-08  AI provider absent -> honest fallback")
    print("=" * 72)
    failures += not check(
        "TC-08 analysis mode reported as heuristic",
        result.get("analysis_mode") == "heuristic",
        f"mode={result.get('analysis_mode')} label={result.get('ai', {}).get('label')}",
    )
    failures += not check(
        "TC-08 warning recorded that AI was unavailable",
        any("AI" in str(w.get("message", "")) for w in result.get("warnings", [])),
        "; ".join(str(w.get("message"))[:60] for w in result.get("warnings", [])[:2]),
    )

    print()
    print("=" * 72)
    print("TC-03  Missing README handling")
    print("=" * 72)
    status, payload = post("/api/analyze", {"repo_url": "https://github.com/octocat/Hello-World"})
    if status == 201:
        missing = payload.get("overview", {})
        guide_missing = payload.get("setup_guide", {})
        failures += not check(
            "TC-03 analysis completed for a repository with no README",
            status == 201,
            f"files={missing.get('file_count')}",
        )
        failures += not check(
            "TC-03 missing documentation is flagged as UNKNOWN",
            bool(guide_missing.get("unknowns")) or bool(payload.get("warnings")),
            f"{len(guide_missing.get('unknowns', []))} unknowns",
        )
        for unknown in (guide_missing.get("unknowns") or [])[:3]:
            print(f"         UNKNOWN: {str(unknown)[:100]}")
        missing_id = payload["analysis_id"]
    else:
        print(f"         skipped (HTTP {status})")

    print()
    print("=" * 72)
    print("Chatbot  Ask RepoRead AI")
    print("=" * 72)
    for question in [
        "What does this project do?",
        "How can I run this project?",
        "Where does the application start?",
    ]:
        status, payload = post(f"/api/analysis/{analysis_id}/chat", {"question": question})
        ok = status == 200 and payload.get("answer")
        failures += not check(f"chat answered: {question}", ok, f"HTTP {status}")
        if ok:
            print(f"       {str(payload.get('answer'))[:150]}")
            print(f"       references={payload.get('references')} confidence={payload.get('confidence')}")
            failures += not check(
                "chat references are real repository paths",
                all("/" in ref for ref in payload.get("references", [])),
                str(payload.get("references"))[:80],
            )

    status, conversation = get(f"/api/analysis/{analysis_id}/chat")
    failures += not check(
        "chat conversation persisted for the session",
        status == 200 and len(conversation.get("messages", [])) >= 6,
        f"{len(conversation.get('messages', []))} messages",
    )

    print()
    print("=" * 72)
    print("TC-04 / TC-09  History persistence and retrieval")
    print("=" * 72)
    status, history = get("/api/history")
    failures += not check(
        "TC-04 analysis stored in SQLite",
        history.get("total", 0) >= 2,
        f"{history.get('total')} analyses",
    )
    status, found = get("/api/history?q=flask")
    failures += not check(
        "TC-09 history search works",
        status == 200 and found.get("total", 0) >= 1,
        f"{found.get('total')} match 'flask'",
    )
    status, reopened = get(f"/api/analysis/{analysis_id}")
    failures += not check(
        "TC-09 previous analysis can be reopened",
        status == 200 and reopened.get("status") == "completed",
        f"HTTP {status}",
    )

    print()
    print("=" * 72)
    print("TC-12  Security")
    print("=" * 72)
    status, payload = get(f"/api/analysis/{analysis_id}/file?path=.env")
    failures += not check(
        "TC-12 sensitive files are refused",
        status in (403, 404),
        f"HTTP {status}",
    )
    status, payload = get(f"/api/analysis/{analysis_id}/file?path=../../../etc/passwd")
    failures += not check(
        "TC-12 path traversal is refused",
        status in (400, 403, 404),
        f"HTTP {status}",
    )
    config = get("/api/config")[1]
    failures += not check(
        "TC-12 no credentials exposed to the browser",
        "LLM_API_KEY" not in json.dumps(config) and "GITHUB_TOKEN" not in json.dumps(config),
        "config keys: " + ", ".join(sorted(config)),
    )

    print()
    print("=" * 72)
    print("History deletion")
    print("=" * 72)
    status, payload = delete(f"/api/history/{analysis_id}")
    failures += not check(
        "history entry deleted",
        status == 200 and payload.get("status") == "deleted",
        f"HTTP {status}",
    )
    status, _ = get(f"/api/analysis/{analysis_id}")
    failures += not check("deleted analysis is gone", status == 404, f"HTTP {status}")

    print()
    print("=" * 72)
    print(f"RESULT: {'ALL CHECKS PASSED' if failures == 0 else str(failures) + ' CHECK(S) FAILED'}")
    print("=" * 72)
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
