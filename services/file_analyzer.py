"""Deterministic, evidence-based analysis of individual repository files.

The functions here never execute repository code. They only parse text that was
retrieved from GitHub. Heuristic conclusions are labelled as such and AI output
is validated before being merged.
"""

from __future__ import annotations

import json
import posixpath
import re
import tomllib
from pathlib import PurePosixPath
from typing import Any

# ---------------------------------------------------------------------------
# File types and languages
# ---------------------------------------------------------------------------

LANGUAGE_BY_EXTENSION = {
    ".py": "Python", ".pyi": "Python", ".js": "JavaScript", ".mjs": "JavaScript",
    ".cjs": "JavaScript", ".jsx": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript",
    ".json": "JSON", ".md": "Markdown", ".markdown": "Markdown", ".rst": "reStructuredText",
    ".txt": "Text", ".yml": "YAML", ".yaml": "YAML", ".toml": "TOML", ".ini": "INI",
    ".cfg": "INI", ".conf": "Configuration", ".html": "HTML", ".htm": "HTML",
    ".css": "CSS", ".scss": "SCSS", ".sass": "Sass", ".less": "Less", ".sql": "SQL",
    ".sh": "Shell", ".bash": "Shell", ".ps1": "PowerShell", ".bat": "Batch",
    ".go": "Go", ".rs": "Rust", ".java": "Java", ".kt": "Kotlin", ".kts": "Kotlin",
    ".c": "C", ".h": "C", ".cpp": "C++", ".cc": "C++", ".hpp": "C++", ".cs": "C#",
    ".php": "PHP", ".rb": "Ruby", ".swift": "Swift", ".dart": "Dart", ".r": "R",
    ".vue": "Vue", ".svelte": "Svelte", ".graphql": "GraphQL", ".gql": "GraphQL",
    ".xml": "XML", ".svg": "SVG", ".env": "Environment", ".lock": "Lock file",
}

SPECIAL_FILE_TYPES = {
    "readme": "Markdown documentation",
    "license": "License",
    "licence": "License",
    "dockerfile": "Dockerfile",
    "makefile": "Makefile",
    "procfile": "Procfile",
    "justfile": "Justfile",
    "gemfile": "Ruby manifest",
    "rakefile": "Ruby task file",
    "vagrantfile": "Vagrantfile",
    "cmakelists.txt": "CMake build",
}

SOURCE_LANGUAGES = {
    "Python", "JavaScript", "TypeScript", "Go", "Rust", "Java", "Kotlin", "C",
    "C++", "C#", "PHP", "Ruby", "Swift", "Dart", "R", "Vue", "Svelte",
}

MANIFEST_NAMES = {
    "package.json", "pyproject.toml", "requirements.txt", "setup.py", "setup.cfg",
    "pipfile", "poetry.lock", "uv.lock", "cargo.toml", "go.mod", "pom.xml",
    "build.gradle", "build.gradle.kts", "composer.json", "gemfile", "environment.yml",
    "environment.yaml", "dockerfile", "docker-compose.yml", "docker-compose.yaml",
    "makefile", "tsconfig.json", "vite.config.js", "vite.config.ts", "next.config.js",
    "next.config.mjs", "nuxt.config.ts", ".env.example", ".env.sample", ".env.template",
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lockb",
}


def basename(path: str) -> str:
    return PurePosixPath(path).name


def file_type_for(path: str) -> str:
    name = basename(path).lower()
    stem = name.split(".", 1)[0]
    if name in {"dockerfile", "containerfile"} or name.startswith("dockerfile."):
        return "Dockerfile"
    if name in {"makefile", "gnumakefile"}:
        return "Makefile"
    if name.startswith("readme"):
        return "Markdown documentation"
    if name.startswith("license") or name.startswith("licence"):
        return "License"
    if name in {".env.example", ".env.sample", ".env.template"} or name.startswith(".env."):
        return "Environment template"
    if name in {"package.json", "composer.json", "tsconfig.json"}:
        return "JSON configuration"
    if name in {"pyproject.toml", "cargo.toml"}:
        return "TOML configuration"
    if name in {"requirements.txt", "pipfile"}:
        return "Dependency manifest"
    if stem in SPECIAL_FILE_TYPES:
        return SPECIAL_FILE_TYPES[stem]
    suffix = PurePosixPath(name).suffix
    return LANGUAGE_BY_EXTENSION.get(suffix, "Text" if suffix else "Text file")


