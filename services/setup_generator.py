"""Evidence-based local setup guide generation.

Every command is either:
  * documented in repository documentation (README/docs), or
  * explicitly labelled as derived from an existing manifest.

Missing information is shown as [UNKNOWN — Not found in repository documentation].
RepoRead AI never executes any command.
"""

from __future__ import annotations

import json
import posixpath
import re
import tomllib
from typing import Any

UNKNOWN = "[UNKNOWN — Not found in repository documentation]"

INSTALL_PATTERNS = (
    "pip install", "pip3 install", "python -m pip install", "poetry install", "poetry add",
    "pipenv install", "conda env create", "conda install", "npm install", "npm i ", "npm ci",
    "yarn install", "yarn add", "pnpm install", "pnpm add", "bun install", "go mod download",
    "go get", "cargo build", "bundle install", "composer install", "mvn install",
    "gradle build", "./gradlew build", "dotnet restore", "uv sync", "uv pip install",
)
RUN_PATTERNS = (
    "npm start", "npm run ", "yarn dev", "yarn start", "yarn run ", "pnpm dev", "pnpm start",
    "pnpm run ", "bun run ", "node ", "python ", "python3 ", "flask run", "uvicorn ",
    "gunicorn ", "poetry run ", "pipenv run ", "go run ", "cargo run ", "docker compose up",
    "docker-compose up", "docker run", "bundle exec ", "rails server", "rails s",
    "php artisan serve", "streamlit run ", "jupyter ", "make ", "dotnet run", "deno run ",
)
TEST_PATTERNS = (
    "pytest", "python -m pytest", "npm test", "npm run test", "yarn test", "pnpm test",
    "go test", "cargo test", "mvn test", "gradle test", "./gradlew test", "bundle exec rspec",
    "rspec", "phpunit", "dotnet test", "tox", "nox",
)
ENV_PATTERNS = ("export ", "cp .env", "copy .env", "cp env", "source .env", "set ")

NON_COMMAND_PREFIXES = (
    "{", "}", "[", "]", "<", "(", ")", "#", "//", "/*", "*", "→", "✔", "✓", "•",
    "added ", "successfully", "requirement already", "npm warn", "npm err", "collecting ",
    "downloading ", "installing ", "building ", "compiling ", "running on", "server ",
    "listening ", "ready in", "found 0", "vite v", "warning:", "error:", "note:",
)


def _norm_command(line: str) -> str:
    line = line.strip()
    line = re.sub(r"^(?:\$|>|PS>|C:\\>|#)\s*", "", line)
    line = re.sub(r"\s+#\s.*$", "", line)
    return line.strip()


def _category(command: str) -> str:
    lowered = command.lower().strip()
    if lowered.startswith(("cp .env", "copy .env", "cp env")):
        return "env"
    if any(lowered.startswith(p) or f" {p}" in f" {lowered}" for p in INSTALL_PATTERNS):
        return "install"
    if any(lowered.startswith(p) or f" {p}" in f" {lowered}" for p in TEST_PATTERNS):
        return "test"
    if any(lowered.startswith(p) or f" {p}" in f" {lowered}" for p in RUN_PATTERNS):
        return "run"
    if lowered.startswith(ENV_PATTERNS):
        return "env"
    return "other"


def _looks_like_command(line: str) -> bool:
    lowered = line.lower()
    if not line or len(line) > 500 or lowered.startswith(NON_COMMAND_PREFIXES):
        return False
    if re.match(r"^(?:https?://|www\.)", lowered):
        return False
    if line.endswith(":") and " " not in line:
        return False
    if re.match(r"^[A-Z][A-Za-z ]{2,40}$", line):
        return False
    return True


def _heading_before(text: str, position: int) -> str:
    headings = re.findall(r"(?m)^#{1,6}\s+(.+?)\s*$", text[:position])
    return headings[-1].strip() if headings else ""


