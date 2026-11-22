"""Execution-flow graph tests."""

from __future__ import annotations

from services.flow_generator import build_execution_flow, detect_startup


def python_project():
    files = [
        {"path": "main.py"},
        {"path": "app.py"},
        {"path": "utils/helpers.py"},
        {"path": "README.md"},
    ]
    contents = {
        "main.py": "import app\nfrom utils import helpers\n\nprint(app.NAME)\n",
        "app.py": "NAME = 'demo'\n",
        "utils/helpers.py": "def add(a, b):\n    return a + b\n",
        "README.md": "Run the app with:\n\n```bash\npython main.py\n```\n",
    }
    important_files = [
        {"path": "main.py", "is_likely_entry_point": True},
        {"path": "app.py", "is_likely_entry_point": False},
    ]
    documented_commands = [
        {
            "command": "python main.py",
            "category": "run",
            "source": "README.md",
            "documented": True,
        }
    ]
    return files, contents, important_files, documented_commands


def test_detect_startup_uses_documented_command_and_existing_entry_file():
    files, contents, _, documented_commands = python_project()
    startup = detect_startup(
        files=files,
        contents=contents,
        documented_commands=documented_commands,
    )

    assert startup is not None
    assert startup["entry_path"] == "main.py"
    assert startup["command"] == "python main.py"
    assert startup["documented"] is True
    assert startup["source"] == "README.md"


def test_build_execution_flow_has_import_and_inferred_startup_edges():
    files, contents, important_files, documented_commands = python_project()
    flow = build_execution_flow(
        files=files,
        contents=contents,
        important_files=important_files,
        documented_commands=documented_commands,
    )

    node_paths = {node.get("path") for node in flow["nodes"] if node.get("path")}
    assert "main.py" in node_paths
    assert "app.py" in node_paths
    assert any(node.get("kind") == "startup" for node in flow["nodes"])

    startup_edges = [edge for edge in flow["edges"] if edge["from"] == "startup"]
    assert len(startup_edges) == 1
    assert startup_edges[0]["type"] == "inferred"
    assert startup_edges[0]["label"] == "inferred start"

    import_edges = [edge for edge in flow["edges"] if edge["type"] == "import"]
    assert import_edges
    assert flow["stats"]["detected_import_edges"] == len(import_edges)
    assert flow["stats"]["inferred_edges"] == 1
    assert "not a verified runtime call graph" in flow["disclaimer"]
    assert flow["legend"]["inferred"].startswith("Dashed arrow")


def test_build_execution_flow_does_not_invent_startup_when_absent():
    files = [{"path": "module.py"}]
    contents = {"module.py": "VALUE = 1\n"}
    flow = build_execution_flow(
        files=files,
        contents=contents,
        important_files=[],
        documented_commands=[],
    )

    assert flow["startup"] is None
    assert all(edge["type"] != "inferred" for edge in flow["edges"])
    assert any("No documented run command" in note for note in flow["notes"])


def test_build_execution_flow_notes_when_no_source_files_are_parsed():
    flow = build_execution_flow(
        files=[{"path": "README.md"}],
        contents={},
        important_files=[],
        documented_commands=[],
    )

    assert flow["nodes"] == []
    assert any("No source files were parsed" in note for note in flow["notes"])
