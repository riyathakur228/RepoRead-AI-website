"""REST API routes for RepoRead AI."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

from flask import Blueprint, current_app, jsonify, request, url_for

import database
from services.ai_service import AIService
from services.chat_service import ChatError, answer_question, collect_paths, SUGGESTED_QUESTIONS
from services.context_builder import load_repo_context
from services.flow_generator import build_execution_flow
from services.gemini_client import GeminiClient, GeminiServiceError
from services.github_service import GitHubClient, GitHubServiceError, parse_github_url
from services.repository_analyzer import analyse_single_file, analyze_repository
from services.tree_utils import flatten_tree_paths

api_bp = Blueprint("api", __name__, url_prefix="/api")

ROLE_MODES = {"student", "mentor"}
PR_MODULES = {"press_release", "linkedin", "pitch", "media_kit", "introduction"}
PR_TONES = {"professional", "conversational", "technical"}
PR_LENGTHS = {"short", "standard", "detailed"}
MAX_QUESTION_LENGTH = 500
MAX_USER_DETAILS = 4000


class RequestProblem(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message

SENSITIVE_NAMES = {
    ".env", ".env.local", ".env.production", ".env.development", ".env.test",
    "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "credentials.json",
    "secrets.json", "secrets.yml", "secrets.yaml", "service-account.json",
}
SENSITIVE_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".keystore", ".jks")


def error_response(code: str, message: str, status: int):
    return jsonify({"error": {"code": code, "message": message}}), status


def _json_load(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        value = json.loads(raw)
        return value if value is not None else default
    except (json.JSONDecodeError, TypeError):
        return default


def _log_payload(log: dict[str, Any]) -> dict[str, Any]:
    return {
        "analysis_id": log["id"],
        "status": log["status"],
        "repo_url": log["repo_url"],
        "owner": log["owner"],
        "repo_name": log["repo_name"],
        "branch": log["branch"],
        "created_at": log["created_at"],
        "error": (
            {"code": log.get("error_code"), "message": log.get("error_message")}
            if log.get("error_code")
            else None
        ),
    }


def _load_completed_analysis(analysis_id: int) -> tuple[dict[str, Any] | None, dict[str, Any] | None, Any]:
    log = database.get_analysis(analysis_id)
    if not log:
        return None, None, None
    outputs = database.get_outputs(analysis_id)
    return log, outputs, None


def _serialize_saved(log: dict[str, Any], outputs: dict[str, Any]) -> dict[str, Any]:
    overview = _json_load(outputs.get("overview_json"), {})
    ai_metadata = _json_load(outputs.get("ai_metadata_json"), {})
    ai_status = {
        "enabled": bool(ai_metadata.get("enabled")),
        "provider": ai_metadata.get("provider") or "none",
        "model": ai_metadata.get("model"),
        "mode": ai_metadata.get("mode") or overview.get("analysis_mode", "heuristic"),
        "attempted": bool(ai_metadata.get("attempted")),
        "succeeded": bool(ai_metadata.get("succeeded")),
        "label": (
            f"{ai_metadata.get('provider')} / {ai_metadata.get('model')}"
            if ai_metadata.get("enabled") and ai_metadata.get("model")
            else "Deterministic fallback"
        ),
    }
    return {
        **_log_payload(log),
        "overview": overview,
        "important_files": _json_load(outputs.get("important_files_json"), []),
        "execution_flow": _json_load(outputs.get("execution_flow_json"), {}),
        "setup_guide": _json_load(outputs.get("setup_json"), {}),
        "setup_guide_text": outputs.get("setup_guide_text") or "",
        "warnings": _json_load(outputs.get("warnings_json"), []),
        "analysis_mode": overview.get("analysis_mode", log.get("analysis_mode") or "heuristic"),
        "ai": ai_status,
    }


def _serialize_new(result: dict[str, Any], analysis_id: int) -> dict[str, Any]:
    log = database.get_analysis(analysis_id) or {}
    ai_metadata = result.get("ai_metadata", {})
    return {
        **_log_payload(log),
        "overview": result["overview"],
        "important_files": result["important_files"],
        "execution_flow": result["execution_flow"],
        "setup_guide": result["setup_guide"],
        "setup_guide_text": result["setup_guide_text"],
        "warnings": result["warnings"],
        "analysis_mode": result["analysis_mode"],
        "ai": {
            "enabled": bool(ai_metadata.get("enabled")),
            "provider": ai_metadata.get("provider") or "none",
            "model": ai_metadata.get("model"),
            "mode": ai_metadata.get("mode", result["analysis_mode"]),
            "attempted": bool(ai_metadata.get("attempted")),
            "succeeded": bool(ai_metadata.get("succeeded")),
            "label": (
                f"{ai_metadata.get('provider')} / {ai_metadata.get('model')}"
                if ai_metadata.get("enabled") and ai_metadata.get("model")
                else "Deterministic fallback"
            ),
        },
    }


def _source_url(log: dict[str, Any], path: str) -> str:
    return (
        f"https://github.com/{quote(log['owner'])}/{quote(log['repo_name'])}/blob/"
        f"{quote(log.get('branch') or 'main', safe='/')}/{quote(path, safe='/')}"
    )


def _file_payload(log: dict[str, Any], item: dict[str, Any], *, cached: bool) -> dict[str, Any]:
    return {
        "path": item.get("path") or item.get("file_path"),
        "file_type": item.get("file_type") or "Text",
        "purpose": item.get("purpose") or "",
        "summary": item.get("summary") or item.get("summary_text") or "",
        "important_symbols": item.get("important_symbols") or item.get("symbols") or [],
        "imports": item.get("imports") or [],
        "related_files": item.get("related_files") or [],
        "importance_reason": item.get("importance_reason") or "",
        "confidence": item.get("confidence") or "medium",
        "detail_level": item.get("detail_level") or "brief",
        "is_ai": bool(item.get("is_ai")),
        "ai_note": item.get("ai_note"),
        "source_url": _source_url(log, item.get("path") or item.get("file_path") or ""),
        "cached": cached,
    }


def _normalise_detail(value: str | None) -> str:
    """Only "detailed" unlocks the longer explanation; anything else is brief."""
    return "detailed" if str(value or "").strip().lower() == "detailed" else "brief"


def _is_sensitive(path: str) -> bool:
    name = path.rsplit("/", 1)[-1].lower()
    return name in SENSITIVE_NAMES or name.endswith(SENSITIVE_SUFFIXES)


def _validate_file_in_analysis(outputs: dict[str, Any], path: str) -> bool:
    tree = _json_load(outputs.get("tree_json"), {})
    return path in flatten_tree_paths(tree)


def _allowed_paths(context: dict[str, Any]) -> set[str]:
    paths = set()
    for key in ("allowedPaths", "fileTree"):
        value = context.get(key)
        if isinstance(value, list):
            paths.update(str(item) for item in value if isinstance(item, str))
    return paths


def _conversation(payload: dict[str, Any], analysis_id: int | None) -> list[dict[str, str]]:
    raw = payload.get("chatHistory")
    if raw is None:
        raw = payload.get("history")
    if not isinstance(raw, list):
        raw = [
            {"role": item["role"], "message": item["message"]}
            for item in database.get_chat_messages(analysis_id or 0, limit=8)
        ] if analysis_id else []
    result = []
    for item in raw[-8:]:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        message = str(item.get("message") or item.get("text") or "").strip()
        if role in {"user", "assistant"} and message:
            result.append({"role": role, "message": message[:900]})
    return result


def _resolve_context(payload: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Resolve a repoContext for a request, preferring authoritative DB data."""
    analysis_id = payload.get("analysis_id")
    if analysis_id is not None:
        try:
            analysis_id = int(analysis_id)
        except (TypeError, ValueError):
            raise RequestProblem(400, "invalid_analysis", "analysis_id must be an integer.") from None
        log, outputs, _ = _load_completed_analysis(analysis_id)
        if not log:
            raise RequestProblem(404, "analysis_not_found", "That analysis does not exist.")
        if log["status"] != "completed" or not outputs:
            raise RequestProblem(409, "analysis_not_ready", "This analysis is not ready for questions yet.")
        context = load_repo_context(
            analysis_id,
            outputs,
            overview=_json_load(outputs.get("overview_json"), {}),
            tree=_json_load(outputs.get("tree_json"), {}),
            important_files=_json_load(outputs.get("important_files_json"), []),
        )
        # A caller may request an additional file that exists in the stored
        # tree. Fetch it from GitHub on demand so the answer stays grounded.
        requested = payload.get("repoContext")
        extra_paths = []
        if isinstance(requested, dict):
            for item in requested.get("selectedFiles") or []:
                if isinstance(item, dict) and isinstance(item.get("path"), str):
                    extra_paths.append(item["path"].strip().replace("\\", "/"))
            for path in requested.get("selectedPaths") or []:
                if isinstance(path, str):
                    extra_paths.append(path.strip().replace("\\", "/"))
        known = {item["path"] for item in context.get("selectedFiles", [])}
        known.update(item["path"] for item in context.get("configFiles", []))
        known.add((context.get("readme") or {}).get("path"))
        client = GitHubClient(current_app.config, log.get("branch"))
        for path in dict.fromkeys(extra_paths):
            if path in known or _is_sensitive(path) or path not in _allowed_paths(context):
                continue
            try:
                fetched = client.get_file(
                    log["owner"], log["repo_name"], log.get("branch") or "main", path,
                    int(current_app.config.get("MAX_CONTENT_FILE_BYTES") or 90000),
                )
            except GitHubServiceError as exc:
                context.setdefault("warnings", []).append(f"Could not load {path}: {exc.message}")
                continue
            if not fetched.get("binary") and fetched.get("text"):
                context.setdefault("selectedFiles", []).append(
                    {"path": path, "content": fetched["text"][:9000]}
                )
                context.setdefault("allowedPaths", []).append(path)
        return context, log

    context = payload.get("repoContext")
    if not isinstance(context, dict) or not _allowed_paths(context):
        raise RequestProblem(
            400,
            "missing_context",
            "Load a repository first, or supply a repoContext containing real file paths.",
        )
    return context, None


