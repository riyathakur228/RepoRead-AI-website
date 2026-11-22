"""Tests that root manifests win over examples and test fixtures."""

from __future__ import annotations

import json

from services.importance import _reference_candidates
from services.setup_generator import UNKNOWN, generate_setup_guide


def test_setup_guide_prefers_root_pyproject_and_lockfile_over_examples():
    files = [
        {"path": "examples/celery/pyproject.toml"},
        {"path": "examples/celery/requirements.txt"},
        {"path": "pyproject.toml"},
        {"path": "uv.lock"},
        {"path": "README.md"},
        {"path": "src/app.py"},
    ]
    contents = {
        "examples/celery/pyproject.toml": '[project]\nname = "celery-example"\nrequires-python = ">=3.6"\n',
        "examples/celery/requirements.txt": "celery==5.0\n",
        "pyproject.toml": '[project]\nname = "demo"\nrequires-python = ">=3.9"\n',
        "uv.lock": "",
        "README.md": "# Demo\n\n```bash\nflask run\n```\n",
    }
    guide = generate_setup_guide(
        {"full_name": "owner/demo", "default_branch": "main"},
        files,
        contents,
        "README.md",
        [{"path": "src/app.py", "is_likely_entry_point": True}],
    )
    steps = {step["kind"]: step for step in guide["steps"]}
    install_commands = [item["command"] for item in steps["install"]["commands"]]

    assert "uv sync" in install_commands
    assert all("examples/celery" not in command for command in install_commands)
    facts = " ".join(fact["text"] for fact in steps["prerequisites"]["facts"])
    assert ">=3.9" in facts
    assert ">=3.6" not in facts
    assert steps["prerequisites"]["sources"] == ["pyproject.toml"]


def test_setup_guide_does_not_invent_environment_variables_from_prose():
    files = [{"path": "README.md"}, {"path": "pyproject.toml"}]
    contents = {
        "README.md": (
            "# Demo\n\n"
            "This is a WSGI application and CTRL is mentioned in prose.\n\n"
            "```bash\n"
            "export FLASK_APP=app.py\n"
            "flask run\n"
            "```\n"
        ),
        "pyproject.toml": '[project]\nname = "demo"\n',
    }
    guide = generate_setup_guide(
        {"full_name": "owner/demo", "default_branch": "main"},
        files,
        contents,
        "README.md",
        [],
    )
    names = [item["name"] for item in guide["environment_variables"]]

    assert names == ["FLASK_APP"]
    assert "CTRL" not in names
    assert "WSGI" not in names


def test_setup_guide_marks_environment_unknown_without_explicit_evidence():
    files = [{"path": "README.md"}, {"path": "requirements.txt"}]
    contents = {
        "README.md": "# Demo\n\nThis library talks to an HTTPS API and uses WSGI.\n",
        "requirements.txt": "flask\n",
    }
    guide = generate_setup_guide(
        {"full_name": "owner/demo", "default_branch": "main"},
        files,
        contents,
        "README.md",
        [],
    )
    steps = {step["kind"]: step for step in guide["steps"]}

    assert guide["environment_variables"] == []
    assert steps["environment"]["unknown"] is True
    assert steps["environment"]["commands"][0]["command"] == UNKNOWN


def test_manifest_references_use_root_manifest_not_nested_examples():
    files = [
        {"path": "examples/pyproject.toml"},
        {"path": "pyproject.toml"},
        {"path": "src/app.py"},
        {"path": "examples/worker.py"},
    ]
    contents = {
        "examples/pyproject.toml": '[project.scripts]\nworker = "examples.worker:main"\n',
        "pyproject.toml": '[project.scripts]\ndemo = "src.app:main"\n',
    }
    references = _reference_candidates(files, contents, None)

    assert "src/app.py" in references
    assert "examples/worker.py" not in references
    assert any("pyproject.toml" in item for item in references["src/app.py"])


def test_fallback_flow_sources_prefer_real_package_code_over_tests():
    from services.repository_analyzer import _fallback_flow_files

    files = [
        {"path": "src/pkg/__init__.py", "size": 20},
        {"path": "src/pkg/core.py", "size": 20},
        {"path": "tests/test_core.py", "size": 20},
        {"path": "examples/demo.py", "size": 20},
        {"path": "README.md", "size": 20},
    ]
    paths = _fallback_flow_files(files, [], max_file_bytes=1000, limit=2)

    assert paths == ["src/pkg/__init__.py", "src/pkg/core.py"]
