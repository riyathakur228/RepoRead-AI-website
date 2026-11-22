"""Client for the local Gemini sidecar that uses @google/genai.

The Flask app remains the only server the browser talks to. This client starts
(or reuses) a loopback-only Node service and proxies grounded requests to it.
No key is ever written to a response, log, or the frontend.
"""

from __future__ import annotations

import atexit
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import requests

BASE_DIR = Path(__file__).resolve().parents[1]
SERVICE_DIR = BASE_DIR / "gemini-service"

_START_LOCK = threading.Lock()
_PROCESS: subprocess.Popen[bytes] | None = None


class GeminiServiceError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class GeminiClient:
    def __init__(self, config: dict[str, Any]) -> None:
        self.api_key = str(config.get("GEMINI_API_KEY") or "").strip()
        self.model = str(config.get("GEMINI_MODEL") or "gemini-2.5-flash").strip()
        self.base_url = str(
            config.get("GEMINI_SERVICE_URL") or "http://127.0.0.1:5051"
        ).strip().rstrip("/")
        self.port = int(config.get("GEMINI_SERVICE_PORT") or 5051)
        self.timeout = int(config.get("GEMINI_REQUEST_TIMEOUT") or 120)
        self.autostart = bool(config.get("GEMINI_SERVICE_AUTOSTART", True))
        self.node_bin = str(config.get("GEMINI_NODE_BIN") or "").strip()

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def public_status(self) -> dict[str, Any]:
        return {
            "configured": self.configured,
            "model": self.model if self.configured else None,
            "service": "node-@google/genai",
            "autostart": self.autostart and self._loopback(),
            "runtime": "available" if self._find_node() else "missing",
        }

    def _loopback(self) -> bool:
        try:
            host = (urlsplit(self.base_url).hostname or "").lower()
        except ValueError:
            return False
        return host in {"127.0.0.1", "localhost", "::1"}

    def _find_node(self) -> str | None:
        if self.node_bin:
            return self.node_bin if Path(self.node_bin).exists() else None
        found = shutil.which("node")
        if found:
            return found
        # Portable runtimes used for local development (git-ignored .tools dir).
        # The project may live inside a workspace folder, so check both the app
        # directory and its parent.
        patterns = (
            ".tools/node-*/node.exe",
            ".tools/node-*/bin/node.exe",
            ".tools/node-*/bin/node",
            ".tools/*/nodejs_wheel/node.exe",
            ".tools/*/bin/node.exe",
            ".tools/*/bin/node",
        )
        for root in dict.fromkeys((BASE_DIR, BASE_DIR.parent)):
            for pattern in patterns:
                for candidate in sorted(root.glob(pattern), reverse=True):
                    if candidate.is_file():
                        return str(candidate)
        return None

    def _health(self, timeout: float) -> bool:
        try:
            response = requests.get(f"{self.base_url}/health", timeout=timeout)
            return response.ok and response.json().get("status") == "ok"
        except (requests.RequestException, ValueError, AttributeError):
            return False

    def _spawn(self) -> None:
        node = self._find_node()
        if not node:
            raise GeminiServiceError(
                503,
                "gemini_runtime_missing",
                "Node.js 22+ is required for the @google/genai service. Install Node or set GEMINI_NODE_BIN.",
            )
        if not (SERVICE_DIR / "node_modules" / "@google" / "genai").is_dir():
            raise GeminiServiceError(
                503,
                "gemini_sdk_missing",
                "Run 'npm install' inside the gemini-service folder to install @google/genai.",
            )
        env = os.environ.copy()
        env["GEMINI_API_KEY"] = self.api_key
        env["GEMINI_MODEL"] = self.model
        env["GEMINI_SERVICE_PORT"] = str(self.port)
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            process = subprocess.Popen(
                [node, "server.mjs"],
                cwd=str(SERVICE_DIR),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=flags,
            )
        except OSError:
            raise GeminiServiceError(
                503,
                "gemini_service_unavailable",
                "The Gemini service could not be started on this machine.",
            ) from None
        global _PROCESS
        _PROCESS = process
        atexit.register(_stop_process)

    def ensure_running(self) -> None:
        if self._health(0.6):
            return
        if not self.configured:
            raise GeminiServiceError(
                503,
                "gemini_key_missing",
                "GEMINI_API_KEY is not configured. Add it to .env.local in the project root and restart the app.",
            )
        if not self.autostart or not self._loopback():
            raise GeminiServiceError(
                503,
                "gemini_service_unavailable",
                "The Gemini service is not reachable. Start it with 'npm start' in the gemini-service folder.",
            )
        with _START_LOCK:
            if self._health(0.6):
                return
            self._spawn()
            for _ in range(48):  # up to ~12 seconds
                if self._health(0.25):
                    return
                if _PROCESS and _PROCESS.poll() is not None:
                    break
                time.sleep(0.25)
        raise GeminiServiceError(
            503,
            "gemini_service_unavailable",
            "The Gemini service did not become ready. Check that Node.js 22+ and @google/genai are installed.",
        )

    def post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        self.ensure_running()
        try:
            response = requests.post(
                f"{self.base_url}{path}", json=payload, timeout=self.timeout
            )
        except requests.Timeout:
            raise GeminiServiceError(504, "gemini_timeout", "Gemini did not respond in time.") from None
        except requests.RequestException:
            raise GeminiServiceError(
                503, "gemini_service_unavailable", "The Gemini service could not be reached."
            ) from None
        try:
            data = response.json()
        except ValueError:
            raise GeminiServiceError(502, "gemini_bad_response", "The Gemini service returned an unreadable response.") from None
        if not response.ok:
            info = data.get("error") if isinstance(data, dict) else None
            info = info if isinstance(info, dict) else {}
            raise GeminiServiceError(
                response.status_code,
                str(info.get("code") or "gemini_error"),
                str(info.get("message") or "Gemini could not complete this request."),
            )
        return data if isinstance(data, dict) else {}

    def ask(
        self,
        *,
        question: str,
        role: str,
        repo_context: dict[str, Any],
        chat_history: list[dict[str, str]],
    ) -> dict[str, Any]:
        return self.post(
            "/ask",
            {
                "question": question,
                "role": role,
                "repoContext": repo_context,
                "chatHistory": chat_history,
            },
        )

    def generate_pr(
        self,
        *,
        module: str,
        tone: str,
        length: str,
        repo_context: dict[str, Any],
        user_details: str,
    ) -> dict[str, Any]:
        return self.post(
            "/pr/generate",
            {
                "module": module,
                "tone": tone,
                "length": length,
                "repoContext": repo_context,
                "userDetails": user_details,
            },
        )


def _stop_process() -> None:
    global _PROCESS
    if _PROCESS and _PROCESS.poll() is None:
        _PROCESS.terminate()
        try:
            _PROCESS.wait(timeout=3)
        except subprocess.TimeoutExpired:
            _PROCESS.kill()
    _PROCESS = None