def extract_readme_commands(readme_text: str, readme_path: str = "README.md") -> list[dict[str, Any]]:
    """Extract shell commands from fenced/indented code blocks in documentation."""
    if not readme_text:
        return []
    results: list[dict[str, Any]] = []
    seen: set[str] = set()

    blocks: list[tuple[int, str, str]] = []
    for match in re.finditer(r"```([^\n`]*)\n(.*?)```", readme_text, re.DOTALL):
        blocks.append((match.start(), match.group(1).strip().lower(), match.group(2)))
    for match in re.finditer(r"(?m)^( {4,}|\t)(.+)$", readme_text):
        blocks.append((match.start(), "", match.group(2)))

    for position, language, body in blocks:
        heading = _heading_before(readme_text, position)
        lines = body.splitlines()
        index = 0
        while index < len(lines):
            raw = _norm_command(lines[index])
            index += 1
            if not _looks_like_command(raw):
                continue
            # Join simple line continuations.
            while raw.endswith("\\") and index < len(lines):
                raw = raw[:-1].rstrip() + " " + _norm_command(lines[index])
                index += 1
            command = raw.strip()
            category = _category(command)
            if category == "other":
                continue
            if command.lower().startswith(("git clone", "cd ")):
                continue
            key = command.lower()
            if key in seen:
                continue
            seen.add(key)
            results.append(
                {
                    "command": command,
                    "category": category,
                    "source": readme_path,
                    "documented": True,
                    "derived": False,
                    "heading": heading,
                    "language": language,
                }
            )

    return results


def _read(path: str, contents: dict[str, str]) -> str:
    value = contents.get(path)
    return value if isinstance(value, str) else ""


def _path_rank(path: str) -> tuple[int, str]:
    """Prefer root-level manifests over similar files in examples/tests."""
    return (path.count("/"), path.lower())


def _find_file(files: list[dict[str, Any]], *names: str) -> str | None:
    wanted = {name.lower() for name in names}
    matches = [
        item["path"] for item in files if posixpath.basename(item["path"]).lower() in wanted
    ]
    return sorted(matches, key=_path_rank)[0] if matches else None


def _find_files(files: list[dict[str, Any]], *names: str) -> list[str]:
    wanted = {name.lower() for name in names}
    matches = [
        item["path"] for item in files if posixpath.basename(item["path"]).lower() in wanted
    ]
    return sorted(matches, key=_path_rank)


README_ENV_RE = re.compile(
    r"(?m)^\s*(?:export\s+|set\s+)?([A-Z][A-Z0-9_]{1,})\s*="
)


def _readme_env_names(readme_text: str) -> list[str]:
    """Only treat explicit VAR= assignments in documentation as environment names.

    Upper-case prose tokens such as "WSGI" or "CTRL" are not configuration keys.
    """
    names: list[str] = []
    for match in README_ENV_RE.finditer(readme_text or ""):
        name = match.group(1)
        if name not in names:
            names.append(name)
    return names[:15]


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


def _env_keys(text: str) -> list[str]:
    keys = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key = line.split("=", 1)[0].strip()
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", key):
            keys.append(key)
    return keys


def _package_manager(files: list[dict[str, Any]], package_json: dict[str, Any]) -> tuple[str, str]:
    declared = str(package_json.get("packageManager") or "").lower()
    names = {posixpath.basename(item["path"]).lower() for item in files}
    if declared.startswith("pnpm") or "pnpm-lock.yaml" in names:
        return "pnpm", "pnpm-lock.yaml"
    if declared.startswith("yarn") or "yarn.lock" in names:
        return "yarn", "yarn.lock"
    if declared.startswith("bun") or "bun.lockb" in names:
        return "bun", "bun.lockb"
    if "package-lock.json" in names:
        return "npm", "package-lock.json"
    return "npm", "package.json"


def _command(command: str, source: str, *, documented: bool, note: str = "") -> dict[str, Any]:
    return {
        "command": command,
        "source": source,
        "documented": documented,
        "derived": not documented,
        "note": note,
    }


def _fact(text: str, source: str, *, unknown: bool = False) -> dict[str, Any]:
    return {"text": text, "source": source, "unknown": unknown}