def language_for(path: str) -> str:
    suffix = PurePosixPath(path).suffix.lower()
    return LANGUAGE_BY_EXTENSION.get(suffix, "")


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------

PY_IMPORT_RE = re.compile(r"^\s*import\s+([A-Za-z_][\w.]*)", re.MULTILINE)
PY_FROM_RE = re.compile(r"^\s*from\s+(\.*[A-Za-z_][\w.]*)\s+import\b", re.MULTILINE)
JS_IMPORT_RE = re.compile(
    r"""(?:import\s+(?:[\s\S]*?\s+from\s+)?|export\s+[\s\S]*?\s+from\s+)['"]([^'"]+)['"]""",
    re.MULTILINE,
)
JS_REQUIRE_RE = re.compile(r"""require\(\s*['"]([^'"]+)['"]\s*\)""")
GO_IMPORT_RE = re.compile(r'^\s*import\s+(?:\(\s*)?["`]([^"`]+)["`]', re.MULTILINE)
RUBY_REQUIRE_RE = re.compile(r"""require(?:_relative)?\s+['"]([^'"]+)['"]""")

DOCSTRING_RE = re.compile(r'^\s*(?:"""|\'\'\')(.+?)(?:"""|\'\'\')', re.DOTALL)
JS_BLOCK_COMMENT_RE = re.compile(r"^\s*/\*\*?([\s\S]*?)\*/", re.MULTILINE)
LINE_COMMENT_RE = re.compile(r"^\s*(?:#|//|--)\s?(.+)", re.MULTILINE)


def _clean(text: str, limit: int = 500) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text[:limit].rstrip(" ,;:") + ("…" if len(text) > limit else "")


def _first_sentence(text: str, limit: int = 240) -> str:
    text = _clean(text, limit * 2)
    if not text:
        return ""
    match = re.match(r"(.+?[.!?])(?:\s|$)", text)
    sentence = match.group(1) if match else text
    return _clean(sentence, limit)


def _read_first_meaningful_comment(content: str) -> str:
    doc = DOCSTRING_RE.match(content)
    if doc:
        return _clean(doc.group(1), 400)
    block = JS_BLOCK_COMMENT_RE.match(content)
    if block:
        cleaned = re.sub(r"^\s*\*\s?", "", block.group(1), flags=re.MULTILINE)
        return _clean(cleaned, 400)
    for match in LINE_COMMENT_RE.finditer(content[:2500]):
        value = match.group(1).strip()
        if value and not value.startswith(("!", "TODO", "FIXME")):
            return _clean(value, 300)
    return ""


def parse_imports(path: str, content: str) -> list[dict[str, Any]]:
    imports: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    language = language_for(path)

    def add(module: str, kind: str = "import", line: int | None = None) -> None:
        module = module.strip()
        if not module:
            return
        key = (module, kind)
        if key in seen:
            return
        seen.add(key)
        imports.append({"module": module, "kind": kind, "line": line})

    if language == "Python":
        for match in PY_FROM_RE.finditer(content):
            line = content.count("\n", 0, match.start()) + 1
            add(match.group(1), "import", line)
        for match in PY_IMPORT_RE.finditer(content):
            line = content.count("\n", 0, match.start()) + 1
            for module in match.group(1).split(","):
                add(module.strip(), "import", line)
    elif language in {"JavaScript", "TypeScript", "Vue", "Svelte"}:
        for regex in (JS_IMPORT_RE, JS_REQUIRE_RE):
            for match in regex.finditer(content):
                line = content.count("\n", 0, match.start()) + 1
                add(match.group(1), "import", line)
    elif language == "Go":
        for match in GO_IMPORT_RE.finditer(content):
            line = content.count("\n", 0, match.start()) + 1
            add(match.group(1), "import", line)
    elif language == "Ruby":
        for match in RUBY_REQUIRE_RE.finditer(content):
            line = content.count("\n", 0, match.start()) + 1
            add(match.group(1), "import", line)

    return imports[:40]


