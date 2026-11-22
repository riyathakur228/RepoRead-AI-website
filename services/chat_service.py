"""Repository question answering for the "Ask RepoRead AI" assistant.

The assistant only ever answers from evidence that was retrieved from the
repository during the analysis. Two paths exist:

  1. An LLM is configured -> the model answers using a repository context
     block, and every path it cites is verified against the stored tree.
  2. No LLM is configured -> a deterministic matcher answers from the same
     stored evidence (entry points, setup commands, key files, folders).

Both paths return the same payload shape so the UI never has to special-case
the provider, and both are honest about what is not in the repository.
"""

from __future__ import annotations

import json
import re
from typing import Any

from .ai_service import AIService, AIServiceError

MAX_QUESTION_LENGTH = 500
MAX_CONTEXT_CHARS = 24000

SUGGESTED_QUESTIONS = [
    "What does this project do?",
    "Where does the application start?",
    "Which file should I read first?",
    "How are the modules connected?",
    "How can I run this project?",
    "Where is the database configured?",
    "What is the purpose of the main folder?",
    "Explain the entry point file.",
]


class ChatError(Exception):
    """A question could not be answered because the analysis is unusable."""


def _load(value: Any, default: Any) -> Any:
    if not value:
        return default
    try:
        parsed = json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return default
    return parsed if parsed is not None else default


def _trim(text: str, limit: int) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rsplit(" ", 1)[0] + "…"


def collect_paths(tree: dict[str, Any]) -> tuple[set[str], set[str]]:
    """Collect every real path in the repository: files and folders."""
    files: set[str] = set()
    folders: set[str] = set()

    def walk(node: dict[str, Any]) -> None:
        for child in node.get("children", []):
            path = child.get("path") or ""
            if child.get("type") == "file":
                if path:
                    files.add(path)
            elif child.get("type") == "folder":
                if path:
                    folders.add(path)
                walk(child)

    walk(tree)
    return files, folders


def build_context(
    overview: dict[str, Any],
    tree: dict[str, Any],
    important_files: list[dict[str, Any]],
    execution_flow: dict[str, Any],
    setup_guide: dict[str, Any],
    setup_text: str,
) -> tuple[str, set[str]]:
    """Build the repository context block handed to the model.

    Returns the context string and the set of paths that are allowed to be
    cited, so a hallucinated path can never be presented to the user as
    evidence.
    """
    file_paths, folder_paths = collect_paths(tree)
    allowed: set[str] = set(file_paths) | set(folder_paths)
    paths = sorted(file_paths)

    header = [
        f"Repository: {overview.get('owner', 'unknown')}/{overview.get('repo_name', 'unknown')}",
        f"Description: {overview.get('description') or '(none provided)'}",
        f"Default branch: {overview.get('default_branch') or '(unknown)'}",
        f"Primary language: {overview.get('primary_language') or '(unknown)'}",
        f"Detected languages: {json.dumps(overview.get('languages') or {}, ensure_ascii=False)}",
        f"Files: {overview.get('file_count', 0)}, folders: {overview.get('folder_count', 0)}",
    ]
    summary = overview.get("architecture_summary")
    if summary:
        header.append(f"Architecture summary: {_trim(summary, 1200)}")

    parts: list[str] = ["\n".join(header)]

    folders = overview.get("important_folders") or []
    if folders:
        lines = []
        for folder in folders[:14]:
            lines.append(
                f"- {folder.get('path')}: {folder.get('description') or 'purpose not documented'}"
                f" ({folder.get('file_count', 0)} files)"
            )
        parts.append("Major folders:\n" + "\n".join(lines))

    if important_files:
        lines = []
        for item in important_files[:24]:
            lines.append(
                f"- {item.get('path')}: {item.get('purpose') or item.get('summary') or 'important file'}"
                + (f" | evidence: {item.get('importance_reason')}" if item.get("importance_reason") else "")
            )
        parts.append("Key files detected (with evidence):\n" + "\n".join(lines))

    flow = execution_flow or {}
    nodes = flow.get("nodes") or []
    if nodes:
        lines = [
            f"- {node.get('path') or node.get('label')} ({node.get('role') or node.get('kind')})"
            for node in nodes[:24]
        ]
        parts.append("Modules included in the execution-flow graph:\n" + "\n".join(lines))
    edges = flow.get("edges") or []
    if edges:
        lines = [
            f"- {edge.get('from')} -> {edge.get('to')} ({edge.get('type')}: {edge.get('evidence') or 'no source recorded'})"
            for edge in edges[:30]
        ]
        parts.append("Detected and inferred relationships:\n" + "\n".join(lines))
    startup = flow.get("startup")
    if startup:
        parts.append(
            "Documented startup command: "
            f"{startup.get('command')} (entry file {startup.get('entry_path')}, source {startup.get('source')})"
        )

    steps = (setup_guide or {}).get("steps") or []
    if steps:
        lines = []
        for step in steps[:24]:
            for command in step.get("commands") or []:
                if not command.get("command"):
                    continue
                lines.append(
                    f"- {step.get('title') or step.get('kind')}: {command.get('command')} "
                    f"(source: {command.get('source') or 'unknown'})"
                )
        parts.append("Setup steps found in the repository:\n" + "\n".join(lines))
    if setup_text:
        parts.append("Setup guide extract:\n" + _trim(setup_text, 4000))

    tree_list = sorted(paths)
    if len(tree_list) > 900:
        shown = tree_list[:900]
        parts.append(
            "Repository tree (paths only, truncated):\n"
            + "\n".join(shown)
            + f"\n... ({len(tree_list) - 900} more paths not shown)"
        )
    else:
        parts.append("Repository tree (paths only):\n" + "\n".join(tree_list))

    context = "\n\n".join(parts)
    if len(context) > MAX_CONTEXT_CHARS:
        context = context[:MAX_CONTEXT_CHARS] + "\n... (context truncated)"
    return context, allowed