def _detect_runtime_facts(files: list[dict[str, Any]], contents: dict[str, str]) -> list[dict[str, Any]]:
    facts: list[dict[str, Any]] = []
    names = {posixpath.basename(item["path"]).lower(): item["path"] for item in files}

    package_json_path = _find_file(files, "package.json")
    if package_json_path:
        data = _parse_json(_read(package_json_path, contents))
        engines = data.get("engines") if isinstance(data.get("engines"), dict) else {}
        node = engines.get("node")
        if node:
            facts.append(_fact(f"Node.js {node}", package_json_path))
        else:
            version_file = names.get(".nvmrc") or names.get(".node-version")
            if version_file:
                version = _read(version_file, contents).strip().splitlines()
                facts.append(
                    _fact(
                        f"Node.js {version[0] if version else '(version file present)'}",
                        version_file,
                    )
                )
            else:
                facts.append(
                    _fact(
                        "Node.js is required (a package.json is present); no Node version is declared.",
                        package_json_path,
                    )
                )
        manager, manager_source = _package_manager(files, data)
        facts.append(_fact(f"Package manager: {manager} (from {manager_source})", manager_source))

    pyproject_path = _find_file(files, "pyproject.toml")
    setup_path = _find_file(files, "setup.py")
    python_declared = False
    if pyproject_path:
        data = _parse_toml(_read(pyproject_path, contents))
        project = data.get("project", {}) if isinstance(data.get("project"), dict) else {}
        poetry = data.get("tool", {}).get("poetry", {}) if isinstance(data.get("tool"), dict) else {}
        requires = project.get("requires-python") or poetry.get("python")
        if requires:
            facts.append(_fact(f"Python {requires}", pyproject_path))
            python_declared = True
    if not python_declared and setup_path:
        match = re.search(r"python_requires\s*=\s*['\"]([^'\"]+)", _read(setup_path, contents))
        if match:
            facts.append(_fact(f"Python {match.group(1)}", setup_path))
            python_declared = True
    if not python_declared:
        for version_name in (".python-version", "runtime.txt"):
            version_path = names.get(version_name)
            if version_path:
                value = _read(version_path, contents).strip().splitlines()
                if value:
                    label = value[0] if version_name == ".python-version" else value[-1]
                    facts.append(_fact(f"Python {label}", version_path))
                    python_declared = True
                    break
    if not python_declared and (
        _find_file(files, "requirements.txt", "requirements-dev.txt", "pipfile", "setup.py", "setup.cfg")
        or pyproject_path
    ):
        source = pyproject_path or setup_path or _find_file(files, "requirements.txt", "pipfile") or "repository"
        facts.append(_fact("Python is required (Python project files are present); no version is declared.", source))

    go_mod = _find_file(files, "go.mod")
    if go_mod:
        match = re.search(r"^go\s+([0-9.]+)", _read(go_mod, contents), re.MULTILINE)
        facts.append(_fact(f"Go{f' {match.group(1)}' if match else ''}", go_mod))

    cargo = _find_file(files, "cargo.toml")
    if cargo:
        facts.append(_fact("Rust toolchain (Cargo project)", cargo))

    pom = _find_file(files, "pom.xml")
    gradle = _find_file(files, "build.gradle", "build.gradle.kts")
    if pom or gradle:
        source = pom or gradle or "repository"
        java_version = re.search(r"<java.version>([^<]+)</java.version>", _read(pom, contents)) if pom else None
        facts.append(_fact(f"Java{f' {java_version.group(1)}' if java_version else ''}", source))

    gemfile = _find_file(files, "gemfile")
    if gemfile:
        ruby_version = re.search(r"^ruby\s+['\"]([^'\"]+)", _read(gemfile, contents), re.MULTILINE)
        facts.append(_fact(f"Ruby{f' {ruby_version.group(1)}' if ruby_version else ''}", gemfile))

    dockerfile = _find_file(files, "dockerfile")
    if dockerfile:
        facts.append(
            _fact(
                "Docker is available as an option: a Dockerfile is present. Check the setup command sources below.",
                dockerfile,
            )
        )

    if not facts:
        facts.append(_fact(UNKNOWN + " No runtime, language manifest or Dockerfile was detected.", "repository tree", unknown=True))
    return facts


def _documented(commands: list[dict[str, Any]], category: str) -> list[dict[str, Any]]:
    return [c for c in commands if c["category"] == category]


def _commands_for_step(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        _command(
            item["command"],
            item["source"],
            documented=bool(item.get("documented")),
            note=("Documented in repository documentation." if item.get("documented") else "Derived from repository evidence; not explicitly documented."),
        )
        for item in items
    ]