def parse_symbols(path: str, content: str) -> list[dict[str, Any]]:
    language = language_for(path)
    patterns: list[tuple[str, re.Pattern[str]]] = []
    if language == "Python":
        patterns = [
            ("class", re.compile(r"^\s*class\s+([A-Za-z_]\w*)", re.MULTILINE)),
            ("function", re.compile(r"^\s*(?:async\s+)?def\s+([A-Za-z_]\w*)", re.MULTILINE)),
        ]
    elif language in {"JavaScript", "TypeScript", "Vue", "Svelte"}:
        patterns = [
            ("class", re.compile(r"^\s*(?:export\s+)?(?:default\s+)?class\s+([A-Za-z_$][\w$]*)", re.MULTILINE)),
            ("function", re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)", re.MULTILINE)),
            ("function", re.compile(r"^\s*(?:export\s+)?const\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>", re.MULTILINE)),
            ("function", re.compile(r"^\s*(?:export\s+)?const\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?function\b", re.MULTILINE)),
            ("type", re.compile(r"^\s*(?:export\s+)?(?:interface|type)\s+([A-Za-z_$][\w$]*)", re.MULTILINE)),
        ]
    elif language == "Go":
        patterns = [
            ("function", re.compile(r"^\s*func\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)", re.MULTILINE)),
            ("type", re.compile(r"^\s*type\s+([A-Za-z_]\w*)\s+(?:struct|interface)", re.MULTILINE)),
        ]
    elif language in {"Java", "Kotlin", "C#"}:
        patterns = [
            ("class", re.compile(r"^\s*(?:public\s+|private\s+|protected\s+)?(?:abstract\s+|final\s+)?(?:class|interface|enum|record)\s+([A-Za-z_]\w*)", re.MULTILINE)),
            ("function", re.compile(r"^\s*(?:public|private|protected|static|async|final|\s)+[\w<>\[\], ?]+\s+([A-Za-z_]\w*)\s*\([^;]*\)\s*\{", re.MULTILINE)),
        ]
    elif language in {"Rust"}:
        patterns = [
            ("function", re.compile(r"^\s*(?:pub\s+)?(?:async\s+)?fn\s+([A-Za-z_]\w*)", re.MULTILINE)),
            ("type", re.compile(r"^\s*(?:pub\s+)?(?:struct|enum|trait)\s+([A-Za-z_]\w*)", re.MULTILINE)),
        ]
    elif language == "PHP":
        patterns = [
            ("class", re.compile(r"^\s*(?:abstract\s+|final\s+)?class\s+([A-Za-z_]\w*)", re.MULTILINE)),
            ("function", re.compile(r"^\s*(?:public\s+|private\s+|protected\s+|static\s+)*function\s+([A-Za-z_]\w*)", re.MULTILINE)),
        ]
    elif language == "Ruby":
        patterns = [
            ("class", re.compile(r"^\s*(?:class|module)\s+([A-Z]\w*)", re.MULTILINE)),
            ("function", re.compile(r"^\s*def\s+([A-Za-z_]\w*[!?=]?)", re.MULTILINE)),
        ]

    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    for kind, regex in patterns:
        for match in regex.finditer(content):
            name = match.group(1)
            if name in seen or name in {"if", "for", "while", "switch", "catch", "constructor"}:
                continue
            seen.add(name)
            results.append(
                {
                    "name": name,
                    "kind": kind,
                    "line": content.count("\n", 0, match.start()) + 1,
                }
            )
            if len(results) >= 15:
                return results
    return results


def _parse_json(content: str) -> dict[str, Any] | None:
    try:
        value = json.loads(content)
        return value if isinstance(value, dict) else None
    except (json.JSONDecodeError, TypeError):
        return None


