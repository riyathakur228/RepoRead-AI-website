"""Detect likely important files using manifest references and filename evidence.

The detector deliberately says "likely" instead of asserting that a file is the
runtime entry point. A file becomes an entry-point candidate only when its name
matches a known convention or an existing manifest/document references it.
"""

from __future__ import annotations

import json
import posixpath
import re
import tomllib
from typing import Any

from .file_analyzer import basename, file_type_for

PRIORITY_NAMES: dict[str, tuple[int, str]] = {
    "readme.md": (100, "The repository README, a primary documentation source."),
    "readme.rst": (100, "The repository README, a primary documentation source."),
    "readme.txt": (98, "The repository README, a primary documentation source."),
    "package.json": (99, "Node.js package manifest describing dependencies, scripts and package metadata."),
    "pyproject.toml": (98, "Python project manifest describing build metadata, dependencies and scripts."),
    "requirements.txt": (96, "Python dependency manifest used for installation."),
    "requirements-dev.txt": (92, "Python development dependency manifest."),
    "setup.py": (90, "Python packaging script for installation metadata."),
    "setup.cfg": (80, "Python package/tool configuration."),
    "pipfile": (86, "Pipenv dependency manifest."),
    "poetry.lock": (70, "Poetry lock file recording resolved Python dependencies."),
    "dockerfile": (94, "Docker container build definition."),
    "docker-compose.yml": (90, "Docker Compose service definition."),
    "docker-compose.yaml": (90, "Docker Compose service definition."),
    "compose.yml": (86, "Docker Compose service definition."),
    "compose.yaml": (86, "Docker Compose service definition."),
    "makefile": (84, "Build or development task definitions."),
    "cargo.toml": (90, "Rust package manifest."),
    "go.mod": (90, "Go module definition and dependency list."),
    "pom.xml": (88, "Maven project and dependency configuration."),
    "build.gradle": (88, "Gradle build configuration."),
    "build.gradle.kts": (88, "Gradle Kotlin build configuration."),
    "composer.json": (86, "PHP Composer dependency manifest."),
    "gemfile": (86, "Ruby Bundler dependency manifest."),
    "environment.yml": (84, "Conda environment definition."),
    "environment.yaml": (84, "Conda environment definition."),
    ".env.example": (82, "Environment variable template. It lists expected configuration keys, not real secret values."),
    ".env.sample": (82, "Environment variable template. It lists expected configuration keys, not real secret values."),
    ".env.template": (82, "Environment variable template. It lists expected configuration keys, not real secret values."),
    "tsconfig.json": (76, "TypeScript compiler configuration."),
    "vite.config.js": (74, "Vite frontend build configuration."),
    "vite.config.ts": (74, "Vite frontend build configuration."),
    "next.config.js": (74, "Next.js framework configuration."),
    "next.config.mjs": (74, "Next.js framework configuration."),
    "webpack.config.js": (72, "Webpack build configuration."),
    "procfile": (78, "Process definition used by platforms such as Heroku."),
}

ENTRY_NAMES = {
    "main.py", "app.py", "server.py", "run.py", "wsgi.py", "asgi.py", "manage.py",
    "index.js", "index.ts", "index.jsx", "index.tsx", "main.js", "main.ts",
    "main.jsx", "main.tsx", "app.js", "app.ts", "app.jsx", "app.tsx", "server.js",
    "server.ts", "main.go", "main.rs", "program.cs", "index.php", "wsgi.py",
}

CONFIG_NAMES = {
    "config.py", "settings.py", "configuration.py", "config.js", "config.ts",
    "settings.json", "appsettings.json", "application.yml", "application.yaml",
    ".editorconfig", "jest.config.js", "vitest.config.ts", "pytest.ini", "tox.ini",
}

