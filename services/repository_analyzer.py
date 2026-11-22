"""End-to-end repository analysis orchestration."""

from __future__ import annotations

import posixpath
from datetime import datetime, timezone
from typing import Any

from flask import current_app

from .ai_service import AIService, AIServiceError
from .context_builder import capture_repo_context
from .file_analyzer import (
    MANIFEST_NAMES,
    SOURCE_LANGUAGES,
    analyze_file_content,
    basename,
    file_type_for,
    language_for,
    merge_ai_explanation,
)
from .flow_generator import build_execution_flow
from .github_service import GitHubClient, GitHubServiceError, is_binary_path, parse_github_url
from .importance import describe_folders, detect_important_files
from .setup_generator import (
    UNKNOWN,
    extract_readme_commands,
    generate_setup_guide,
    merge_validated_ai_commands,
    render_setup_text,
    validate_ai_setup_observations,
)
from .tree_utils import build_nested_tree

MANIFEST_FETCH_PRIORITY = {
    "package.json": 100,
    "pyproject.toml": 98,
    "requirements.txt": 96,
    "dockerfile": 95,
    "docker-compose.yml": 92,
    "docker-compose.yaml": 92,
    "compose.yml": 90,
    "compose.yaml": 90,
    "makefile": 88,
    ".env.example": 86,
    ".env.sample": 85,
    ".env.template": 84,
    "setup.py": 84,
    "pipfile": 82,
    "environment.yml": 80,
    "environment.yaml": 80,
    "go.mod": 80,
    "cargo.toml": 80,
    "pom.xml": 78,
    "build.gradle": 78,
    "build.gradle.kts": 78,
    "composer.json": 78,
    "gemfile": 78,
    "tsconfig.json": 70,
    "setup.cfg": 68,
    ".nvmrc": 66,
    ".node-version": 66,
    ".python-version": 66,
    "runtime.txt": 64,
    "vite.config.js": 62,
    "vite.config.ts": 62,
    "next.config.js": 60,
    "next.config.mjs": 60,
}

README_EXTENSIONS = {".md", ".markdown", ".rst", ".txt", ""}


def _warning(
    warnings: list[dict[str, Any]],
    code: str,
    message: str,
    severity: str = "warning",
    source: str | None = None,
) -> None:
    warnings.append(
        {
            "code": code,
            "message": message,
            "severity": severity,
            "source": source,
        }
    )


def _choose_readme(files: list[dict[str, Any]]) -> str | None:
    candidates: list[tuple[int, str]] = []
    for item in files:
        path = item["path"]
        name = basename(path).lower()
        if not name.startswith("readme"):
            continue
        suffix = posixpath.splitext(name)[1]
        if suffix not in README_EXTENSIONS:
            continue
        score = 0
        if path.lower() in {"readme.md", "readme.rst", "readme.txt", "readme"}:
            score += 100
        if name == "readme.md":
            score += 30
        if path.count("/") == 0:
            score += 20
        if "docs/" in path.lower() or "documentation/" in path.lower():
            score += 5
        candidates.append((score, path))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (-item[0], item[1]))
    return candidates[0][1]


def _fetch_path(
    client: GitHubClient,
    owner: str,
    repo: str,
    branch: str,
    path: str,
    max_bytes: int,
    warnings: list[dict[str, Any]],
    *,
    label: str = "file",
) -> str | None:
    try:
        result = client.get_file(owner, repo, branch, path, max_bytes)
    except GitHubServiceError as exc:
        if exc.code == "github_rate_limit":
            raise
        if exc.code == "file_too_large":
            _warning(warnings, "file_skipped", f"{path} exceeds the analysis size limit and was not read.", "info", path)
            return None
        if exc.code == "unsupported_file_type":
            return None
        _warning(warnings, f"{label}_unavailable", f"Could not read {path}: {exc.message}", "warning", path)
        return None
    if result.get("binary"):
        return None
    return result.get("text", "")