def _parse_toml(content: str) -> dict[str, Any] | None:
    try:
        value = tomllib.loads(content)
        return value if isinstance(value, dict) else None
    except (tomllib.TOMLDecodeError, TypeError):
        return None


def _package_json_details(content: str) -> dict[str, Any]:
    data = _parse_json(content) or {}
    deps = data.get("dependencies") if isinstance(data.get("dependencies"), dict) else {}
    dev_deps = data.get("devDependencies") if isinstance(data.get("devDependencies"), dict) else {}
    scripts = data.get("scripts") if isinstance(data.get("scripts"), dict) else {}
    related: list[str] = []
    for key in ("main", "module", "types", "typings"):
        value = data.get(key)
        if isinstance(value, str):
            related.append(value.lstrip("./"))
    bin_value = data.get("bin")
    if isinstance(bin_value, str):
        related.append(bin_value.lstrip("./"))
    elif isinstance(bin_value, dict):
        related.extend(str(v).lstrip("./") for v in bin_value.values() if isinstance(v, str))
    return {
        "name": data.get("name"),
        "version": data.get("version"),
        "description": data.get("description"),
        "deps": deps,
        "dev_deps": dev_deps,
        "scripts": scripts,
        "engines": data.get("engines") if isinstance(data.get("engines"), dict) else {},
        "related": related,
    }


def _requirement_names(content: str) -> list[str]:
    names: list[str] = []
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("#", "-", "git+", "http://", "https://")):
            continue
        name = re.split(r"[<>=!~;\[\s]", line, maxsplit=1)[0].strip()
        if name and re.match(r"^[A-Za-z0-9_.-]+$", name):
            names.append(name)
    return names


def _env_keys(content: str) -> list[str]:
    keys: list[str] = []
    for line in content.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key = line.split("=", 1)[0].strip()
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", key):
            keys.append(key)
    return keys


def _docker_details(content: str) -> dict[str, Any]:
    froms = re.findall(r"^\s*FROM\s+([^\s]+)", content, re.MULTILINE | re.IGNORECASE)
    exposed = re.findall(r"^\s*EXPOSE\s+(.+)", content, re.MULTILINE | re.IGNORECASE)
    cmds = re.findall(r"^\s*(?:CMD|ENTRYPOINT)\s+(.+)", content, re.MULTILINE | re.IGNORECASE)
    return {"from": froms[:3], "exposed": exposed[:5], "commands": cmds[:3]}


def _pyproject_details(content: str) -> dict[str, Any]:
    data = _parse_toml(content) or {}
    project = data.get("project") if isinstance(data.get("project"), dict) else {}
    poetry = data.get("tool", {}).get("poetry", {}) if isinstance(data.get("tool"), dict) else {}
    build = data.get("build-system", {}) if isinstance(data.get("build-system"), dict) else {}
    deps = project.get("dependencies") if isinstance(project.get("dependencies"), list) else []
    poetry_deps = poetry.get("dependencies") if isinstance(poetry.get("dependencies"), dict) else {}
    scripts = project.get("scripts") if isinstance(project.get("scripts"), dict) else {}
    poetry_scripts = poetry.get("scripts") if isinstance(poetry.get("scripts"), dict) else {}
    return {
        "name": project.get("name") or poetry.get("name"),
        "description": project.get("description") or poetry.get("description"),
        "requires_python": project.get("requires-python") or poetry.get("python"),
        "deps": deps,
        "poetry_deps": [k for k in poetry_deps if k.lower() != "python"],
        "scripts": {**poetry_scripts, **scripts},
        "backend": build.get("build-backend"),
    }