@api_bp.get("/config")
def public_config():
    ai = AIService(current_app.config)
    return jsonify(
        {
            "ai": ai.public_status(),
            "gemini": GeminiClient(current_app.config).public_status(),
            "github_token_configured": bool(current_app.config.get("GITHUB_TOKEN")),
            "private_repos_allowed": bool(
                current_app.config.get("GITHUB_TOKEN")
                and current_app.config.get("ALLOW_PRIVATE_REPOS")
            ),
            "max_tree_entries": current_app.config.get("MAX_TREE_ENTRIES", 8000),
            "max_file_bytes": current_app.config.get("MAX_FILE_BYTES", 220000),
            "sample_repository": {
                "url": current_app.config.get("SAMPLE_REPO_URL"),
                "label": current_app.config.get("SAMPLE_REPO_LABEL"),
            },
        }
    )


@api_bp.post("/analyze")
def analyze():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get("repo_url"), str):
        return error_response("invalid_request", "Send a JSON body containing a repo_url field.", 400)

    try:
        parsed = parse_github_url(payload["repo_url"])
    except GitHubServiceError as exc:
        return error_response(exc.code, exc.message, exc.status)

    analysis_id = database.create_analysis(
        parsed.owner,
        parsed.repo,
        parsed.canonical_url,
        parsed.branch,
    )

    try:
        result = analyze_repository(payload["repo_url"])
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
            repo_context=result.get("repo_context"),
        )
        return jsonify(_serialize_new(result, analysis_id)), 201
    except GitHubServiceError as exc:
        database.mark_analysis_failed(analysis_id, exc.code, exc.message)
        return error_response(exc.code, exc.message, exc.status)
    except Exception:
        current_app.logger.exception("Unexpected analysis failure for analysis %s", analysis_id)
        message = "The repository could not be analysed because of an unexpected server error. Please try again."
        database.mark_analysis_failed(analysis_id, "analysis_failed", message)
        return error_response("analysis_failed", message, 500)


