"""Helpers for turning GitHub's flat tree response into a nested tree."""

from __future__ import annotations

from typing import Any, Iterable


def build_nested_tree(
    owner: str,
    repo_name: str,
    items: Iterable[dict[str, Any]],
    max_entries: int = 8000,
) -> dict[str, Any]:
    """Build a sorted nested tree and return some lightweight statistics.

    GitHub returns a flat list from the recursive tree endpoint. The frontend
    renders children lazily, but a nested structure is easier to search and to
    keep in SQLite.
    """
    item_list = [item for item in items if item.get("path")]
    total_files = sum(1 for item in item_list if item.get("type") == "file")
    total_folders = sum(1 for item in item_list if item.get("type") == "folder")

    root: dict[str, Any] = {
        "name": repo_name,
        "path": "",
        "type": "folder",
        "owner": owner,
        "children": [],
    }
    folders: dict[str, dict[str, Any]] = {"": root}

    def ensure_folder(path: str) -> dict[str, Any]:
        if path in folders:
            return folders[path]
        parent_path, _, name = path.rpartition("/")
        parent = ensure_folder(parent_path)
        node = {"name": name, "path": path, "type": "folder", "children": []}
        parent["children"].append(node)
        folders[path] = node
        return node

    included = 0
    for item in item_list:
        if included >= max_entries:
            break
        path = str(item["path"]).strip("/")
        if not path:
            continue
        parent_path, _, name = path.rpartition("/")
        if not name:
            continue
        if item.get("type") == "folder":
            ensure_folder(path)
            included += 1
        else:
            parent = ensure_folder(parent_path)
            parent["children"].append(
                {
                    "name": name,
                    "path": path,
                    "type": "file",
                    "size": int(item.get("size") or 0),
                }
            )
            included += 1

    _sort_tree(root)

    return {
        "tree": root,
        "file_count": total_files,
        "folder_count": max(0, total_folders),
        "returned_file_count": sum(1 for item in item_list[:max_entries] if item.get("type") == "file"),
        "truncated": len(item_list) > max_entries,
    }


def _sort_tree(node: dict[str, Any]) -> None:
    children = node.get("children")
    if not children:
        return
    children.sort(key=lambda child: (0 if child.get("type") == "folder" else 1, child.get("name", "").lower()))
    for child in children:
        if child.get("type") == "folder":
            _sort_tree(child)


def flatten_tree_files(node: dict[str, Any]) -> list[dict[str, Any]]:
    files: list[dict[str, Any]] = []

    def walk(current: dict[str, Any]) -> None:
        for child in current.get("children", []):
            if child.get("type") == "file":
                files.append(child)
            elif child.get("type") == "folder":
                walk(child)

    walk(node)
    return files


def flatten_tree_paths(node: dict[str, Any]) -> set[str]:
    return {item["path"] for item in flatten_tree_files(node)}


def find_node(tree: dict[str, Any], path: str) -> dict[str, Any] | None:
    """Find a folder node by path (used for folder-level summaries)."""
    if path == "":
        return tree
    current = tree
    for part in path.split("/"):
        if current.get("type") != "folder":
            return None
        current = next(
            (child for child in current.get("children", []) if child.get("name") == part),
            None,
        )
        if current is None:
            return None
    return current
