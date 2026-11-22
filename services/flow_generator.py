"""Build an evidence-based module/flow graph.

Solid edges come from imports actually parsed from file content.
A dashed edge is only added when a documented command or manifest script points
to an existing entry file. It is labelled as inferred, never as a runtime trace.
"""

from __future__ import annotations

import json
import posixpath
import re
import tomllib
from typing import Any

from .file_analyzer import (
    SOURCE_LANGUAGES,
    basename,
    file_type_for,
    language_for,
    parse_imports,
    resolve_imports,
)

SOURCE_EXTENSIONS = {
    ".py", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".go", ".rs", ".java",
    ".kt", ".kts", ".rb", ".php", ".cs", ".c", ".cpp", ".h", ".hpp", ".swift",
    ".dart", ".vue", ".svelte",
}


def _parse_json(text: str) -> dict[str, Any]:
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else {}
    except (json.JSONDecodeError, TypeError):
        return {}


def _parse_toml(text: str) -> dict[str, Any]:
    try:
        value = tomllib.loads(text)
        return value if isinstance(value, dict) else {}
    except (tomllib.TOMLDecodeError, TypeError):
        return {}


def _resolve_file_token(token: str, all_paths: set[str]) -> str | None:
    token = token.strip().strip("'\"`()[]{};,.").replace("\\", "/")
    if not token or token.startswith("-"):
        return None
    if ":" in token:
        token = token.split(":", 1)[0]
    if token in all_paths:
        return token
    cleaned = token.lstrip("./")
    if cleaned in all_paths:
        return cleaned
    if cleaned.endswith((".py", ".js", ".ts", ".tsx", ".jsx", ".mjs", ".cjs", ".go", ".rs", ".rb", ".php")):
        matches = [p for p in all_paths if p.endswith("/" + cleaned) or p == cleaned]
        if len(matches) == 1:
            return matches[0]
    # Python/JS module notation such as app.main or app/main
    module_path = cleaned.replace(".", "/")
    for candidate in (
        module_path + ".py",
        module_path + "/__init__.py",
        module_path + ".js",
        module_path + ".ts",
        module_path + "/index.js",
        module_path + "/index.ts",
    ):
        if candidate in all_paths:
            return candidate
        matches = [p for p in all_paths if p.endswith("/" + candidate)]
        if len(matches) == 1:
            return matches[0]
    return None


def _tokens(command: str) -> list[str]:
    return [token for token in re.split(r"\s+", command.strip()) if token]


def _file_from_command(command: str, all_paths: set[str]) -> str | None:
    lowered = command.lower()
    tokens = _tokens(command)
    # Skip the executable and common flags, but check every token as a path/module.
    for token in tokens[1:]:
        if token.startswith("-"):
            continue
        resolved = _resolve_file_token(token, all_paths)
        if resolved:
            return resolved
    if lowered.startswith("python ") and "-m" in tokens:
        index = tokens.index("-m")
        if index + 1 < len(tokens):
            resolved = _resolve_file_token(tokens[index + 1], all_paths)
            if resolved:
                return resolved
    return None


def _package_script_entry(
    package_json_path: str | None,
    contents: dict[str, str],
    all_paths: set[str],
) -> tuple[str | None, str | None]:
    if not package_json_path or package_json_path not in contents:
        return None, None
    data = _parse_json(contents[package_json_path])
    scripts = data.get("scripts") if isinstance(data.get("scripts"), dict) else {}
    for name in ("start", "dev", "serve", "develop"):
        script = scripts.get(name)
        if not isinstance(script, str):
            continue
        for token in _tokens(script):
            resolved = _resolve_file_token(token, all_paths)
            if resolved:
                return resolved, name
    return None, None


def _pyproject_script_entry(
    pyproject_path: str | None, contents: dict[str, str], all_paths: set[str]
) -> str | None:
    if not pyproject_path or pyproject_path not in contents:
        return None
    data = _parse_toml(contents[pyproject_path])
    project = data.get("project", {}) if isinstance(data.get("project"), dict) else {}
    poetry = data.get("tool", {}).get("poetry", {}) if isinstance(data.get("tool"), dict) else {}
    scripts: dict[str, Any] = {}
    if isinstance(project.get("scripts"), dict):
        scripts.update(project["scripts"])
    if isinstance(poetry.get("scripts"), dict):
        scripts.update(poetry["scripts"])
    for target in scripts.values():
        if not isinstance(target, str):
            continue
        resolved = _resolve_file_token(target.split(":", 1)[0], all_paths)
        if resolved:
            return resolved
    return None