@api_bp.get("/analysis/<int:analysis_id>")
def get_analysis(analysis_id: int):
    log, outputs, _ = _load_completed_analysis(analysis_id)
    if not log:
        return error_response("analysis_not_found", "That analysis does not exist.", 404)
    if log["status"] == "failed":
        return jsonify(_log_payload(log)), 200
    if log["status"] != "completed" or not outputs:
        return jsonify({**_log_payload(log), "message": "This analysis is still processing."}), 200
    return jsonify(_serialize_saved(log, outputs))


@api_bp.get("/analysis/<int:analysis_id>/tree")
def get_tree(analysis_id: int):
    log, outputs, _ = _load_completed_analysis(analysis_id)
    if not log:
        return error_response("analysis_not_found", "That analysis does not exist.", 404)
    if log["status"] != "completed" or not outputs:
        return error_response("analysis_not_ready", "This analysis does not have a completed tree.", 409)
    tree = _json_load(outputs.get("tree_json"), {})
    overview = _json_load(outputs.get("overview_json"), {})
    return jsonify(
        {
            "tree": tree,
            "file_count": overview.get("file_count", 0),
            "folder_count": overview.get("folder_count", 0),
            "truncated": overview.get("tree_truncated", False),
        }
    )


def _fetch_or_explain(analysis_id: int, path: str, force: bool = False, detail: str = "brief"):
    log, outputs, _ = _load_completed_analysis(analysis_id)
    if not log:
        return error_response("analysis_not_found", "That analysis does not exist.", 404)
    if log["status"] != "completed" or not outputs:
        return error_response("analysis_not_ready", "This analysis is not ready for file explanations.", 409)

    path = path.strip().replace("\\", "/")
    if not path:
        return error_response("invalid_path", "A file path is required.", 400)
    if _is_sensitive(path):
        return error_response(
            "sensitive_file",
            "For safety, RepoRead AI does not display environment or secret-key files.",
            403,
        )
    if not _validate_file_in_analysis(outputs, path):
        return error_response(
            "file_not_found",
            "That file is not in the stored repository tree. It may be excluded by a tree limit.",
            404,
        )

    if not force:
        cached = database.get_file_summary(analysis_id, path)
        if cached:
            if detail != "brief" and cached.get("detail_level") != "detailed":
                cached = None
            else:
                return jsonify({"file": _file_payload(log, cached, cached=True), "source": "cache"})

    overview = _json_load(outputs.get("overview_json"), {})
    important_files = _json_load(outputs.get("important_files_json"), [])
    tree = _json_load(outputs.get("tree_json"), {})
    all_paths = flatten_tree_paths(tree)
    client = GitHubClient(current_app.config, log.get("branch"))
    try:
        result = client.get_file(
            log["owner"],
            log["repo_name"],
            log.get("branch") or overview.get("default_branch") or "main",
            path,
            int(current_app.config.get("MAX_FILE_BYTES") or 220000),
        )
        if result.get("binary"):
            return error_response(
                "unsupported_file_type",
                "This file contains binary data and cannot be explained as text.",
                415,
            )
        metadata = {
            "full_name": f"{log['owner']}/{log['repo_name']}",
            "default_branch": log.get("branch"),
            "description": overview.get("description"),
        }
        summary = analyse_single_file(
            path,
            result.get("text") or "",
            all_paths=all_paths,
            important_files=important_files,
            metadata=metadata,
            context_contents={},
            detail=detail,
        )
        summary["path"] = path
        database.upsert_file_summary(analysis_id, summary)
        return jsonify(
            {
                "file": _file_payload(log, summary, cached=False),
                "source": "ai" if summary.get("is_ai") else "heuristic",
            }
        )
    except GitHubServiceError as exc:
        return error_response(exc.code, exc.message, exc.status)