SKIP_NAMES = {
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lockb", "composer.lock",
    "gemfile.lock", "cargo.lock", "poetry.lock", "uv.lock", ".gitignore", ".gitattributes",
    "license", "license.md", "license.txt", "licence", "licence.md", "changelog.md",
    "contributing.md", "code_of_conduct.md", "security.md",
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


def _path_exists(candidate: str, by_path: dict[str, dict[str, Any]]) -> str | None:
    candidate = candidate.strip().replace("\\", "/").lstrip("./")
    if candidate in by_path:
        return candidate
    for suffix in (".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".py", ".json"):
        if candidate + suffix in by_path:
            return candidate + suffix
    for index_name in ("index.js", "index.ts", "index.jsx", "index.tsx", "__init__.py"):
        joined = posixpath.join(candidate, index_name) if candidate else index_name
        if joined in by_path:
            return joined
    return None


def _first_manifest(
    files: list[dict[str, Any]], *names: str
) -> str | None:
    """Find the shallowest matching manifest, preferring repository root files."""
    wanted = {name.lower() for name in names}
    matches = [
        item["path"] for item in files if basename(item["path"]).lower() in wanted
    ]
    return sorted(matches, key=lambda path: (path.count("/"), path.lower()))[0] if matches else None


def _reference_candidates(
    files: list[dict[str, Any]], contents: dict[str, str], readme_path: str | None
) -> dict[str, list[str]]:
    """Return path -> list of evidence descriptions that reference the path."""
    by_path = {item["path"]: item for item in files}
    references: dict[str, list[str]] = {}

    def add(candidate: str | None, evidence: str) -> None:
        if not candidate:
            return
        references.setdefault(candidate, []).append(evidence)

    package_path = _first_manifest(files, "package.json")
    if package_path and package_path in contents:
        data = _parse_json(contents[package_path])
        for key in ("main", "module", "browser"):
            value = data.get(key)
            if isinstance(value, str):
                add(_path_exists(value, by_path), f"Referenced by “{key}” in {package_path}")
        bin_value = data.get("bin")
        bin_values = [bin_value] if isinstance(bin_value, str) else list(bin_value.values()) if isinstance(bin_value, dict) else []
        for value in bin_values:
            if isinstance(value, str):
                add(_path_exists(value, by_path), f"Referenced by “bin” in {package_path}")
        scripts = data.get("scripts") if isinstance(data.get("scripts"), dict) else {}
        for script_name, script in scripts.items():
            if not isinstance(script, str):
                continue
            for token in re.split(r"[\s&|;]+", script):
                candidate = _path_exists(token, by_path)
                if candidate:
                    add(candidate, f"Referenced by the “{script_name}” script in {package_path}")

    pyproject_path = _first_manifest(files, "pyproject.toml")
    if pyproject_path and pyproject_path in contents:
        data = _parse_toml(contents[pyproject_path])
        scripts: dict[str, Any] = {}
        project = data.get("project", {}) if isinstance(data.get("project"), dict) else {}
        poetry = data.get("tool", {}).get("poetry", {}) if isinstance(data.get("tool"), dict) else {}
        if isinstance(project.get("scripts"), dict):
            scripts.update(project["scripts"])
        if isinstance(poetry.get("scripts"), dict):
            scripts.update(poetry["scripts"])
        for script_name, target in scripts.items():
            if not isinstance(target, str):
                continue
            module = target.split(":", 1)[0].replace(".", "/")
            add(_path_exists(module + ".py", by_path), f"Referenced by the “{script_name}” script in {pyproject_path}")
            add(_path_exists(module + "/__init__.py", by_path), f"Referenced by the “{script_name}” script in {pyproject_path}")

    dockerfiles = [
        item["path"]
        for item in files
        if basename(item["path"]).lower().startswith("dockerfile")
    ]
    dockerfile = (
        sorted(dockerfiles, key=lambda path: (path.count("/"), path.lower()))[0]
        if dockerfiles
        else None
    )
    if dockerfile and dockerfile in contents:
        for token in re.split(r"[\s\[\]\",']+", contents[dockerfile]):
            candidate = _path_exists(token, by_path)
            if candidate:
                add(candidate, f"Referenced in {dockerfile}")

    if readme_path and readme_path in contents:
        readme = contents[readme_path]
        # Full-path references are strong evidence; basename mentions are also useful
        # for likely entry points but only when the name is distinctive.
        for item in files:
            path = item["path"]
            if path in readme:
                add(path, f"Path mentioned in {readme_path}")
            elif basename(path).lower() in ENTRY_NAMES and re.search(
                rf"(?<![\w/]){re.escape(basename(path))}(?![\w])", readme, re.IGNORECASE
            ):
                add(path, f"Filename mentioned in {readme_path}")

    return references


def detect_important_files(
    files: list[dict[str, Any]],
    contents: dict[str, str],
    readme_path: str | None,
    max_files: int = 20,
) -> list[dict[str, Any]]:
    references = _reference_candidates(files, contents, readme_path)
    results: list[dict[str, Any]] = []

    for item in files:
        path = item["path"]
        name = basename(path).lower()
        if name in SKIP_NAMES or name == ".env" or name.endswith((".pem", ".key")):
            continue
        score = 0
        reasons: list[str] = []
        evidence: list[str] = []
        is_entry = False

        priority = PRIORITY_NAMES.get(name)
        if name.startswith("readme") and not priority:
            priority = (100, "The repository README, a primary documentation source.")
        if name.startswith("dockerfile") and not priority:
            priority = (94, "Docker container build definition.")
        if priority:
            score += priority[0]
            reasons.append(priority[1])

        if name in ENTRY_NAMES:
            score += 72
            is_entry = True
            reasons.append("The filename is a common application entry-point convention; this is a candidate, not a verified runtime trace.")
        if name in CONFIG_NAMES:
            score += 48
            reasons.append("A configuration filename that may control runtime or tooling behaviour.")

        references_for_file = references.get(path, [])
        if references_for_file:
            score += min(55, 20 + 8 * len(references_for_file))
            evidence.extend(references_for_file)
            if any("script" in ref.lower() or "main" in ref.lower() or "bin" in ref.lower() for ref in references_for_file):
                is_entry = True
                reasons.append("Referenced by a manifest entry or startup script.")

        depth = path.count("/")
        if depth == 0:
            score += 8
        elif depth <= 2:
            score += 3

        if name in {"index.html", "favicon.ico", "robots.txt"}:
            score -= 20
        if "test" in path.lower() or "spec" in path.lower():
            score -= 12

        if score >= 35:
            reason = " ".join(dict.fromkeys(reasons)).strip()
            if not reason:
                reason = "Scored as important from its path and repository references."
            if evidence:
                reason += " Evidence: " + "; ".join(dict.fromkeys(evidence)) + "."
            results.append(
                {
                    "path": path,
                    "name": basename(path),
                    "file_type": file_type_for(path),
                    "score": min(score, 200),
                    "reason": reason,
                    "evidence": sorted(set(evidence)),
                    "is_likely_entry_point": is_entry,
                    "size": int(item.get("size") or 0),
                }
            )

    results.sort(key=lambda item: (-item["score"], item["path"].count("/"), item["path"]))
    selected = results[:max_files]
    # Keep a deterministic order: most important first.
    return selected


FOLDER_DESCRIPTIONS = {
    "src": "Application source code.",
    "source": "Application source code.",
    "app": "Application source code or the main application package.",
    "lib": "Shared library or implementation code.",
    "libs": "Shared libraries.",
    "pkg": "Reusable package code.",
    "packages": "Multiple packages or workspace modules.",
    "services": "Service or business-logic modules.",
    "api": "API layer and endpoint definitions.",
    "routes": "HTTP route definitions.",
    "routers": "HTTP route definitions.",
    "controllers": "Request controllers.",
    "models": "Data models or database schemas.",
    "schemas": "Data schemas and validation definitions.",
    "database": "Database access code or migrations.",
    "db": "Database access code or migrations.",
    "migrations": "Database migration files.",
    "tests": "Automated tests.",
    "test": "Automated tests.",
    "__tests__": "Automated JavaScript tests.",
    "spec": "Test specifications.",
    "docs": "Project documentation.",
    "documentation": "Project documentation.",
    "examples": "Example code or usage samples.",
    "example": "Example code or usage samples.",
    "scripts": "Development or automation scripts.",
    "bin": "Command-line entry scripts or binaries.",
    "public": "Public/static files served by the application.",
    "static": "Static assets such as CSS, images and client-side files.",
    "assets": "Images, fonts and other static assets.",
    "components": "Reusable UI components.",
    "pages": "Application pages or views.",
    "views": "View templates or presentation code.",
    "templates": "Template files.",
    "config": "Configuration files.",
    "configs": "Configuration files.",
    "utils": "Utility/helper modules.",
    "helpers": "Helper modules.",
    "middleware": "Middleware modules.",
    "hooks": "Reusable hooks or event handlers.",
    "store": "Application state store.",
    "styles": "Stylesheets.",
    "css": "Stylesheets.",
    "images": "Image assets.",
    ".github": "GitHub automation, workflows and repository templates.",
    ".vscode": "Editor configuration for Visual Studio Code.",
    "docker": "Docker-related configuration.",
    "deploy": "Deployment configuration or scripts.",
    "ci": "Continuous integration configuration.",
    "client": "Client-side application code.",
    "server": "Server-side application code.",
    "backend": "Backend application code.",
    "frontend": "Frontend application code.",
    "web": "Web application code.",
    "cmd": "Command entry points (common in Go projects).",
    "internal": "Internal implementation packages.",
    "core": "Core implementation modules.",
    "shared": "Code shared between modules.",
    "common": "Shared/common modules.",
    "vendor": "Third-party or vendored dependencies.",
    "dist": "Built distribution output.",
    "build": "Build output or build configuration.",
}


def _count_files(node: dict[str, Any]) -> int:
    count = 0
    for child in node.get("children", []):
        if child.get("type") == "file":
            count += 1
        elif child.get("type") == "folder":
            count += _count_files(child)
    return count


def describe_folders(tree: dict[str, Any], max_folders: int = 14) -> list[dict[str, Any]]:
    folders: list[dict[str, Any]] = []

    def add(node: dict[str, Any]) -> None:
        path = node.get("path", "")
        if not path:
            return
        lower_name = basename(path).lower()
        description = FOLDER_DESCRIPTIONS.get(lower_name)
        file_count = _count_files(node)
        if file_count == 0:
            return
        documented = description is not None
        if not description:
            description = (
                f"Contains {file_count} file{'s' if file_count != 1 else ''}; "
                "its purpose is not documented in repository metadata."
            )
        folders.append(
            {
                "path": path,
                "file_count": file_count,
                "description": description,
                "documented": documented,
            }
        )

    for child in tree.get("children", []):
        if child.get("type") == "folder":
            add(child)
            if child.get("name", "").lower() in {"src", "app", "packages"}:
                for sub in child.get("children", [])[:8]:
                    if sub.get("type") == "folder":
                        add(sub)

    folders.sort(key=lambda item: (-item["file_count"], item["path"]))
    return folders[:max_folders]