def resolve_imports(
    path: str, imports: list[dict[str, Any]], all_paths: set[str]
) -> list[str]:
    """Resolve local imports to real repository paths (never invents paths)."""
    related: list[str] = []
    current_dir = posixpath.dirname(path)
    language = language_for(path)
    all_paths_normalized = {p.lstrip("./"): p for p in all_paths}

    def add_candidate(candidate: str) -> None:
        candidate = posixpath.normpath(candidate).lstrip("./")
        if candidate in all_paths and candidate not in related:
            related.append(candidate)

    def add_python_base(base: str) -> None:
        base = base.strip("/")
        if not base:
            return
        add_candidate(base + ".py")
        add_candidate(base + "/__init__.py")
        # A unique suffix match handles projects whose import root is src/.
        if not any(base + s in all_paths for s in (".py", "/__init__.py")):
            matches = [
                real
                for normalized, real in all_paths_normalized.items()
                if normalized.endswith(base + ".py") or normalized.endswith(base + "/__init__.py")
            ]
            if len(matches) == 1 and matches[0] not in related:
                related.append(matches[0])

    if language == "Python":
        current_parts = current_dir.split("/") if current_dir else []
        for item in imports:
            module = item.get("module", "")
            if not module:
                continue
            if module.startswith("."):
                dots = len(module) - len(module.lstrip("."))
                rest = module.lstrip(".")
                up = max(0, dots - 1)
                base_parts = current_parts[: max(0, len(current_parts) - up)]
                if rest:
                    base_parts += rest.split(".")
                add_python_base("/".join(base_parts))
            else:
                add_python_base(module.replace(".", "/"))
    elif language in {"JavaScript", "TypeScript", "Vue", "Svelte"}:
        extensions = [".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".json", ".vue", ".svelte"]
        for item in imports:
            module = item.get("module", "")
            if not module.startswith("."):
                continue
            base = posixpath.normpath(posixpath.join(current_dir, module))
            if base.startswith(".."):
                continue
            add_candidate(base)
            for ext in extensions:
                add_candidate(base + ext)
                add_candidate(posixpath.join(base, "index" + ext))
    elif language == "Ruby":
        for item in imports:
            module = item.get("module", "")
            if not module:
                continue
            normalized = module.lstrip("./")
            add_candidate(normalized)
            add_candidate(normalized + ".rb")
            add_candidate(posixpath.join(current_dir, normalized + ".rb"))

    return related[:20]


# ---------------------------------------------------------------------------
# Main deterministic analysis
# ---------------------------------------------------------------------------

def analyze_file_content(
    path: str,
    content: str,
    *,
    all_paths: set[str] | None = None,
    importance_reason: str = "",
    is_entry_candidate: bool = False,
) -> dict[str, Any]:
    all_paths = all_paths or set()
    name = basename(path).lower()
    suffix = PurePosixPath(path).suffix.lower()
    language = language_for(path)
    file_type = file_type_for(path)
    text = content or ""
    lines = text.count("\n") + (1 if text else 0)
    imports = parse_imports(path, text)
    symbols = parse_symbols(path, text)
    related = resolve_imports(path, imports, all_paths)
    confidence = "medium"
    purpose = ""
    summary = ""

    if name.startswith("readme"):
        headings = re.findall(r"^\s{0,3}#{1,6}\s+(.+)$", text, re.MULTILINE)
        title = _clean(headings[0], 120) if headings else ""
        fence_count = len(re.findall(r"^\s*```", text, re.MULTILINE)) // 2
        purpose = "Project documentation. It explains the repository and may contain setup, usage or contribution notes."
        first_para = _first_paragraph(text)
        if title and first_para:
            summary = f"README titled “{title}”. It opens with: {_clean(first_para, 180)}"
        elif title:
            summary = f"README titled “{title}”."
        else:
            summary = "Project README containing repository documentation."
        if fence_count:
            summary += f" It contains {fence_count} fenced code block{'s' if fence_count != 1 else ''}."
        confidence = "high"

    elif name == "package.json":
        details = _package_json_details(text)
        deps = details["deps"]
        dev_deps = details["dev_deps"]
        scripts = details["scripts"]
        purpose = "Node.js package manifest. It declares package metadata, dependencies and runnable scripts."
        label = details["name"] or "unnamed package"
        version = f" v{details['version']}" if details["version"] else ""
        dep_names = list(deps)[:5]
        summary = (
            f"Node.js manifest for “{label}”{version}. It declares {len(deps)} runtime and "
            f"{len(dev_deps)} development dependencies"
            + (f" (including {', '.join(dep_names)})" if dep_names else "")
            + "."
        )
        if scripts:
            summary += f" Scripts: {', '.join(list(scripts)[:6])}."
        for dep in deps:
            imports.append({"module": dep, "kind": "dependency", "line": None})
        for target in details["related"]:
            if target in all_paths and target not in related:
                related.append(target)
        confidence = "high"

    elif name in {"requirements.txt", "requirements-dev.txt"} or name.startswith("requirements"):
        package_names = _requirement_names(text)
        purpose = "Python dependency manifest. It lists packages required to run or develop the project."
        summary = f"Python requirements file with {len(package_names)} parsed package name{'s' if len(package_names) != 1 else ''}."
        if package_names:
            summary += f" It lists {', '.join(package_names[:6])}" + (" and others." if len(package_names) > 6 else ".")
        for dep in package_names:
            imports.append({"module": dep, "kind": "dependency", "line": None})
        confidence = "high"

    elif name == "pyproject.toml":
        details = _pyproject_details(text)
        purpose = "Python project configuration. It defines build metadata, dependencies and tool settings."
        label = details["name"] or "this project"
        dep_count = len(details["deps"]) + len(details["poetry_deps"])
        summary = f"Python project manifest for “{label}” with {dep_count} declared dependenc{'ies' if dep_count != 1 else 'y'}."
        if details["requires_python"]:
            summary += f" It declares Python {details['requires_python']}."
        if details["backend"]:
            summary += f" Build backend: {details['backend']}."
        if details["scripts"]:
            summary += f" Declared scripts: {', '.join(list(details['scripts'])[:5])}."
        for dep in [*details["deps"], *details["poetry_deps"]]:
            normalized = re.split(r"[<>=!~\s;\[]", str(dep), maxsplit=1)[0]
            if normalized:
                imports.append({"module": normalized, "kind": "dependency", "line": None})
        confidence = "high"

    elif name == "setup.py":
        python_requires = re.search(r"python_requires\s*=\s*['\"]([^'\"]+)", text)
        package_name = re.search(r"name\s*=\s*['\"]([^'\"]+)", text)
        purpose = "Python packaging script. It describes package metadata and installation requirements."
        summary = "Python setup script"
        if package_name:
            summary += f" for “{package_name.group(1)}”"
        summary += "."
        if python_requires:
            summary += f" Declares Python requirement {python_requires.group(1)}."
        confidence = "high"

    elif name == "dockerfile" or name.startswith("dockerfile."):
        details = _docker_details(text)
        purpose = "Docker container recipe. It describes the base image and how the application is built and started in a container."
        summary = "Dockerfile"
        if details["from"]:
            summary += f" using base image{'s' if len(details['from']) > 1 else ''} {', '.join(details['from'])}"
        summary += "."
        if details["exposed"]:
            summary += f" Exposes {', '.join(details['exposed'])}."
        if details["commands"]:
            summary += f" Default command/entrypoint: {_clean(' '.join(details['commands']), 160)}."
        confidence = "high"

    elif name in {".env.example", ".env.sample", ".env.template"}:
        keys = _env_keys(text)
        purpose = "Environment variable template. It lists configuration keys that the application expects."
        summary = f"Environment template with {len(keys)} variable name{'s' if len(keys) != 1 else ''}."
        if keys:
            summary += f" It lists {', '.join(keys[:8])}" + (" and others." if len(keys) > 8 else ".")
        confidence = "high"

    elif name in {"docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"}:
        services = re.findall(r"^\s{2}([A-Za-z0-9_.-]+):\s*$", text, re.MULTILINE)
        purpose = "Docker Compose configuration. It describes containerised services for local development or deployment."
        summary = "Docker Compose file"
        if services:
            summary += f" defining service{'s' if len(services) != 1 else ''}: {', '.join(services[:8])}"
        summary += "."
        confidence = "high"

    elif name in {"makefile", "gnumakefile"}:
        targets = re.findall(r"^([A-Za-z0-9_.-]+)\s*:(?!=)", text, re.MULTILINE)
        targets = [t for t in targets if not t.startswith(".")]
        purpose = "Makefile with named development or build tasks."
        summary = "Makefile"
        if targets:
            summary += f" defining {len(targets)} target{'s' if len(targets) != 1 else ''}: {', '.join(targets[:10])}"
        summary += "."
        confidence = "high"

    elif name.startswith("tsconfig") and suffix == ".json":
        data = _parse_json(text) or {}
        opts = data.get("compilerOptions", {}) if isinstance(data.get("compilerOptions"), dict) else {}
        purpose = "TypeScript compiler configuration for this project."
        summary = "TypeScript configuration file."
        if opts:
            summary += f" It sets {len(opts)} compiler option{'s' if len(opts) != 1 else ''}."
            if opts.get("outDir"):
                summary += f" Output directory: {opts['outDir']}."
        confidence = "high"

    elif name.endswith((".yml", ".yaml")) and ".github/workflows/" in path.lower():
        workflow_name = re.search(r"^name:\s*(.+)$", text, re.MULTILINE)
        purpose = "GitHub Actions workflow. It defines automated CI or deployment jobs."
        summary = "GitHub Actions workflow"
        if workflow_name:
            summary += f" named “{_clean(workflow_name.group(1), 100)}”"
        job_count = len(re.findall(r"^\s{2}[A-Za-z0-9_-]+:\s*$", text, re.MULTILINE))
        if job_count:
            summary += f" with roughly {job_count} top-level job block{'s' if job_count != 1 else ''} detected"
        summary += "."
        confidence = "high"

    elif name.startswith("license") or name.startswith("licence"):
        first_line = next((line.strip() for line in text.splitlines() if line.strip()), "")
        purpose = "License file for the repository."
        summary = "License document"
        if first_line:
            summary += f" beginning with “{_clean(first_line, 120)}”"
        summary += "."
        confidence = "high"

    else:
        doc = _read_first_meaningful_comment(text)
        funcs = [s for s in symbols if s["kind"] == "function"]
        classes = [s for s in symbols if s["kind"] == "class"]
        purpose = _heuristic_purpose(path, text, is_entry_candidate)
        if language in SOURCE_LANGUAGES:
            if funcs or classes:
                summary = f"Contains {lines} line{'s' if lines != 1 else ''} of {language}."
                parts = []
                if funcs:
                    parts.append(f"{len(funcs)} function{'s' if len(funcs) != 1 else ''}")
                if classes:
                    parts.append(f"{len(classes)} class{'es' if len(classes) != 1 else ''}")
                summary += f" Detected {', '.join(parts)}"
                if imports:
                    summary += f" and {len(imports)} import{'s' if len(imports) != 1 else ''}"
                summary += "."
            else:
                summary = (
                    f"Contains {lines} line{'s' if lines != 1 else ''} of {language}; "
                    "the heuristic parser found no function or class declarations."
                )
            if doc:
                summary = f"Code comment: “{_clean(doc, 170)}” " + summary
            confidence = "medium" if symbols else "low"
        else:
            if doc:
                summary = f"The file begins with: “{_clean(doc, 180)}”."
            elif text.strip():
                summary = f"Text file with {lines} line{'s' if lines != 1 else ''}; no code symbols were parsed."
            else:
                summary = "This file is empty."
            confidence = "low" if not doc else "medium"

    if importance_reason:
        purpose = purpose + " " + importance_reason
    if is_entry_candidate:
        purpose = "Likely application entry point based on its filename or repository references. " + purpose

    return {
        "path": path,
        "file_type": file_type,
        "language": language,
        "purpose": _clean(purpose, 420),
        "summary": _clean(summary, 600),
        "important_symbols": symbols,
        "imports": imports[:40],
        "related_files": related[:20],
        "confidence": confidence,
        "line_count": lines,
        "importance_reason": importance_reason,
        "is_ai": False,
    }


def _first_paragraph(text: str) -> str:
    in_code = False
    paragraph: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        if not stripped:
            if paragraph:
                break
            continue
        if stripped.startswith(("#", "![", "[!", "<", "---", "===", "|")):
            continue
        if stripped.startswith(("-", "*", ">")) and not paragraph:
            continue
        paragraph.append(stripped)
    joined = " ".join(paragraph)
    return _first_sentence(joined, 220)


def _heuristic_purpose(path: str, content: str, is_entry_candidate: bool) -> str:
    lower = path.lower()
    name = basename(lower)
    if is_entry_candidate:
        return "Likely startup file, based on its filename or manifest references."
    if re.search(r"(^|/)(tests?|__tests__|spec)(/|$)", lower) or name.endswith(
        ("_test.py", ".test.js", ".test.ts", ".spec.js", ".spec.ts")
    ):
        return "Automated test module; it contains checks rather than application startup code."
    if re.search(r"(^|/)(routes?|routers?|controllers?|views?|endpoints?)(/|$)", lower) or re.search(
        r"@(?:app|router|bp)\.(?:route|get|post|put|patch|delete)", content
    ):
        return "Defines application routes or request handlers, based on its path or route decorators."
    if re.search(r"(^|/)(models?|schemas?|entities|database|db|migrations?)(/|$)", lower):
        return "Relates to data models, schemas or database access, based on its path."
    if re.search(r"(^|/)(services?|lib|utils?|helpers?|core)(/|$)", lower):
        return "Shared implementation module (service, library or utility), based on its folder path."
    if re.search(r"(^|/)(config|settings|constants|env)(\.|/|$)", lower):
        return "Configuration or constants module, based on its filename or path."
    if name in {"vite.config.js", "vite.config.ts", "webpack.config.js", "rollup.config.js", "next.config.js", "nuxt.config.ts"}:
        return "Build or framework configuration for the frontend toolchain."
    if name in {"manage.py", "wsgi.py", "asgi.py"}:
        return "Framework startup or deployment entry file, based on its standard filename."
    folder = posixpath.dirname(path)
    if folder:
        return f"Source module located in the “{folder}” folder."
    return "Source module located at the repository root."


def merge_ai_explanation(
    base: dict[str, Any],
    ai_item: dict[str, Any],
    *,
    content: str,
    all_paths: set[str],
) -> dict[str, Any]:
    """Merge a validated AI explanation into deterministic evidence.

    Paths must already exist and symbols must appear in the file content, so the
    merge cannot add invented files or symbols.
    """
    merged = dict(base)
    purpose = ai_item.get("purpose")
    summary = ai_item.get("summary")
    if isinstance(purpose, str) and 5 <= len(purpose.strip()) <= 420:
        merged["purpose"] = _clean(purpose, 420)
    if isinstance(summary, str) and 10 <= len(summary.strip()) <= 700:
        merged["summary"] = _clean(summary, 700)

    existing_names = {s["name"] for s in base.get("important_symbols", [])}
    ai_symbols = ai_item.get("important_symbols")
    if isinstance(ai_symbols, list):
        symbols = list(base.get("important_symbols", []))
        for raw in ai_symbols[:10]:
            name = raw.get("name") if isinstance(raw, dict) else raw
            if not isinstance(name, str):
                continue
            name = name.strip()
            if (
                name
                and name not in existing_names
                and re.search(rf"\b{re.escape(name)}\b", content)
                and len(name) <= 80
            ):
                symbols.append({"name": name, "kind": "symbol", "line": None})
                existing_names.add(name)
        merged["important_symbols"] = symbols[:16]

    ai_related = ai_item.get("related_files")
    if isinstance(ai_related, list):
        related = list(base.get("related_files", []))
        for raw in ai_related[:20]:
            if isinstance(raw, str):
                candidate = raw.strip().replace("\\", "/").lstrip("./")
                if candidate in all_paths and candidate not in related:
                    related.append(candidate)
        merged["related_files"] = related[:20]

    merged["confidence"] = "medium" if merged.get("confidence") == "low" else merged.get("confidence", "medium")
    merged["is_ai"] = True
    return merged
