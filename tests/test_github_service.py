"""GitHub URL and path validation tests."""

from __future__ import annotations

import pytest

from services.github_service import (
    GitHubServiceError,
    is_binary_path,
    parse_github_url,
    validate_repo_path,
)


@pytest.mark.parametrize(
    ("url", "owner", "repo", "branch"),
    [
        ("https://github.com/expressjs/express", "expressjs", "express", None),
        ("https://www.github.com/pallets/flask/", "pallets", "flask", None),
        ("https://github.com/sindresorhus/got.git", "sindresorhus", "got", None),
        ("https://github.com/owner/repo/tree/main", "owner", "repo", "main"),
        (
            "https://github.com/owner/repo/tree/feature/nested-branch",
            "owner",
            "repo",
            "feature/nested-branch",
        ),
        ("https://github.com/a/b", "a", "b", None),
    ],
)
def test_parse_github_url_accepts_public_repository_urls(url, owner, repo, branch):
    parsed = parse_github_url(url)
    assert parsed.owner == owner
    assert parsed.repo == repo
    assert parsed.branch == branch
    assert parsed.canonical_url == f"https://github.com/{owner}/{repo}"


@pytest.mark.parametrize(
    "url",
    [
        "",
        "not a url",
        "http://github.com/owner/repo",
        "git://github.com/owner/repo",
        "ftp://github.com/owner/repo",
        "https://gitlab.com/owner/repo",
        "https://github.com.evil.example/owner/repo",
        "https://user:pass@github.com/owner/repo",
        "https://github.com:8443/owner/repo",
        "https://github.com/owner",
        "https://github.com/owner/repo/issues/1",
        "https://github.com/owner/repo/blob/main/file.py",
        "https://github.com/settings/profile",
        "https://github.com/owner/..",
        "https://github.com/owner/repo/tree/",
        "https://github.com/owner/repo/tree/main/../secret",
        "https://github.com/owner/repo?tab=readme",
    ],
)
def test_parse_github_url_rejects_unsafe_or_non_repository_urls(url):
    with pytest.raises(GitHubServiceError) as excinfo:
        parse_github_url(url)
    assert excinfo.value.code == "invalid_repo_url"
    assert excinfo.value.status == 400


def test_parse_github_url_rejects_control_characters():
    with pytest.raises(GitHubServiceError):
        parse_github_url("https://github.com/owner/repo\nhttps://evil.example")


@pytest.mark.parametrize(
    "path",
    ["README.md", "src/app.py", "docs/getting-started.md", "a/b/c.txt"],
)
def test_validate_repo_path_accepts_relative_paths(path):
    assert validate_repo_path(path) == path


@pytest.mark.parametrize(
    "path",
    ["", "/etc/passwd", "src/../secret", "../secret", "src//app.py", "src/./app.py", "a\\b/..\\c"],
)
def test_validate_repo_path_rejects_traversal(path):
    with pytest.raises(GitHubServiceError) as excinfo:
        validate_repo_path(path)
    assert excinfo.value.code == "invalid_path"


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("logo.png", True),
        ("dist/app.zip", True),
        ("src/app.py", False),
        ("README.md", False),
        ("image.SVG", False),
    ],
)
def test_is_binary_path(path, expected):
    assert is_binary_path(path) is expected