def generate_setup_guide(
    meta: dict[str, Any],
    files: list[dict[str, Any]],
    contents: dict[str, str],
    readme_path: str | None,
    important_files: list[dict[str, Any]],
) -> dict[str, Any]:
    readme_text = _read(readme_path, contents) if readme_path else ""
    documented_commands = extract_readme_commands(readme_text, readme_path or "README.md")
    steps: list[dict[str, Any]] = []
    unknowns: list[dict[str, Any]] = []
    notes: list[str] = []
    sources: list[str] = []

    names = {posixpath.basename(item["path"]).lower() for item in files}
    package_json_path = _find_file(files, "package.json")
    package_json = _parse_json(_read(package_json_path, contents)) if package_json_path else {}
    scripts = package_json.get("scripts") if isinstance(package_json.get("scripts"), dict) else {}
    manager, manager_source = _package_manager(files, package_json) if package_json_path else ("npm", "package.json")

    runtime_facts = _detect_runtime_facts(files, contents)
    steps.append(
        {
            "order": 1,
            "title": "Required prerequisites",
            "kind": "prerequisites",
            "description": "Runtime and tool information found in repository files. Version details are only shown when declared.",
            "facts": runtime_facts,
            "commands": [],
            "notes": [],
            "sources": sorted({fact["source"] for fact in runtime_facts if fact["source"] != "repository tree"}),
            "unknown": any(fact.get("unknown") for fact in runtime_facts),
        }
    )
    if not readme_path:
        notes.append("No README file was found. Setup steps rely on manifests and configuration files, and missing details are flagged.")
        unknowns.append({"step": "documentation", "message": "README.md was not found in the repository.", "source": None})

    # ------------------------------------------------------------------ install
    install_commands: list[dict[str, Any]] = []
    doc_install = _documented(documented_commands, "install")
    install_commands.extend(_commands_for_step(doc_install))
    install_sources = {c["source"] for c in doc_install}

    if package_json_path and not any(
        c["command"].lower().startswith(("npm ", "yarn ", "pnpm ", "bun ")) for c in install_commands
    ):
        if manager == "npm" and manager_source == "package-lock.json":
            command = "npm ci"
        elif manager == "yarn" and manager_source == "yarn.lock":
            command = "yarn install"
        elif manager == "pnpm":
            command = "pnpm install"
        elif manager == "bun":
            command = "bun install"
        else:
            command = "npm install"
        install_commands.append(
            _command(
                command,
                package_json_path,
                documented=False,
                note=f"Derived from {package_json_path} and {manager_source}; not documented in README.",
            )
        )
        install_sources.add(manager_source)

    pyproject_path = _find_file(files, "pyproject.toml")
    poetry_lock = _find_file(files, "poetry.lock")
    uv_lock = _find_file(files, "uv.lock")
    python_manifest = _find_file(files, "requirements.txt", "requirements-dev.txt")
    if (
        python_manifest
        and (not pyproject_path or python_manifest.count("/") < pyproject_path.count("/"))
        and not any("pip install -r" in c["command"].lower() for c in install_commands)
    ):
        install_commands.append(
            _command(
                f"pip install -r {python_manifest}",
                python_manifest,
                documented=False,
                note=f"Derived from {python_manifest}; not documented in README.",
            )
        )
        install_sources.add(python_manifest)

    if pyproject_path and not any(
        c["command"].lower().startswith(("poetry install", "poetry add", "uv sync", "pip install", "pipenv install"))
        for c in install_commands
    ):
        if poetry_lock:
            command, source = "poetry install", poetry_lock
            note = f"Derived from {poetry_lock} and {pyproject_path}."
        elif uv_lock:
            command, source = "uv sync", uv_lock
            note = f"Derived from {uv_lock} and {pyproject_path}."
        else:
            command, source = "pip install -e .", pyproject_path
            note = f"Derived from {pyproject_path}; not documented in README. Verify the intended development install command."
        install_commands.append(_command(command, source, documented=False, note=note))
        install_sources.add(source)

    if _find_file(files, "pipfile") and not any("pipenv install" in c["command"].lower() for c in install_commands):
        source = _find_file(files, "pipfile") or "Pipfile"
        install_commands.append(_command("pipenv install", source, documented=False, note=f"Derived from {source}."))
        install_sources.add(source)
    if _find_file(files, "environment.yml", "environment.yaml") and not any("conda env create" in c["command"].lower() for c in install_commands):
        source = _find_file(files, "environment.yml", "environment.yaml") or "environment.yml"
        install_commands.append(
            _command(f"conda env create -f {source}", source, documented=False, note=f"Derived from {source}.")
        )
        install_sources.add(source)
    if _find_file(files, "go.mod") and not any("go mod" in c["command"].lower() for c in install_commands):
        source = _find_file(files, "go.mod") or "go.mod"
        install_commands.append(_command("go mod download", source, documented=False, note=f"Derived from {source}."))
        install_sources.add(source)
    if _find_file(files, "cargo.toml") and not any("cargo build" in c["command"].lower() for c in install_commands):
        source = _find_file(files, "cargo.toml") or "Cargo.toml"
        install_commands.append(_command("cargo build", source, documented=False, note=f"Derived from {source}."))
        install_sources.add(source)
    if _find_file(files, "gemfile") and not any("bundle install" in c["command"].lower() for c in install_commands):
        source = _find_file(files, "gemfile") or "Gemfile"
        install_commands.append(_command("bundle install", source, documented=False, note=f"Derived from {source}."))
        install_sources.add(source)
    if _find_file(files, "composer.json") and not any("composer install" in c["command"].lower() for c in install_commands):
        source = _find_file(files, "composer.json") or "composer.json"
        install_commands.append(_command("composer install", source, documented=False, note=f"Derived from {source}."))
        install_sources.add(source)

    if not install_commands:
        install_commands.append(_command(UNKNOWN, "repository tree", documented=False, note="No dependency manifest or documented install command was found."))
        unknowns.append({"step": "install", "message": "No dependency installation command could be established from README or manifests.", "source": None})
    install_unknown = any(c["command"] == UNKNOWN for c in install_commands)
    steps.append(
        {
            "order": 2,
            "title": "Install dependencies",
            "kind": "install",
            "description": "Commands are copied from documentation or explicitly derived from an existing manifest. RepoRead AI never runs them.",
            "facts": [],
            "commands": install_commands,
            "notes": [],
            "sources": sorted(install_sources),
            "unknown": install_unknown,
        }
    )
    for source in install_sources:
        if source and source not in sources:
            sources.append(source)

    # -------------------------------------------------------------- environment
    env_files = _find_files(
        files, ".env.example", ".env.sample", ".env.template", "env.example", "env.sample",
        ".env.local.example", "config.example.py",
    )
    env_keys: list[str] = []
    env_commands: list[dict[str, Any]] = []
    env_sources: list[str] = []
    doc_env = _documented(documented_commands, "env")
    env_commands.extend(_commands_for_step(doc_env))
    env_sources.extend(c["source"] for c in doc_env)
    for env_path in env_files[:2]:
        keys = _env_keys(_read(env_path, contents))
        env_keys.extend(key for key in keys if key not in env_keys)
        env_sources.append(env_path)
        if not any("cp ." in c["command"].lower() or "copy ." in c["command"].lower() for c in env_commands):
            env_commands.append(
                _command(
                    f"cp {env_path} .env",
                    env_path,
                    documented=False,
                    note="Windows PowerShell equivalent: Copy-Item " + env_path + " .env. Values in the template are placeholders.",
                )
            )
    if not env_commands or not env_keys:
        # README may document variables with explicit VAR= assignments but no template file.
        readme_vars = _readme_env_names(readme_text)
        if readme_vars:
            env_keys = readme_vars
            if readme_path and readme_path not in env_sources:
                env_sources.append(readme_path)
    if not env_commands and not env_keys:
        env_commands.append(_command(UNKNOWN, "repository tree", documented=False, note="No .env template or documented environment configuration was found. The project may not require environment variables."))
        unknowns.append({"step": "environment", "message": "No environment template or documented environment variables were found.", "source": None})
    env_unknown = any(c["command"] == UNKNOWN for c in env_commands) and not env_keys
    steps.append(
        {
            "order": 3,
            "title": "Configure environment",
            "kind": "environment",
            "description": "Environment variable names are listed only when an example file or documentation provides them. Values are never inferred.",
            "facts": [],
            "commands": env_commands,
            "notes": [],
            "sources": sorted(set(env_sources)),
            "unknown": env_unknown,
        }
    )
    for source in env_sources:
        if source and source not in sources:
            sources.append(source)

    # ---------------------------------------------------------------------- run
    run_commands: list[dict[str, Any]] = []
    run_sources: list[str] = []
    doc_run = _documented(documented_commands, "run")
    run_commands.extend(_commands_for_step(doc_run))
    run_sources.extend(c["source"] for c in doc_run)

    if package_json_path and scripts and not run_commands:
        run_scripts = [
            name for name in ("start", "dev", "serve", "develop", "preview")
            if isinstance(scripts.get(name), str) and scripts.get(name).strip()
        ]
        for name in run_scripts[:2]:
            if manager == "yarn":
                command = f"yarn {name}"
            elif manager == "pnpm":
                command = f"pnpm {name}"
            elif manager == "bun":
                command = f"bun run {name}"
            else:
                command = f"npm run {name}"
            run_commands.append(
                _command(
                    command,
                    package_json_path,
                    documented=False,
                    note=f"Derived from the “{name}” script in package.json; not explicitly documented in README.",
                )
            )
            run_sources.append(package_json_path)

    entry_points = [
        item["path"] for item in important_files
        if item.get("is_likely_entry_point")
    ]
    if not run_commands:
        if entry_points:
            run_commands.append(
                _command(
                    UNKNOWN,
                    "repository tree",
                    documented=False,
                    note="Entry-point candidates were detected, but no run command was documented: " + ", ".join(entry_points[:5]),
                )
            )
        else:
            run_commands.append(
                _command(
                    UNKNOWN,
                    "repository tree",
                    documented=False,
                    note="No documented run command and no package.json start/dev script were found.",
                )
            )
        unknowns.append({"step": "run", "message": "No local execution command could be verified from documentation or manifests.", "source": None})
    run_unknown = any(c["command"] == UNKNOWN for c in run_commands)
    steps.append(
        {
            "order": 4,
            "title": "Run locally",
            "kind": "run",
            "description": "Startup commands are shown exactly as documented, or derived from an existing package script. They are never executed by RepoRead AI.",
            "facts": [],
            "commands": run_commands,
            "notes": ([f"Detected entry-point candidate(s): {', '.join(entry_points[:8])}."] if entry_points else []),
            "sources": sorted(set(run_sources)),
            "unknown": run_unknown,
        }
    )
    for source in run_sources:
        if source and source not in sources:
            sources.append(source)

    # --------------------------------------------------------------------- test
    test_commands: list[dict[str, Any]] = []
    doc_test = _documented(documented_commands, "test")
    test_commands.extend(_commands_for_step(doc_test))
    if package_json_path and not test_commands:
        test_script = scripts.get("test")
        if isinstance(test_script, str) and test_script.strip() and "no test specified" not in test_script.lower():
            prefix = "yarn test" if manager == "yarn" else "pnpm test" if manager == "pnpm" else "bun test" if manager == "bun" else "npm test"
            test_commands.append(
                _command(prefix, package_json_path, documented=False, note="Derived from the “test” script in package.json.")
            )
    if test_commands:
        steps.append(
            {
                "order": 5,
                "title": "Run checks (optional)",
                "kind": "test",
                "description": "Checks documented by the repository. These are optional and are not executed by RepoRead AI.",
                "facts": [],
                "commands": test_commands,
                "notes": [],
                "sources": sorted({c["source"] for c in test_commands}),
                "unknown": False,
            }
        )

    if dockerfile := _find_file(files, "dockerfile"):
        doc_docker = [c for c in documented_commands if "docker" in c["command"].lower()]
        if not doc_docker:
            notes.append(f"A Dockerfile is present at {dockerfile}, but no Docker run command is documented. No container command was invented.")

    notes.append("RepoRead AI only displays commands; it never executes repository code or setup scripts.")
    if not readme_text:
        notes.append("Setup instructions without a README are based on manifest evidence only and may be incomplete.")

    guide = {
        "steps": steps,
        "environment_variables": [
            {"name": key, "source": env_files[0] if env_files else (readme_path or "README.md")}
            for key in env_keys
        ],
        "entry_point_candidates": entry_points[:10],
        "unknowns": unknowns,
        "notes": notes,
        "sources": sources,
        "has_readme": bool(readme_path),
        "documented_command_count": len(documented_commands),
    }
    return guide