@api_bp.get("/analysis/<int:analysis_id>/file")
def get_file(analysis_id: int):
    path = request.args.get("path", "")
    detail = request.args.get("detail", "brief")
    return _fetch_or_explain(analysis_id, path, force=False, detail=_normalise_detail(detail))


@api_bp.post("/analysis/<int:analysis_id>/explain")
def explain_file(analysis_id: int):
    payload = request.get_json(silent=True)
    detail = "brief"
    if isinstance(payload, dict):
        if isinstance(payload.get("path"), str):
            path = payload["path"]
        if isinstance(payload.get("detail"), str):
            detail = payload["detail"]
    else:
        path = request.args.get("path", "")
    if request.args.get("detail"):
        detail = request.args.get("detail", "brief")
    return _fetch_or_explain(analysis_id, path, force=True, detail=_normalise_detail(detail))


@api_bp.post("/analysis/<int:analysis_id>/chat")
def chat(analysis_id: int):
    """Answer a question about the repository that is being analysed."""
    log, outputs, _ = _load_completed_analysis(analysis_id)
    if not log:
        return error_response("analysis_not_found", "That analysis does not exist.", 404)
    if log["status"] != "completed" or not outputs:
        return error_response("analysis_not_ready", "This analysis is not ready for questions yet.", 409)

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return error_response("invalid_request", "Send a JSON body containing a question field.", 400)
    question = payload.get("question")
    if not isinstance(question, str):
        return error_response("invalid_request", "The question must be a string.", 400)

    history = payload.get("history")
    history = history if isinstance(history, list) else []

    overview = _json_load(outputs.get("overview_json"), {})
    tree = _json_load(outputs.get("tree_json"), {})
    important_files = _json_load(outputs.get("important_files_json"), [])
    execution_flow = _json_load(outputs.get("execution_flow_json"), {})
    setup_guide = _json_load(outputs.get("setup_json"), {})

    try:
        result = answer_question(
            analysis_id=analysis_id,
            question=question,
            history=history,
            overview=overview,
            tree=tree,
            important_files=important_files,
            execution_flow=execution_flow,
            setup_guide=setup_guide,
            setup_text=outputs.get("setup_guide_text") or "",
            ai=AIService(current_app.config),
        )
    except ChatError as exc:
        return error_response("invalid_question", str(exc), 400)

    database.save_chat_message(
        analysis_id,
        "user",
        question.strip(),
        [],
        None,
    )
    database.save_chat_message(
        analysis_id,
        "assistant",
        result["answer"],
        result.get("reference_details") or [],
        result.get("confidence"),
    )

    return jsonify(
        {
            "analysis_id": analysis_id,
            "answer": result["answer"],
            "references": result.get("references") or [],
            "reference_details": result.get("reference_details") or [],
            "available": result.get("available", True),
            "confidence": result.get("confidence", "medium"),
            "source": result.get("source", "evidence"),
            "mode": result.get("mode", "evidence"),
            "ai_enabled": result.get("ai_enabled", False),
            "ai_error": result.get("ai_error"),
            "suggested_questions": SUGGESTED_QUESTIONS,
        }
    )