def detect_startup(
    *,
    files: list[dict[str, Any]],
    contents: dict[str, str],
    documented_commands: list[dict[str, Any]],
) -> dict[str, Any] | None:
    all_paths = {item["path"] for item in files}

    def shallowest(name: str) -> str | None:
        matches = [p for p in contents if basename(p).lower() == name]
        return sorted(matches, key=lambda p: (p.count("/"), p.lower()))[0] if matches else None

    package_path = shallowest("package.json")
    pyproject_path = shallowest("pyproject.toml")

    for item in documented_commands:
        if item.get("category") != "run":
            continue
        command = item.get("command", "")
        entry = _file_from_command(command, all_paths)
        if entry:
            return {
                "command": command,
                "source": item.get("source") or "README.md",
                "entry_path": entry,
                "documented": True,
                "reason": "A documented run command references this file.",
            }
        if re.match(r"^(npm|yarn|pnpm|bun)\b", command.lower()):
            entry, script_name = _package_script_entry(package_path, contents, all_paths)
            if entry:
                return {
                    "command": command,
                    "source": package_path or "package.json",
                    "entry_path": entry,
                    "documented": True,
                    "reason": f"The documented command runs the “{script_name}” package script, which references this file.",
                }

    entry, script_name = _package_script_entry(package_path, contents, all_paths)
    if entry:
        return {
            "command": f"package.json → {script_name}",
            "source": package_path or "package.json",
            "entry_path": entry,
            "documented": False,
            "reason": f"The “{script_name}” script in package.json references this file. Startup order is inferred, not traced.",
        }

    entry = _pyproject_script_entry(pyproject_path, contents, all_paths)
    if entry:
        return {
            "command": "pyproject.toml → project script",
            "source": pyproject_path or "pyproject.toml",
            "entry_path": entry,
            "documented": False,
            "reason": "A declared project script references this module. Startup order is inferred, not traced.",
        }

    # Dockerfile CMD/ENTRYPOINT may reference a source file.
    for path, text in contents.items():
        if not basename(path).lower().startswith("dockerfile"):
            continue
        for line in text.splitlines():
            if re.match(r"^\s*(CMD|ENTRYPOINT)\b", line, re.IGNORECASE):
                entry = _file_from_command(line, all_paths)
                if entry:
                    return {
                        "command": line.strip(),
                        "source": path,
                        "entry_path": entry,
                        "documented": False,
                        "reason": "The Dockerfile command references this file. Container startup is inferred, not traced.",
                    }
    return None