def render_setup_text(guide: dict[str, Any]) -> str:
    """Human-readable setup guide stored in analysis_outputs.setup_guide_text."""
    lines = ["RUN THIS PROJECT LOCALLY", "=" * 24, ""]
    for step in guide.get("steps", []):
        lines.append(f"{step['order']}. {step['title']}")
        if step.get("description"):
            lines.append(f"   {step['description']}")
        for fact in step.get("facts", []):
            lines.append(f"   - {fact['text']}")
        for command in step.get("commands", []):
            if command.get("command") == UNKNOWN:
                lines.append(f"   {UNKNOWN}")
                if command.get("note"):
                    lines.append(f"   Note: {command['note']}")
                continue
            badge = "documented" if command.get("documented") else "derived"
            lines.append(f"   $ {command['command']}    [{badge}: {command['source']}]")
            if command.get("note"):
                lines.append(f"     {command['note']}")
        for note in step.get("notes", []):
            lines.append(f"   Note: {note}")
        lines.append("")
    if guide.get("environment_variables"):
        lines.append("Environment variable names:")
        for variable in guide["environment_variables"]:
            lines.append(f"   - {variable['name']}  (from {variable['source']})")
        lines.append("")
    lines.append("Warnings and unknowns:")
    for unknown in guide.get("unknowns", []):
        lines.append(f"   - [{unknown['step']}] {unknown['message']}")
    if not guide.get("unknowns"):
        lines.append("   - No setup unknowns were recorded.")
    for note in guide.get("notes", []):
        lines.append(f"   - {note}")
    return "\n".join(lines).strip() + "\n"