@api_bp.get("/analysis/<int:analysis_id>/chat")
def chat_history(analysis_id: int):
    """Return the stored conversation for an analysis."""
    log = database.get_analysis(analysis_id)
    if not log:
        return error_response("analysis_not_found", "That analysis does not exist.", 404)
    messages = database.get_chat_messages(analysis_id)
    return jsonify(
        {
            "analysis_id": analysis_id,
            "messages": [
                {
                    "role": item["role"],
                    "message": item["message"],
                    "references": item.get("references") or [],
                    "reference_kinds": item.get("reference_kinds") or {},
                    "confidence": item.get("confidence"),
                    "created_at": item.get("created_at"),
                }
                for item in messages
            ],
            "suggested_questions": SUGGESTED_QUESTIONS,
        }
    )


@api_bp.delete("/analysis/<int:analysis_id>/chat")
def clear_chat(analysis_id: int):
    """Clear the conversation for an analysis."""
    log = database.get_analysis(analysis_id)
    if not log:
        return error_response("analysis_not_found", "That analysis does not exist.", 404)
    database.clear_chat_messages(analysis_id)
    return jsonify({"analysis_id": analysis_id, "status": "cleared", "messages": []})


@api_bp.get("/analysis/<int:analysis_id>/setup")
def get_setup(analysis_id: int):
    log, outputs, _ = _load_completed_analysis(analysis_id)
    if not log:
        return error_response("analysis_not_found", "That analysis does not exist.", 404)
    if log["status"] != "completed" or not outputs:
        return error_response("analysis_not_ready", "This analysis does not have a setup guide yet.", 409)
    return jsonify(
        {
            "analysis_id": analysis_id,
            "setup_guide": _json_load(outputs.get("setup_json"), {}),
            "setup_guide_text": outputs.get("setup_guide_text") or "",
            "warnings": _json_load(outputs.get("warnings_json"), []),
        }
    )