def build_execution_flow(
    *,
    files: list[dict[str, Any]],
    contents: dict[str, str],
    important_files: list[dict[str, Any]],
    documented_commands: list[dict[str, Any]],
    max_nodes: int = 26,
) -> dict[str, Any]:
    all_paths = {item["path"] for item in files}
    entry_candidates = {
        item["path"] for item in important_files if item.get("is_likely_entry_point")
    }
    startup = detect_startup(files=files, contents=contents, documented_commands=documented_commands)

    # Start from source files whose content was retrieved.
    candidate_paths = [
        path
        for path in contents
        if language_for(path) in SOURCE_LANGUAGES or path.lower().endswith(tuple(SOURCE_EXTENSIONS))
    ]
    # Entry points must be included even when their imports are few.
    for path in entry_candidates:
        if path in all_paths and path not in candidate_paths:
            candidate_paths.append(path)
    if startup and startup["entry_path"] not in candidate_paths:
        candidate_paths.insert(0, startup["entry_path"])

    edges: list[dict[str, Any]] = []
    edge_keys: set[tuple[str, str]] = set()
    connected_targets: set[str] = set()
    for path in candidate_paths:
        text = contents.get(path, "")
        imports = parse_imports(path, text)
        for related in resolve_imports(path, imports, all_paths):
            connected_targets.add(related)
            key = (path, related)
            if key in edge_keys:
                continue
            edge_keys.add(key)
            evidence_line = next(
                (
                    item.get("line")
                    for item in imports
                    if related.endswith(str(item.get("module", "")).replace(".", "/") + ".py")
                    or str(item.get("module", "")).endswith(posixpath.basename(related).rsplit(".", 1)[0])
                ),
                None,
            )
            edges.append(
                {
                    "from": path,
                    "to": related,
                    "type": "import",
                    "label": "import detected",
                    "evidence": f"{path}" + (f":{evidence_line}" if evidence_line else ""),
                }
            )

    included_paths: list[str] = []
    if startup and startup["entry_path"]:
        included_paths.append(startup["entry_path"])
    for path in candidate_paths:
        if path not in included_paths:
            included_paths.append(path)
    for path in sorted(connected_targets):
        if path not in included_paths:
            included_paths.append(path)

    if len(included_paths) > max_nodes:
        keep = set(included_paths[:max_nodes])
        if startup:
            keep.add(startup["entry_path"])
        included_paths = [path for path in included_paths if path in keep]

    included = set(included_paths)
    edges = [edge for edge in edges if edge["from"] in included and edge["to"] in included]

    nodes: list[dict[str, Any]] = []
    node_ids: dict[str, str] = {}
    if startup:
        startup_id = "startup"
        node_ids[startup_id] = startup_id
        nodes.append(
            {
                "id": startup_id,
                "label": "Startup command",
                "path": None,
                "kind": "startup",
                "file_type": "Command",
                "role": startup.get("command", ""),
            }
        )
        if startup["entry_path"] in included:
            edges.append(
                {
                    "from": startup_id,
                    "to": startup["entry_path"],
                    "type": "inferred",
                    "label": "inferred start",
                    "evidence": startup.get("source") or "repository documentation",
                }
            )

    for index, path in enumerate(included_paths, start=1):
        node_id = f"n{index}"
        node_ids[path] = node_id
        role = "Entry-point candidate" if path in entry_candidates or (
            startup and path == startup["entry_path"]
        ) else "Module"
        nodes.append(
            {
                "id": node_id,
                "label": basename(path),
                "path": path,
                "kind": "entry" if role == "Entry-point candidate" else "file",
                "file_type": file_type_for(path),
                "role": role,
            }
        )

    # Translate path-based edges to node IDs, dropping anything not rendered.
    mapped_edges: list[dict[str, Any]] = []
    for edge in edges:
        source_id = edge["from"] if edge["from"] == "startup" else node_ids.get(edge["from"])
        target_id = node_ids.get(edge["to"])
        if not source_id or not target_id or source_id == target_id:
            continue
        mapped_edges.append(
            {
                "from": source_id,
                "to": target_id,
                "type": edge["type"],
                "label": edge["label"],
                "evidence": edge["evidence"],
            }
        )

    notes: list[str] = []
    if not nodes:
        notes.append("No source files were parsed, so no module graph could be built from evidence.")
    if not any(edge["type"] == "import" for edge in mapped_edges):
        notes.append("No local import relationships were detected among the selected files. The graph may be incomplete for this language.")
    if not startup:
        notes.append("No documented run command or manifest script could be linked to an existing entry file. No startup edge was invented.")
    if len(included_paths) > max_nodes:
        notes.append(f"The graph was limited to {max_nodes} nodes to keep it readable.")
    languages = sorted({language_for(path) for path in included_paths if language_for(path)})
    notes.append("Import parsing currently covers Python and JavaScript/TypeScript/Ruby; other languages may show fewer relationships.")

    return {
        "nodes": nodes,
        "edges": mapped_edges,
        "startup": startup,
        "notes": list(dict.fromkeys(notes)),
        "stats": {
            "node_count": len(nodes),
            "detected_import_edges": sum(1 for edge in mapped_edges if edge["type"] == "import"),
            "inferred_edges": sum(1 for edge in mapped_edges if edge["type"] == "inferred"),
            "languages": languages,
        },
        "legend": {
            "import": "Solid arrow: an import or local reference was detected in the source file.",
            "inferred": "Dashed arrow: a startup link inferred from a documented command or manifest. This is not a runtime trace.",
        },
        "disclaimer": "This diagram is a static, evidence-based summary. It is not a verified runtime call graph or execution trace.",
    }