def validate_ai_setup_observations(
    observations: Any,
    *,
    all_paths: set[str],
    contents: dict[str, str],
    readme_path: str | None,
) -> tuple[list[dict[str, Any]], int]:
    """Accept only AI setup commands that are literally documented or derivable.

    Returns (accepted_observations, rejected_count). This prevents the AI from
    inventing installation commands or environment variables.
    """
    if not isinstance(observations, list):
        return [], 0
    accepted: list[dict[str, Any]] = []
    rejected = 0
    for raw in observations[:12]:
        if not isinstance(raw, dict):
            rejected += 1
            continue
        command = raw.get("command")
        source = raw.get("source")
        if not isinstance(command, str) or not isinstance(source, str):
            rejected += 1
            continue
        command = _norm_command(command)
        source = source.replace("\\", "/").lstrip("./")
        if not command or len(command) > 300 or "\n" in command or source not in all_paths:
            rejected += 1
            continue
        normalized = re.sub(r"\s+", " ", command)
        # Documentation evidence must come from the cited source file itself.
        source_evidence = re.sub(r"\s+", " ", contents.get(source, ""))
        documented = normalized in source_evidence
        derived = False
        if not documented and source:
            basename = posixpath.basename(source).lower()
            lowered = command.lower()
            if basename == "package.json" and lowered.startswith(("npm ", "pnpm ", "yarn ", "bun ")):
                derived = True
            elif basename == "requirements.txt" and lowered.startswith("pip install"):
                derived = True
            elif basename == "pyproject.toml" and lowered.startswith(("pip install", "poetry install", "uv sync")):
                derived = True
            elif basename == "dockerfile" and lowered.startswith(("docker build", "docker run")):
                derived = True
        if not documented and not derived:
            rejected += 1
            continue
        accepted.append(
            {
                "step": str(raw.get("step") or "setup"),
                "command": command,
                "source": source,
                "documented": documented,
                "derived": derived,
                "note": "AI-suggested command kept after evidence validation.",
                "origin": "ai",
            }
        )
    return accepted, rejected