def _fallback_answer(
    question: str,
    overview: dict[str, Any],
    important_files: list[dict[str, Any]],
    execution_flow: dict[str, Any],
    setup_guide: dict[str, Any],
    allowed: set[str],
) -> dict[str, Any]:
    """Answer from stored repository evidence without an LLM.

    This never invents an answer. When the question cannot be matched to
    repository evidence the response says so and points at what is available.
    """
    text = question.lower()
    references: list[str] = []
    parts: list[str] = []

    wants_run = any(word in text for word in ("run", "install", "setup", "execute", "build"))
    wants_entry = any(word in text for word in ("start", "entry", "begin", "first", "main", "launch"))
    wants_modules = any(word in text for word in ("connect", "module", "relationship", "flow", "depend", "import"))
    wants_folder = "folder" in text or "directory" in text
    wants_db = any(word in text for word in ("database", "db", "mongo", "sql", "postgres", "sqlite"))
    wants_overview = any(word in text for word in ("what does", "purpose", "about", "describe", "project do"))

    steps = (setup_guide or {}).get("steps") or []
    commands = []
    for step in steps:
        for command in step.get("commands") or []:
            if command.get("command"):
                commands.append((step, command))

    if wants_run and commands:
        parts.append("The repository documents these local commands:")
        for step, command in commands[:6]:
            source = command.get("source")
            parts.append(
                f"- {command.get('command')} ({source})" if source else f"- {command.get('command')}"
            )
            if source:
                references.append(source)
        parts.append("Each command was taken from the file shown next to it.")
    elif wants_run:
        parts.append(
            "No run or install command could be found in this repository's documentation or manifests. "
            "Check the setup guide panel for the exact files that were inspected."
        )

    entry_items = [
        item
        for item in important_files
        if str(item.get("importance_reason") or "").lower().find("entry") != -1
        or str(item.get("purpose") or "").lower().find("entry") != -1
    ]
    flow_nodes = [
        node for node in (execution_flow.get("nodes") or []) if node.get("kind") in {"entry", "startup"}
    ]
    if wants_entry:
        if flow_nodes:
            for node in flow_nodes[:4]:
                path = node.get("path")
                parts.append(f"- {path or node.get('label')}: {node.get('role') or 'likely entry point'}")
                if path:
                    references.append(path)
        elif entry_items:
            for item in entry_items[:4]:
                parts.append(f"- {item.get('path')}: {item.get('purpose') or 'likely entry point'}")
                references.append(item.get("path"))
        else:
            parts.append(
                "No entry point could be identified from the repository layout, so no startup file is claimed."
            )

    if wants_modules:
        edges = execution_flow.get("edges") or []
        if edges:
            parts.append("Relationships detected in the repository:")
            for edge in edges[:6]:
                parts.append(f"- {edge.get('from')} -> {edge.get('to')} ({edge.get('type')})")
                for key in ("from", "to"):
                    value = edge.get(key)
                    if isinstance(value, str) and "/" in value:
                        references.append(value)
        else:
            parts.append(
                "No local import relationships were detected among the parsed files, so no module graph is claimed."
            )

    if wants_folder:
        folders = overview.get("important_folders") or []
        if folders:
            for folder in folders[:5]:
                parts.append(f"- {folder.get('path')}: {folder.get('description') or 'purpose not documented'}")
                references.append(folder.get("path"))
        else:
            parts.append("No folder-level descriptions could be produced for this repository.")

    if wants_db:
        database_files = [
            item
            for item in important_files
            if re.search(r"(database|db|models?|schema|migration|sqlite|sql)", str(item.get("path") or ""), re.I)
        ]
        if database_files:
            for item in database_files[:4]:
                parts.append(f"- {item.get('path')}: {item.get('purpose') or 'database-related file'}")
                references.append(item.get("path"))
        else:
            parts.append(
                "No database configuration or model files were detected in this repository, so the data layer is unknown."
            )

    if wants_overview or not parts:
        summary = overview.get("architecture_summary")
        if summary:
            parts.append(summary)
            for folder in (overview.get("important_folders") or [])[:3]:
                references.append(folder.get("path"))
        else:
            parts.append(
                "The repository description on GitHub is empty, so a purpose could not be summarised from metadata."
            )

    references = [
        item
        for item in dict.fromkeys(references)
        if isinstance(item, str) and item and item in allowed
    ]
    answer = "\n\n".join(parts).strip()
    return {
        "answer": answer
        or "That question could not be answered from the repository evidence that was collected.",
        "references": references,
        "available": bool(parts),
        "confidence": "medium",
        "source": "evidence",
    }