@api_bp.post("/ask")
def ask_gemini():
    """Grounded Q&A through the real Gemini SDK sidecar."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return error_response("invalid_request", "Send a JSON body containing question and repoContext.", 400)

    question = payload.get("question")
    if not isinstance(question, str) or not question.strip():
        return error_response("invalid_question", "Ask a question about this repository.", 400)
    question = question.strip()
    if len(question) > MAX_QUESTION_LENGTH:
        return error_response("invalid_question", f"Keep the question under {MAX_QUESTION_LENGTH} characters.", 400)

    role = str(payload.get("role") or "student").strip().lower()
    if role not in ROLE_MODES:
        return error_response("invalid_role", "Choose either student or mentor as the role.", 400)

    try:
        context, log = _resolve_context(payload)
    except RequestProblem as exc:
        return error_response(exc.code, exc.message, exc.status)

    conversation = _conversation(payload, int(log["id"]) if log else None)
    try:
        result = GeminiClient(current_app.config).ask(
            question=question,
            role=role,
            repo_context=context,
            chat_history=conversation,
        )
    except GeminiServiceError as exc:
        return error_response(exc.code, exc.message, exc.status)

    allowed = _allowed_paths(context)
    references = list(dict.fromkeys(
        path for path in (result.get("references") or []) if isinstance(path, str) and path in allowed
    ))
    _, folder_paths = collect_paths(context.get("tree") or {})
    answer = str(result.get("answer") or "").strip()
    if not answer:
        return error_response("gemini_empty_response", "Gemini returned an empty answer. Please retry.", 502)

    if log:
        database.save_chat_message(int(log["id"]), "user", question, [], None)
        database.save_chat_message(
            int(log["id"]),
            "assistant",
            answer,
            references,
            "high" if references else "medium",
            role_mode=role,
            assumptions=result.get("assumptions") or [],
            unknowns=result.get("unknown") or [],
        )

    return jsonify(
        {
            "analysis_id": int(log["id"]) if log else None,
            "answer": answer,
            "references": references,
            "reference_details": [
                {"path": path, "type": "folder" if path in folder_paths else "file"}
                for path in references
            ],
            "assumptions": result.get("assumptions") or [],
            "unknown": result.get("unknown") or [],
            "warnings": result.get("warnings") or [],
            "source": "gemini",
            "mode": "ai",
            "role": role,
            "model": result.get("model"),
            "confidence": "high" if references else "medium",
            "suggested_questions": SUGGESTED_QUESTIONS,
        }
    )


@api_bp.post("/pr/generate")
def pr_generate():
    """Generate PR Studio content from verified repository evidence."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return error_response("invalid_request", "Send a JSON body containing a module and repoContext.", 400)

    module = str(payload.get("module") or "").strip()
    if module not in PR_MODULES:
        return error_response("invalid_module", "Choose one of the five PR Studio content modules.", 400)
    tone = str(payload.get("tone") or "professional").strip().lower()
    length = str(payload.get("length") or "standard").strip().lower()
    if tone not in PR_TONES:
        return error_response("invalid_tone", "Choose professional, conversational or technical tone.", 400)
    if length not in PR_LENGTHS:
        return error_response("invalid_length", "Choose short, standard or detailed length.", 400)
    user_details = str(payload.get("userDetails") or "").strip()
    if len(user_details) > MAX_USER_DETAILS:
        return error_response("invalid_request", f"Additional details must be under {MAX_USER_DETAILS} characters.", 400)

    try:
        context, log = _resolve_context(payload)
    except RequestProblem as exc:
        return error_response(exc.code, exc.message, exc.status)

    try:
        result = GeminiClient(current_app.config).generate_pr(
            module=module,
            tone=tone,
            length=length,
            repo_context=context,
            user_details=user_details,
        )
    except GeminiServiceError as exc:
        return error_response(exc.code, exc.message, exc.status)

    content = str(result.get("content") or "").strip()
    if not content:
        return error_response("gemini_empty_response", "Gemini returned no content. Please retry.", 502)

    content_id = None
    if log:
        content_id = database.create_pr_content(
            int(log["id"]),
            module=module,
            tone=tone,
            length=length,
            content=content,
            user_details=user_details,
            verified_facts=result.get("verifiedFacts") or [],
            unknowns=result.get("unknowns") or [],
        )
    return jsonify(
        {
            "id": content_id,
            "analysis_id": int(log["id"]) if log else None,
            "module": module,
            "tone": tone,
            "length": length,
            "content": content,
            "verified_facts": result.get("verifiedFacts") or [],
            "unknowns": result.get("unknowns") or [],
            "user_claims_used": result.get("userClaimsUsed") or [],
            "model": result.get("model"),
            "source": "gemini",
        }
    ), 201


@api_bp.get("/pr/content")
def pr_list():
    raw = request.args.get("analysis_id", "")
    try:
        analysis_id = int(raw)
    except (TypeError, ValueError):
        return error_response("invalid_analysis", "analysis_id must be an integer.", 400)
    if not database.get_analysis(analysis_id):
        return error_response("analysis_not_found", "That analysis does not exist.", 404)
    return jsonify({"analysis_id": analysis_id, "items": database.list_pr_content(analysis_id)})


