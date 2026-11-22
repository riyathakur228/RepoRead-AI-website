"""Nested tree conversion and lookup tests."""

from __future__ import annotations

from services.tree_utils import (
    build_nested_tree,
    find_node,
    flatten_tree_files,
    flatten_tree_paths,
)


def sample_items():
    return [
        {"path": "src", "type": "folder"},
        {"path": "src/app.py", "type": "file", "size": 120},
        {"path": "src/utils", "type": "folder"},
        {"path": "src/utils/helpers.py", "type": "file", "size": 80},
        {"path": "README.md", "type": "file", "size": 40},
        {"path": "package.json", "type": "file", "size": 60},
    ]


def test_build_nested_tree_orders_folders_before_files_and_counts_entries():
    result = build_nested_tree("owner", "demo", sample_items())
    tree = result["tree"]

    assert tree["name"] == "demo"
    assert tree["path"] == ""
    assert tree["type"] == "folder"
    assert [child["name"] for child in tree["children"]] == ["src", "package.json", "README.md"]
    assert result["file_count"] == 4
    assert result["folder_count"] == 2
    assert result["truncated"] is False

    src = find_node(tree, "src")
    assert src is not None
    assert [child["name"] for child in src["children"]] == ["utils", "app.py"]

    utils = find_node(tree, "src/utils")
    assert utils is not None
    assert utils["children"][0]["path"] == "src/utils/helpers.py"


def test_flatten_tree_paths_and_files():
    tree = build_nested_tree("owner", "demo", sample_items())["tree"]
    files = flatten_tree_files(tree)
    paths = flatten_tree_paths(tree)

    assert {item["path"] for item in files} == {
        "src/app.py",
        "src/utils/helpers.py",
        "README.md",
        "package.json",
    }
    assert "src" not in paths
    assert "src/utils" not in paths


def test_build_nested_tree_honours_max_entries():
    result = build_nested_tree("owner", "demo", sample_items(), max_entries=2)
    assert result["truncated"] is True
    assert len(flatten_tree_files(result["tree"])) <= 2


def test_find_node_returns_none_for_missing_paths():
    tree = build_nested_tree("owner", "demo", sample_items())["tree"]
    assert find_node(tree, "") is tree
    assert find_node(tree, "missing") is None
    assert find_node(tree, "README.md/nested") is None