def answer_question(
    *,
    analysis_id: int,
    question: str,
    history: list[dict[str, str]] | None,
    overview: dict[str, Any],
    tree: dict[str, Any],
    important_files: list[dict[str, Any]],
    execution_flow: dict[str, Any],
    setup_guide: dict[str, Any],
    setup_text: str,
    ai: AIService,
) -> dict[str, Any]:
    """Answer one question about an analysed repository."""
    question = str(question or "").strip()
    if not question:
        raise ChatError("Ask a question about this repository.")
    if len(question) > MAX_QUESTION_LENGTH:
        raise ChatError(f"Keep the question under {MAX_QUESTION_LENGTH} characters.")

    context, allowed = build_context(
        overview, tree, important_files, execution_flow, setup_guide, setup_text
    )
    file_paths, _folder_paths = collect_paths(tree)

    def with_details(result: dict[str, Any]) -> dict[str, Any]:
        result["reference_details"] = [
            {"path": item, "type": "file" if item in file_paths else "folder"}
            for item in result.get("references", [])
        ]
        return result

    if not ai.enabled:
        result = _fallback_answer(question, overview, important_files, execution_flow, setup_guide, allowed)
        result["mode"] = "evidence"
        result["ai_enabled"] = False
        return with_details(result)

    try:
        payload = ai.ask_question(
            question=question,
            context=context,
            history=history or [],
            allowed_paths=allowed,
        )
    except AIServiceError as exc:
        result = _fallback_answer(question, overview, important_files, execution_flow, setup_guide, allowed)
        result["mode"] = "evidence"
        result["ai_enabled"] = True
        result["ai_error"] = str(exc)
        return with_details(result)

    references = [item for item in payload.get("references", []) if item in allowed]
    answer = payload.get("answer") or ""
    available = bool(payload.get("available", True)) and bool(answer)

    if not available:
        answer = (
            answer
            or "That information is not present in the repository files that were retrieved, "
            "so RepoRead AI cannot answer it without guessing."
        )
    if not references and available:
        answer += (
            "\n\nNote: the model did not cite a specific file for this answer, so treat it as general guidance."
        )

    return {
        "answer": answer,
        "references": references,
        "reference_details": [
            {"path": item, "type": "file" if item in file_paths else "folder"}
            for item in references
        ],
        "available": available,
        "confidence": payload.get("confidence", "medium"),
        "source": "ai",
        "mode": "ai",
        "ai_enabled": True,
    }