def merge_validated_ai_commands(
    guide: dict[str, Any], accepted: list[dict[str, Any]]
) -> int:
    """Insert evidence-validated AI commands into the matching steps."""
    if not accepted:
        return 0
    kind_map = {
        "install": "install",
        "environment": "environment",
        "env": "environment",
        "run": "run",
        "test": "test",
    }
    steps_by_kind = {step.get("kind"): step for step in guide.get("steps", [])}
    existing = {
        command.get("command", "").strip().lower()
        for step in guide.get("steps", [])
        for command in step.get("commands", [])
    }
    added = 0
    for item in accepted:
        command_text = item.get("command", "").strip()
        kind = kind_map.get(str(item.get("step", "")).lower())
        if not kind or not command_text or command_text.lower() in existing:
            continue
        step = steps_by_kind.get(kind)
        if not step:
            continue
        step.setdefault("commands", []).append(
            _command(
                command_text,
                item.get("source") or "repository",
                documented=bool(item.get("documented")),
                note=item.get("note") or "AI-suggested command kept after evidence validation.",
            )
        )
        step.setdefault("sources", [])
        if item.get("source") and item["source"] not in step["sources"]:
            step["sources"].append(item["source"])
        step["unknown"] = False
        step["commands"] = [c for c in step["commands"] if c.get("command") != UNKNOWN] or step["commands"]
        existing.add(command_text.lower())
        added += 1
    return added