@api_bp.put("/pr/content/<int:content_id>")
def pr_update(content_id: int):
    item = database.get_pr_content(content_id)
    if not item:
        return error_response("content_not_found", "That saved PR content does not exist.", 404)
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get("content"), str):
        return error_response("invalid_request", "Send a JSON body containing content.", 400)
    content = payload["content"].strip()
    if not content or len(content) > 60000:
        return error_response("invalid_request", "Content must be between 1 and 60,000 characters.", 400)
    tone = str(payload.get("tone") or item["tone"]).strip().lower()
    if tone not in PR_TONES:
        tone = item["tone"]
    database.update_pr_content(content_id, content=content, tone=tone)
    return jsonify({"item": database.get_pr_content(content_id)})


@api_bp.delete("/pr/content/<int:content_id>")
def pr_delete(content_id: int):
    if not database.delete_pr_content(content_id):
        return error_response("content_not_found", "That saved PR content does not exist.", 404)
    return jsonify({"status": "deleted", "id": content_id})


@api_bp.get("/analysis/<int:analysis_id>/availability")
def analysis_availability(analysis_id: int):
    """Check whether the repository behind a saved analysis is still available."""
    log = database.get_analysis(analysis_id)
    if not log:
        return error_response("analysis_not_found", "That analysis does not exist.", 404)
    client = GitHubClient(current_app.config, log.get("branch"))
    try:
        metadata = client.get_repository(log["owner"], log["repo_name"])
    except GitHubServiceError as exc:
        return jsonify(
            {
                "analysis_id": analysis_id,
                "available": False,
                "code": exc.code,
                "message": exc.message,
                "checked_at": database.utc_now(),
            }
        ), 200
    return jsonify(
        {
            "analysis_id": analysis_id,
            "available": True,
            "full_name": metadata.get("full_name"),
            "description": metadata.get("description"),
            "default_branch": metadata.get("default_branch"),
            "pushed_at": metadata.get("pushed_at"),
            "saved_branch": log.get("branch"),
            "checked_at": database.utc_now(),
        }
    )


@api_bp.get("/settings")
def settings():
    stats = database.history_stats()
    ai = AIService(current_app.config)
    return jsonify(
        {
            "storage": {
                "engine": "SQLite",
                "persistent_path_configured": bool(current_app.config.get("DATABASE_PATH")),
                "analyses": stats["total"],
                "pr_documents": sum(
                    len(database.list_pr_content(item["id"]))
                    for item in database.list_history(limit=200)[0]
                ),
            },
            "integrations": {
                "github_token_configured": bool(current_app.config.get("GITHUB_TOKEN")),
                "private_repos_allowed": bool(
                    current_app.config.get("GITHUB_TOKEN")
                    and current_app.config.get("ALLOW_PRIVATE_REPOS")
                ),
                "gemini": GeminiClient(current_app.config).public_status(),
                "analysis_enrichment": ai.public_status(),
            },
        }
    )


@api_bp.get("/history")
def history():
    try:
        limit = int(request.args.get("limit", 50))
        offset = int(request.args.get("offset", 0))
    except (TypeError, ValueError):
        return error_response("invalid_query", "limit and offset must be integers.", 400)
    limit = max(1, min(limit, 100))
    offset = max(0, offset)
    query = request.args.get("q", "")
    items, total = database.list_history(limit=limit, offset=offset, query=query)
    return jsonify(
        {
            "items": items,
            "total": total,
            "limit": limit,
            "offset": offset,
            "query": query,
            "stats": database.history_stats(),
        }
    )


@api_bp.delete("/history/<int:analysis_id>")
def delete_history_entry(analysis_id: int):
    """Delete one saved analysis and every result stored with it."""
    log = database.get_analysis(analysis_id)
    if not log:
        return error_response("analysis_not_found", "That saved analysis does not exist.", 404)
    deleted = database.delete_analysis(analysis_id)
    if not deleted:
        return error_response("analysis_not_found", "That saved analysis does not exist.", 404)
    return jsonify(
        {
            "status": "deleted",
            "analysis_id": analysis_id,
            "repo_name": f"{log.get('owner')}/{log.get('repo_name')}",
            "stats": database.history_stats(),
        }
    )


@api_bp.get("/health")
def health():
    return jsonify({"status": "ok", "service": "RepoRead AI"})
