"""GitHub REST API access for public repositories.

Only https://api.github.com is ever contacted. User-submitted URLs are parsed
into an owner/repository pair; the raw URL is never fetched directly, which
prevents server-side request forgery (SSRF).
"""

from __future__ import annotations

import base64
import binascii
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote, unquote, urlsplit

import requests

GITHUB_HOSTS = {"github.com", "www.github.com"}
OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
REPO_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")

BINARY_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".bmp", ".tif", ".tiff",
    ".pdf", ".zip", ".gz", ".tar", ".7z", ".rar", ".jar", ".war", ".class",
    ".exe", ".dll", ".so", ".dylib", ".bin", ".dat", ".pyc", ".pyo", ".o",
    ".a", ".lib", ".mp3", ".mp4", ".mov", ".avi", ".mkv", ".wav", ".ogg",
    ".woff", ".woff2", ".ttf", ".otf", ".eot", ".sqlite", ".db", ".lockb",
    ".psd", ".sketch", ".fig", ".heic", ".wasm",
}


class GitHubServiceError(Exception):
    """A user-safe error raised by the GitHub layer."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "status": self.status}


@dataclass(frozen=True)
class ParsedRepoURL:
    owner: str
    repo: str
    branch: str | None
    canonical_url: str


def _invalid(message: str = "Enter a valid public GitHub repository URL, for example https://github.com/owner/repo.") -> GitHubServiceError:
    return GitHubServiceError(400, "invalid_repo_url", message)


def parse_github_url(raw_url: str) -> ParsedRepoURL:
    """Validate a GitHub URL and extract owner, repository and optional branch.

    This deliberately rejects other hosts, credentials, ports, and non-repository
    paths. Only owner/repo values are later inserted into fixed api.github.com URLs.
    """
    if not isinstance(raw_url, str):
        raise _invalid("The repository URL must be text.")
    raw_url = raw_url.strip()
    if not raw_url or len(raw_url) > 500:
        raise _invalid()

    try:
        parsed = urlsplit(raw_url)
        port = parsed.port
    except ValueError:
        raise _invalid() from None

    if parsed.scheme.lower() != "https":
        raise _invalid("The URL must start with https://github.com/.")
    if (parsed.hostname or "").lower() not in GITHUB_HOSTS:
        raise _invalid("Only github.com repository URLs are supported.")
    if parsed.username or parsed.password or port is not None:
        raise _invalid()
    if parsed.query or parsed.fragment:
        raise _invalid("Use the repository root URL without query parameters or fragments.")
    if CONTROL_RE.search(raw_url):
        raise _invalid()

    parts = [unquote(part) for part in parsed.path.split("/") if part]
    if len(parts) < 2:
        raise _invalid()

    owner = parts[0].strip()
    repo = parts[1].strip()
    if repo.lower().endswith(".git"):
        repo = repo[:-4]
    if not OWNER_RE.match(owner) or not REPO_RE.match(repo):
        raise _invalid()
    if repo in {".", ".."} or owner.lower() in {
        "settings", "marketplace", "orgs", "users", "login", "signup", "features",
        "topics", "collections", "sponsors", "about", "pricing", "enterprise",
        "explore", "notifications", "new", "organizations", "site", "security",
    }:
        raise _invalid()

    branch: str | None = None
    if len(parts) > 2:
        # Support https://github.com/owner/repo/tree/main but reject issue/blob URLs.
        if parts[2] != "tree" or len(parts) < 4:
            raise _invalid("Use the repository root URL (optional /tree/<branch> is allowed).")
        branch = "/".join(parts[3:]).strip()
        if (
            not branch
            or len(branch) > 250
            or branch.startswith("/")
            or ".." in branch
            or CONTROL_RE.search(branch)
        ):
            raise _invalid("The branch in the URL is not valid.")

    return ParsedRepoURL(
        owner=owner,
        repo=repo,
        branch=branch,
        canonical_url=f"https://github.com/{owner}/{repo}",
    )


def validate_repo_path(path: str) -> str:
    """Validate a repository-relative file path before using the contents API."""
    if not isinstance(path, str):
        raise GitHubServiceError(400, "invalid_path", "The file path is invalid.")
    path = path.strip().replace("\\", "/")
    if not path or len(path) > 500 or path.startswith("/"):
        raise GitHubServiceError(400, "invalid_path", "The file path is invalid.")
    parts = path.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise GitHubServiceError(400, "invalid_path", "The file path is invalid.")
    if CONTROL_RE.search(path):
        raise GitHubServiceError(400, "invalid_path", "The file path is invalid.")
    return path


def is_binary_path(path: str) -> bool:
    lowered = path.lower()
    return any(lowered.endswith(ext) for ext in BINARY_EXTENSIONS)


def looks_binary(text: str) -> bool:
    return "\x00" in text


class GitHubClient:
    """Minimal client for the public GitHub REST API."""

    def __init__(self, config: dict[str, Any], branch: str | None = None) -> None:
        self.api_base = str(config.get("GITHUB_API_BASE") or "https://api.github.com").rstrip("/")
        self.token = str(config.get("GITHUB_TOKEN") or "").strip()
        self.timeout = int(config.get("GITHUB_TIMEOUT") or 20)
        self.branch = branch
        self.allow_private = bool(config.get("ALLOW_PRIVATE_REPOS", False))
        self.session = requests.Session()
        self.session.headers.update(
            {
                "Accept": "application/vnd.github+json",
                "User-Agent": "RepoRead-AI/1.0 (CSL120 student project)",
                "X-GitHub-Api-Version": "2022-11-28",
            }
        )
        if self.token:
            self.session.headers["Authorization"] = f"Bearer {self.token}"

    # ------------------------------------------------------------------ HTTP
    def _request(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        context: str = "repository",
        allow_404: bool = False,
    ) -> Any:
        url = f"{self.api_base}{path}"
        try:
            response = self.session.get(url, params=params, timeout=self.timeout)
        except requests.Timeout:
            raise GitHubServiceError(
                504, "github_timeout", "GitHub did not respond in time. Please try again."
            ) from None
        except requests.RequestException:
            raise GitHubServiceError(
                502,
                "github_unavailable",
                "Could not reach GitHub. Check your internet connection and try again.",
            ) from None

        if response.status_code == 200:
            try:
                return response.json()
            except ValueError:
                raise GitHubServiceError(
                    502, "github_bad_response", "GitHub returned an unexpected response."
                ) from None

        if allow_404 and response.status_code == 404:
            return None

        self._raise_for_status(response, context)

    def _raise_for_status(self, response: requests.Response, context: str) -> None:
        status = response.status_code
        remaining = response.headers.get("X-RateLimit-Remaining")
        if status in {403, 429} and remaining == "0":
            reset = response.headers.get("X-RateLimit-Reset")
            when = ""
            try:
                if reset:
                    reset_dt = datetime.fromtimestamp(int(reset), tz=timezone.utc)
                    when = f" The limit resets around {reset_dt.strftime('%d %b %Y, %H:%M UTC')}."
            except (TypeError, ValueError):
                when = ""
            raise GitHubServiceError(
                429,
                "github_rate_limit",
                "The GitHub API rate limit has been reached." + when
                + " Add a GITHUB_TOKEN in .env to raise the limit.",
            )
        if status == 401:
            raise GitHubServiceError(
                502,
                "github_auth",
                "GitHub rejected the configured credentials. Check GITHUB_TOKEN on the server.",
            )
        if status == 409:
            raise GitHubServiceError(
                422, "empty_repository", "This GitHub repository has no commits yet, so there is no code to analyse."
            )
        if status == 404:
            if context == "file":
                raise GitHubServiceError(404, "file_not_found", "That file was not found in the repository.")
            if context == "branch":
                raise GitHubServiceError(404, "branch_not_found", "The selected branch was not found in this repository.")
            raise GitHubServiceError(
                404,
                "repo_not_found",
                "Repository not found. It may not exist or may be private. RepoRead AI only supports public repositories.",
            )
        if status == 403:
            raise GitHubServiceError(
                403,
                "github_forbidden",
                "GitHub refused access to this repository. Private repositories are not supported.",
            )
        if status == 422:
            raise GitHubServiceError(
                422, "github_unprocessable", "GitHub could not process the request for this repository."
            )
        if status >= 500:
            raise GitHubServiceError(
                502, "github_unavailable", "GitHub is currently unavailable. Please try again shortly."
            )
        raise GitHubServiceError(
            502, "github_error", "GitHub returned an unexpected error while loading the repository."
        )

    # -------------------------------------------------------------- endpoints
    def get_repository(self, owner: str, repo: str) -> dict[str, Any]:
        data = self._request(f"/repos/{quote(owner)}/{quote(repo)}", context="repository")
        if not isinstance(data, dict):
            raise GitHubServiceError(502, "github_bad_response", "GitHub returned unexpected repository data.")
        if data.get("private") and not self.allow_private:
            raise GitHubServiceError(
                403,
                "private_repository",
                "This repository is private. RepoRead AI only analyses public repositories unless ALLOW_PRIVATE_REPOS is enabled with an authorised token.",
            )
        if data.get("size") == 0:
            raise GitHubServiceError(
                422,
                "empty_repository",
                "This GitHub repository appears to be empty. There is no file tree to analyse.",
            )
        return {
            "owner": data.get("owner", {}).get("login", owner),
            "repo_name": data.get("name", repo),
            "full_name": data.get("full_name", f"{owner}/{repo}"),
            "description": data.get("description"),
            "default_branch": data.get("default_branch") or "main",
            "private": bool(data.get("private")),
            "html_url": data.get("html_url") or f"https://github.com/{owner}/{repo}",
            "stargazers_count": data.get("stargazers_count", 0),
            "forks_count": data.get("forks_count", 0),
            "open_issues_count": data.get("open_issues_count", 0),
            "watchers_count": data.get("watchers_count", 0),
            "language": data.get("language"),
            "license": (data.get("license") or {}).get("spdx_id")
            if isinstance(data.get("license"), dict)
            else None,
            "created_at": data.get("created_at"),
            "updated_at": data.get("updated_at"),
            "pushed_at": data.get("pushed_at"),
            "topics": data.get("topics") or [],
            "archived": bool(data.get("archived")),
        }

    def get_languages(self, owner: str, repo: str) -> dict[str, int]:
        data = self._request(f"/repos/{quote(owner)}/{quote(repo)}/languages", context="repository")
        if not isinstance(data, dict):
            return {}
        return {
            str(name): int(value)
            for name, value in data.items()
            if isinstance(value, (int, float)) and value > 0
        }

    def get_tree(self, owner: str, repo: str, branch: str) -> dict[str, Any]:
        data = self._request(
            f"/repos/{quote(owner)}/{quote(repo)}/git/trees/{quote(branch, safe='')}",
            params={"recursive": "1"},
            context="branch",
        )
        if not isinstance(data, dict) or not isinstance(data.get("tree"), list):
            raise GitHubServiceError(502, "github_bad_response", "GitHub returned an unexpected file tree.")
        items = []
        for item in data["tree"]:
            if not isinstance(item, dict):
                continue
            item_type = item.get("type")
            path = item.get("path")
            if item_type not in {"blob", "tree"} or not isinstance(path, str):
                continue
            items.append(
                {
                    "path": path,
                    "type": "file" if item_type == "blob" else "folder",
                    "size": int(item.get("size") or 0) if item_type == "blob" else 0,
                }
            )
        return {"items": items, "truncated": bool(data.get("truncated"))}

    def get_readme(self, owner: str, repo: str, branch: str) -> dict[str, Any] | None:
        data = self._request(
            f"/repos/{quote(owner)}/{quote(repo)}/readme",
            params={"ref": branch},
            context="repository",
            allow_404=True,
        )
        if not data:
            return None
        return self._decode_content_payload(data, expected_path=None)

    def get_file(self, owner: str, repo: str, branch: str, path: str, max_bytes: int) -> dict[str, Any]:
        path = validate_repo_path(path)
        if is_binary_path(path):
            raise GitHubServiceError(
                415,
                "unsupported_file_type",
                "This file type is binary (for example an image or archive) and cannot be explained as text.",
            )
        data = self._request(
            f"/repos/{quote(owner)}/{quote(repo)}/contents/{quote(path, safe='/')}",
            params={"ref": branch},
            context="file",
        )
        if isinstance(data, list):
            raise GitHubServiceError(400, "is_directory", "That path is a folder, not a file.")
        if not isinstance(data, dict):
            raise GitHubServiceError(502, "github_bad_response", "GitHub returned an unexpected file response.")
        size = int(data.get("size") or 0)
        if size > max_bytes:
            raise GitHubServiceError(
                413,
                "file_too_large",
                f"This file is {size:,} bytes, which is above the analysis limit of {max_bytes:,} bytes.",
            )
        decoded = self._decode_content_payload(data, expected_path=path)
        if decoded.get("too_large"):
            raise GitHubServiceError(
                413, "file_too_large", "This file is too large to analyse safely."
            )
        return decoded

    def _decode_content_payload(
        self, data: dict[str, Any], expected_path: str | None
    ) -> dict[str, Any]:
        path = data.get("path") or expected_path or ""
        if expected_path and path != expected_path:
            raise GitHubServiceError(502, "github_bad_response", "GitHub returned a different file than requested.")
        size = int(data.get("size") or 0)
        if data.get("encoding") != "base64" or "content" not in data:
            # The contents API may omit content for large files.
            if data.get("download_url") or data.get("git_url"):
                return {"path": path, "text": "", "size": size, "binary": False, "too_large": True}
            raise GitHubServiceError(502, "github_bad_response", "GitHub returned no readable file content.")
        try:
            raw_bytes = base64.b64decode(data.get("content") or "", validate=False)
        except (binascii.Error, ValueError):
            raise GitHubServiceError(502, "github_bad_response", "GitHub returned invalid file content.") from None
        if b"\x00" in raw_bytes:
            return {"path": path, "text": "", "size": size, "binary": True, "too_large": False}
        try:
            text = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            text = raw_bytes.decode("utf-8", errors="replace")
        return {"path": path, "text": text, "size": size, "binary": False, "too_large": False}