def _manifest_candidates(files: list[dict[str, Any]]) -> list[str]:
    scored: list[tuple[int, str]] = []
    for item in files:
        path = item["path"]
        name = basename(path).lower()
        if name.endswith(".lock") or name in {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lockb"}:
            continue
        priority = MANIFEST_FETCH_PRIORITY.get(name)
        if priority is None and name.startswith("requirements") and name.endswith(".txt"):
            priority = 90
        if priority is None:
            continue
        depth_penalty = path.count("/") * 8
        scored.append((priority - depth_penalty, path))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [path for _, path in scored[:14]]


def _fallback_architecture_summary(
    metadata: dict[str, Any], overview: dict[str, Any], important_files: list[dict[str, Any]]
) -> str:
    languages = overview.get("language_breakdown", [])
    language_text = ", ".join(item["name"] for item in languages[:3]) if languages else "no language breakdown"
    entries = [item["path"] for item in important_files if item.get("is_likely_entry_point")][:4]
    parts = [
        f"{metadata['full_name']} contains {overview['file_count']:,} files across {overview['folder_count']:,} folders.",
        f"The most represented languages reported by GitHub are {language_text}.",
    ]
    if entries:
        parts.append("Likely entry-point candidates detected from filenames or manifests: " + ", ".join(entries) + ".")
    else:
        parts.append("No likely entry-point candidate was detected from filenames or manifest references.")
    manifests = [
        item["path"] for item in important_files
        if basename(item["path"]).lower() in MANIFEST_NAMES
    ][:5]
    if manifests:
        parts.append("Important manifests/configuration files include " + ", ".join(manifests) + ".")
    return " ".join(parts)


def _fallback_flow_files(
    files: list[dict[str, Any]],
    important_files: list[dict[str, Any]],
    max_file_bytes: int,
    limit: int = 6,
) -> list[str]:
    """Pick representative source files when no source file ranks as important.

    This keeps the import-focused execution flow useful for libraries where no
    conventional entry-point filename exists. These files are used for the flow
    only; they are not relabelled as important files.
    """
    important_paths = {item["path"] for item in important_files}
    scored: list[tuple[int, str]] = []
    for item in files:
        path = item["path"]
        if path in important_paths or is_binary_path(path):
            continue
        if int(item.get("size") or 0) > max_file_bytes:
            continue
        if language_for(path) not in SOURCE_LANGUAGES:
            continue
        lowered = path.lower()
        score = 0
        if lowered.startswith(("src/", "lib/", "app/", "pkg/", "internal/", "cmd/", "packages/")):
            score += 50
        score += max(0, 30 - path.count("/") * 10)
        if basename(path).lower() in {"__init__.py", "index.js", "index.ts", "mod.rs", "lib.rs", "main.go"}:
            score += 15
        if any(part in lowered for part in ("test", "spec", "example", "docs/", "vendor/", "dist/")):
            score -= 45
        scored.append((score, path))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [path for _, path in scored[:limit]]


def _select_ai_payload(
    contents: dict[str, str],
    important_files: list[dict[str, Any]],
    readme_path: str | None,
    max_files: int,
) -> list[dict[str, Any]]:
    ordered: list[str] = []
    if readme_path and readme_path in contents:
        ordered.append(readme_path)
    manifest_paths = []

    def add(path: str) -> None:
        if path in contents and path not in ordered:
            ordered.append(path)

    for item in important_files:
        if basename(item["path"]).lower() in MANIFEST_NAMES:
            manifest_paths.append(item["path"])
    for path in manifest_paths:
        add(path)
    for item in important_files:
        add(item["path"])
    payload = []
    total = 0
    for path in ordered:
        text = contents.get(path, "")
        if not text.strip():
            continue
        if total > 38000:
            break
        payload.append(
            {
                "path": path,
                "content": text[:16000],
                "file_type": file_type_for(path),
            }
        )
        total += len(text[:16000])
        if len(payload) >= max_files:
            break
    return payload


def analyze_repository(repo_url: str, client: GitHubClient | None = None) -> dict[str, Any]:
    """Fetch and analyse a public repository.

    Raises GitHubServiceError for user-facing failures. AI failures are caught and
    converted into a transparent deterministic fallback.
    """
    config = current_app.config
    parsed = parse_github_url(repo_url)
    client = client or GitHubClient(config)

    metadata = client.get_repository(parsed.owner, parsed.repo)
    branch = parsed.branch or metadata["default_branch"]

    warnings: list[dict[str, Any]] = []
    languages: dict[str, int] = {}
    try:
        languages = client.get_languages(parsed.owner, parsed.repo)
    except GitHubServiceError as exc:
        if exc.code == "github_rate_limit":
            raise
        _warning(warnings, "languages_unavailable", "GitHub language statistics could not be loaded.", "info")

    tree_response = client.get_tree(parsed.owner, parsed.repo, branch)
    if not tree_response["items"]:
        raise GitHubServiceError(
            422,
            "empty_repository",
            "This repository has no files on the selected branch, so there is nothing to analyse.",
        )

    max_tree = int(config.get("MAX_TREE_ENTRIES") or 8000)
    tree_result = build_nested_tree(parsed.owner, metadata["repo_name"], tree_response["items"], max_tree)
    tree = tree_result["tree"]
    files = [
        {"path": item["path"], "size": int(item.get("size") or 0)}
        for item in tree_response["items"]
        if item["type"] == "file"
    ]
    files_by_path = {item["path"]: item for item in files}
    all_paths = set(files_by_path)

    if tree_response.get("truncated"):
        _warning(
            warnings,
            "tree_truncated_github",
            "GitHub reported that the recursive tree response was truncated. The analysis covers the returned portion only.",
            "warning",
        )
    if tree_result.get("truncated"):
        _warning(
            warnings,
            "tree_truncated_limit",
            f"The tree contains more than {max_tree:,} entries. Only the first {max_tree:,} entries are available in the explorer.",
            "warning",
        )

    max_file_bytes = int(config.get("MAX_FILE_BYTES") or 220000)
    contents: dict[str, str] = {}

    # ------------------------------------------------------------ README
    readme_path = _choose_readme(files)
    readme_text = None
    if readme_path:
        readme_text = _fetch_path(
            client, parsed.owner, parsed.repo, branch, readme_path, max_file_bytes, warnings, label="readme"
        )
    if readme_text is None:
        try:
            readme_response = client.get_readme(parsed.owner, parsed.repo, branch)
        except GitHubServiceError as exc:
            if exc.code == "github_rate_limit":
                raise
            readme_response = None
        if readme_response and readme_response.get("path"):
            readme_path = readme_response["path"]
            readme_text = readme_response.get("text") or ""
    if readme_text is not None and readme_path:
        contents[readme_path] = readme_text
    else:
        readme_path = None
        _warning(
            warnings,
            "readme_missing",
            "No README file was found. Setup steps rely on manifests and configuration files, and missing details are marked UNKNOWN.",
            "warning",
        )

    # -------------------------------------------------- manifests / configs
    for path in _manifest_candidates(files):
        if path in contents:
            continue
        text = _fetch_path(
            client, parsed.owner, parsed.repo, branch, path, max_file_bytes, warnings, label="manifest"
        )
        if text is not None:
            contents[path] = text

    # -------------------------------------------------- important files
    important_files = detect_important_files(files, contents, readme_path, max_files=20)
    if not important_files:
        _warning(
            warnings,
            "important_files_none",
            "No strong important-file signals were found. The explorer still contains every file returned by GitHub.",
            "info",
        )

    # ------------------------------------------- fallback flow source contents
    # Libraries often have no conventional entry-point filename. In that case,
    # read a few representative source files so the import flow is still useful.
    if not any(language_for(item["path"]) in SOURCE_LANGUAGES for item in important_files):
        fallback_paths = _fallback_flow_files(files, important_files, max_file_bytes)
        fetched_fallback = 0
        for path in fallback_paths:
            if path in contents:
                continue
            text = _fetch_path(
                client, parsed.owner, parsed.repo, branch, path, max_file_bytes, warnings, label="source"
            )
            if text is not None:
                contents[path] = text
                fetched_fallback += 1
        if fetched_fallback:
            _warning(
                warnings,
                "flow_fallback_sources",
                f"No source file ranked as important. {fetched_fallback} representative source file(s) were read to build the import flow; they are not labelled as important files.",
                "info",
            )

    # ------------------------------------------- selected source contents
    max_sources = int(config.get("MAX_SOURCE_FILES") or 18)
    fetched_sources = 0
    for item in important_files:
        if fetched_sources >= max_sources:
            break
        path = item["path"]
        if path in contents:
            continue
        if is_binary_path(path):
            continue
        if item.get("size", 0) > max_file_bytes:
            continue
        text = _fetch_path(
            client, parsed.owner, parsed.repo, branch, path, max_file_bytes, warnings, label="source"
        )
        if text is not None:
            contents[path] = text
            fetched_sources += 1

    # ------------------------------------------- deterministic file cards
    summaries_by_path: dict[str, dict[str, Any]] = {}
    importance_by_path = {item["path"]: item for item in important_files}
    for item in important_files:
        path = item["path"]
        text = contents.get(path)
        if text is None:
            continue
        summaries_by_path[path] = analyze_file_content(
            path,
            text,
            all_paths=all_paths,
            importance_reason=item.get("reason", ""),
            is_entry_candidate=bool(item.get("is_likely_entry_point")),
        )

    # ---------------------------------------------------- setup + flow
    setup_guide = generate_setup_guide(
        metadata,
        files,
        contents,
        readme_path,
        important_files,
    )
    documented_commands = extract_readme_commands(
        contents.get(readme_path, "") if readme_path else "",
        readme_path or "README.md",
    )
    execution_flow = build_execution_flow(
        files=files,
        contents=contents,
        important_files=important_files,
        documented_commands=documented_commands,
        max_nodes=26,
    )
    if not readme_path:
        setup_guide.setdefault("notes", []).append(
            "README was unavailable, so the setup guide is based on manifest/configuration evidence only."
        )

    # ----------------------------------------------------------- AI layer
    ai = AIService(config)
    ai_status = ai.public_status()
    ai_metadata: dict[str, Any] = {
        "enabled": ai_status["enabled"],
        "provider": ai_status["provider"],
        "model": ai_status["model"],
        "attempted": False,
        "succeeded": False,
        "mode": "heuristic",
        "file_explanations": 0,
        "setup_commands_added": 0,
        "rejected_setup_commands": 0,
    }
    analysis_mode = "heuristic"
    architecture_source = "heuristic"
    ai_result: dict[str, Any] = {}

    if ai.enabled:
        ai_metadata["attempted"] = True
        payload = _select_ai_payload(
            contents,
            important_files,
            readme_path,
            int(config.get("MAX_AI_FILES") or 10),
        )
        heuristics = {
            "file_count": tree_result["file_count"],
            "folder_count": tree_result["folder_count"],
            "important_files": [
                {
                    "path": item["path"],
                    "reason": item["reason"],
                    "score": item["score"],
                    "is_likely_entry_point": item["is_likely_entry_point"],
                }
                for item in important_files[:14]
            ],
            "deterministic_summaries": [
                {
                    "path": item["path"],
                    "purpose": item["purpose"],
                    "summary": item["summary"],
                }
                for item in summaries_by_path.values()
            ][:14],
        }
        try:
            ai_result = ai.analyze_repository(
                metadata=metadata,
                tree_paths=sorted(all_paths),
                file_payload=payload,
                heuristics=heuristics,
                allowed_paths=all_paths,
            )
            ai_metadata["succeeded"] = True
            analysis_mode = "ai"
            ai_metadata["mode"] = "ai"
            architecture_summary_ai = ai_result.get("architecture_summary", "").strip()
            if architecture_summary_ai:
                architecture_source = "ai"

            merged_count = 0
            for ai_item in ai_result.get("file_explanations", []):
                path = ai_item.get("path")
                base = summaries_by_path.get(path)
                if not base:
                    continue
                summaries_by_path[path] = merge_ai_explanation(
                    base,
                    ai_item,
                    content=contents.get(path, ""),
                    all_paths=all_paths,
                )
                merged_count += 1
            ai_metadata["file_explanations"] = merged_count

            accepted_setup, rejected_count = validate_ai_setup_observations(
                ai_result.get("setup_observations"),
                all_paths=all_paths,
                contents=contents,
                readme_path=readme_path,
            )
            added = merge_validated_ai_commands(setup_guide, accepted_setup)
            ai_metadata["setup_commands_added"] = added
            ai_metadata["rejected_setup_commands"] = rejected_count
            if rejected_count:
                _warning(
                    warnings,
                    "ai_setup_discarded",
                    f"{rejected_count} AI-suggested setup command(s) were discarded because they were not supported by repository evidence.",
                    "info",
                )
            for message in ai_result.get("warnings", [])[:6]:
                _warning(warnings, "ai_note", message, "info")
            if not architecture_summary_ai and merged_count == 0:
                analysis_mode = "heuristic"
                ai_metadata["mode"] = "heuristic"
                _warning(
                    warnings,
                    "ai_no_usable_output",
                    "The AI response contained no usable repository analysis, so deterministic output was used.",
                    "warning",
                )
        except AIServiceError as exc:
            ai_metadata["error"] = str(exc)[:300]
            analysis_mode = "heuristic"
            ai_metadata["mode"] = "heuristic"
            current_app.logger.warning("AI provider failed during analysis: %s", exc)
            _warning(
                warnings,
                "ai_unavailable",
                f"AI enrichment was unavailable ({exc}). Deterministic evidence-based analysis was used instead.",
                "warning",
            )
        except Exception as exc:  # Defensive: never fail the whole analysis because of AI.
            ai_metadata["error"] = "Unexpected AI processing error"
            analysis_mode = "heuristic"
            ai_metadata["mode"] = "heuristic"
            current_app.logger.exception("Unexpected AI error", exc_info=exc)
            _warning(
                warnings,
                "ai_unavailable",
                "AI enrichment failed unexpectedly. Deterministic evidence-based analysis was used instead.",
                "warning",
            )
    else:
        _warning(
            warnings,
            "fallback_mode",
            "No LLM API key is configured. File explanations and the architecture summary were produced with deterministic heuristics, not an AI model.",
            "info",
        )

    # ------------------------------------------------------- overview
    total_language_bytes = sum(languages.values()) or 0
    language_breakdown = [
        {
            "name": name,
            "bytes": value,
            "percent": round((value / total_language_bytes) * 100, 1) if total_language_bytes else 0,
        }
        for name, value in sorted(languages.items(), key=lambda item: -item[1])
    ]
    primary_language = (
        language_breakdown[0]["name"]
        if language_breakdown
        else metadata.get("language") or (next(iter(execution_flow.get("stats", {}).get("languages", [])), None))
    )
    important_folders = describe_folders(tree, max_folders=14)
    # G01: prefer an AI-written folder purpose when one was grounded in the
    # repository evidence; otherwise keep the deterministic description.
    folder_map = {item["path"]: item for item in important_folders}
    ai_folder_count = 0
    for ai_folder in (ai_result.get("folder_summaries") or []):
        path = str(ai_folder.get("path") or "").strip("/")
        description = str(ai_folder.get("description") or "").strip()
        if not path or not description:
            continue
        existing = folder_map.get(path)
        if existing is None:
            continue
        existing["description"] = description
        existing["documented"] = True
        existing["source"] = "ai"
        ai_folder_count += 1
    if ai_folder_count:
        ai_metadata["folder_summaries"] = ai_folder_count

    overview: dict[str, Any] = {
        "owner": metadata["owner"],
        "repo_name": metadata["repo_name"],
        "full_name": metadata["full_name"],
        "repo_url": parsed.canonical_url,
        "html_url": metadata["html_url"],
        "description": metadata.get("description"),
        "default_branch": branch,
        "analysis_mode": analysis_mode,
        "architecture_summary": "",
        "architecture_summary_source": architecture_source,
        "languages": languages,
        "language_breakdown": language_breakdown,
        "primary_language": primary_language,
        "file_count": tree_result["file_count"],
        "folder_count": tree_result["folder_count"],
        "tree_truncated": bool(tree_result.get("truncated") or tree_response.get("truncated")),
        "important_folders": important_folders,
        "readme_path": readme_path,
        "stargazers_count": metadata.get("stargazers_count", 0),
        "forks_count": metadata.get("forks_count", 0),
        "open_issues_count": metadata.get("open_issues_count", 0),
        "license": metadata.get("license"),
        "topics": metadata.get("topics", []),
        "created_at": metadata.get("created_at"),
        "updated_at": metadata.get("updated_at"),
        "pushed_at": metadata.get("pushed_at"),
        "archived": metadata.get("archived", False),
        "important_file_count": len(important_files),
        "setup_unknown_count": len(setup_guide.get("unknowns", [])),
        "flow_node_count": execution_flow.get("stats", {}).get("node_count", 0),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
    }
    if analysis_mode == "ai" and architecture_source == "ai":
        overview["architecture_summary"] = architecture_summary_ai
        _warning(
            warnings,
            "ai_generated",
            "The architecture summary and some file explanations were AI-generated with a grounded prompt. Verify important claims against the cited source paths.",
            "info",
        )
    else:
        architecture_source = "heuristic"
        overview["architecture_summary_source"] = "heuristic"
        overview["architecture_summary"] = _fallback_architecture_summary(metadata, overview, important_files)

    if not languages:
        _warning(warnings, "languages_missing", "GitHub did not return language statistics for this repository.", "info")
    if not any(basename(path).lower() in MANIFEST_NAMES for path in files_by_path):
        _warning(
            warnings,
            "manifests_missing",
            "No supported dependency manifest was found. The setup guide may contain UNKNOWN entries.",
            "info",
        )
    if overview["setup_unknown_count"]:
        _warning(
            warnings,
            "setup_unknowns",
            f"{overview['setup_unknown_count']} setup detail(s) could not be verified and are marked UNKNOWN.",
            "info",
        )

    # Deduplicate warnings while preserving order.
    seen_warnings: set[tuple[str, str]] = set()
    unique_warnings = []
    for item in warnings:
        key = (item.get("code", ""), item.get("message", ""))
        if key not in seen_warnings:
            seen_warnings.add(key)
            unique_warnings.append(item)

    setup_guide_text = render_setup_text(setup_guide)
    file_summaries = list(summaries_by_path.values())
    # Stable order: important-file order.
    order = {item["path"]: index for index, item in enumerate(important_files)}
    file_summaries.sort(key=lambda item: (order.get(item["path"], 999), item["path"]))

    metadata_for_ai = dict(ai_metadata)
    metadata_for_ai["provider_status"] = ai_status

    # A bounded snapshot of the evidence actually loaded from GitHub. It is
    # persisted so Gemini Q&A and PR Studio can stay grounded after a refresh.
    repo_context = capture_repo_context(
        overview=overview,
        tree=tree,
        contents=contents,
        readme_path=readme_path,
        important_files=important_files,
        execution_flow=execution_flow,
        setup_guide=setup_guide,
        setup_guide_text=setup_guide_text,
        warnings=unique_warnings,
    )

    return {
        "parsed": {
            "owner": parsed.owner,
            "repo_name": parsed.repo,
            "branch": branch,
            "canonical_url": parsed.canonical_url,
        },
        "metadata": metadata,
        "overview": overview,
        "tree": tree,
        "tree_stats": {
            "file_count": tree_result["file_count"],
            "folder_count": tree_result["folder_count"],
            "truncated": tree_result.get("truncated", False),
        },
        "important_files": important_files,
        "file_summaries": file_summaries,
        "execution_flow": execution_flow,
        "setup_guide": setup_guide,
        "setup_guide_text": setup_guide_text,
        "warnings": unique_warnings,
        "analysis_mode": analysis_mode,
        "ai_metadata": metadata_for_ai,
        "repo_context": repo_context,
        "branch": branch,
    }


def analyse_single_file(
    path: str,
    content: str,
    *,
    all_paths: set[str],
    important_files: list[dict[str, Any]],
    metadata: dict[str, Any],
    context_contents: dict[str, str] | None = None,
    detail: str = "brief",
) -> dict[str, Any]:
    """Explain one already-fetched file, optionally with AI enrichment.

    The caller is responsible for retrieving the file from GitHub and for saving
    the returned summary. The route stores it in file_summaries.

    ``detail`` selects the depth of the explanation: "brief" produces the
    default 1-2 sentence card, "detailed" asks the model for a longer,
    section-by-section walkthrough of the same file.
    """
    config = current_app.config
    important_map = {item["path"]: item for item in important_files}
    item = important_map.get(path, {})
    base = analyze_file_content(
        path,
        content,
        all_paths=all_paths,
        importance_reason=item.get("reason", ""),
        is_entry_candidate=bool(item.get("is_likely_entry_point")),
    )

    ai = AIService(config)
    if ai.enabled and content.strip():
        context_files = {
            key: value for key, value in (context_contents or {}).items() if key != path
        }
        try:
            ai_result = ai.explain_file(
                path=path,
                content=content,
                metadata=metadata,
                context_files=context_files,
                allowed_paths=all_paths,
                heuristic=base,
                detail=detail,
            )
            base = merge_ai_explanation(
                base,
                ai_result,
                content=content,
                all_paths=all_paths,
            )
            base["ai_note"] = "AI-assisted explanation, grounded in the supplied file content."
        except AIServiceError:
            base["ai_note"] = "AI was unavailable for this file; deterministic explanation shown."
    base["detail_level"] = "detailed" if detail == "detailed" else "brief"
    return base
