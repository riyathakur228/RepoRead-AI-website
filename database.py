"""SQLite persistence for RepoRead AI.

The schema follows the mid-term report:
  analysis_logs -> one row per submitted analysis
  file_summaries -> generated explanations for files
  analysis_outputs -> flow, setup guide and uncertainty notes

A few extra columns are included so that a saved analysis can be reopened
without re-fetching GitHub. All SQL uses parameter placeholders.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from flask import current_app


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _json_default(value: Any) -> Any:
    """Convert unordered containers to JSON-safe ordered containers."""
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    if isinstance(value, tuple):
        return list(value)
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def _json(value: Any, default: Any) -> str:
    return json.dumps(
        default if value is None else value,
        ensure_ascii=False,
        default=_json_default,
    )


@contextmanager
def get_db() -> Iterator[sqlite3.Connection]:
    """Open a short-lived connection with safe defaults."""
    db_path = current_app.config["DATABASE_PATH"]
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(app) -> None:
    """Create tables and indexes if they do not exist."""
    db_path = app.config["DATABASE_PATH"]
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS analysis_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                repo_url TEXT NOT NULL,
                owner TEXT NOT NULL,
                repo_name TEXT NOT NULL,
                branch TEXT,
                created_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'processing',
                description TEXT,
                primary_language TEXT,
                languages_json TEXT,
                file_count INTEGER NOT NULL DEFAULT 0,
                folder_count INTEGER NOT NULL DEFAULT 0,
                analysis_mode TEXT,
                error_code TEXT,
                error_message TEXT
            );

            CREATE TABLE IF NOT EXISTS file_summaries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                analysis_id INTEGER NOT NULL,
                file_path TEXT NOT NULL,
                summary_text TEXT NOT NULL,
                file_type TEXT,
                purpose TEXT,
                symbols_json TEXT,
                imports_json TEXT,
                related_files_json TEXT,
                importance_reason TEXT,
                confidence TEXT,
                is_ai INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (analysis_id) REFERENCES analysis_logs(id) ON DELETE CASCADE,
                UNIQUE (analysis_id, file_path)
            );

            CREATE TABLE IF NOT EXISTS analysis_outputs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                analysis_id INTEGER NOT NULL UNIQUE,
                execution_flow_json TEXT,
                setup_guide_text TEXT,
                warnings_json TEXT,
                tree_json TEXT,
                overview_json TEXT,
                important_files_json TEXT,
                setup_json TEXT,
                architecture_summary TEXT,
                ai_metadata_json TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (analysis_id) REFERENCES analysis_logs(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS chat_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                analysis_id INTEGER NOT NULL,
                role TEXT NOT NULL,
                message TEXT NOT NULL,
                references_json TEXT,
                confidence TEXT,
                role_mode TEXT,
                assumptions_json TEXT,
                unknowns_json TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (analysis_id) REFERENCES analysis_logs(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS pr_content (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                analysis_id INTEGER NOT NULL,
                module TEXT NOT NULL,
                tone TEXT NOT NULL DEFAULT 'professional',
                length TEXT NOT NULL DEFAULT 'standard',
                content TEXT NOT NULL,
                user_details TEXT,
                verified_facts_json TEXT,
                unknowns_json TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (analysis_id) REFERENCES analysis_logs(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_file_summaries_analysis
                ON file_summaries (analysis_id);
            CREATE INDEX IF NOT EXISTS idx_chat_messages_analysis
                ON chat_messages (analysis_id, id);
            CREATE INDEX IF NOT EXISTS idx_pr_content_analysis
                ON pr_content (analysis_id, id);
            CREATE INDEX IF NOT EXISTS idx_analysis_outputs_analysis
                ON analysis_outputs (analysis_id);
            CREATE INDEX IF NOT EXISTS idx_analysis_logs_created
                ON analysis_logs (created_at DESC);
            """
        )
        _ensure_columns(conn)
        conn.commit()


def _ensure_columns(conn: sqlite3.Connection) -> None:
    """Small forward-compatible migration for databases created by older runs."""
    additions = {
        "analysis_logs": {
            "description": "TEXT",
            "primary_language": "TEXT",
            "languages_json": "TEXT",
            "file_count": "INTEGER NOT NULL DEFAULT 0",
            "folder_count": "INTEGER NOT NULL DEFAULT 0",
            "analysis_mode": "TEXT",
            "error_code": "TEXT",
            "error_message": "TEXT",
        },
        "file_summaries": {
            "purpose": "TEXT",
            "symbols_json": "TEXT",
            "imports_json": "TEXT",
            "related_files_json": "TEXT",
            "importance_reason": "TEXT",
            "confidence": "TEXT",
            "is_ai": "INTEGER NOT NULL DEFAULT 0",
            "updated_at": "TEXT",
            "detail_level": "TEXT",
        },
        "analysis_outputs": {
            "tree_json": "TEXT",
            "overview_json": "TEXT",
            "important_files_json": "TEXT",
            "setup_json": "TEXT",
            "architecture_summary": "TEXT",
            "ai_metadata_json": "TEXT",
            "repo_context_json": "TEXT",
        },
        "chat_messages": {
            "role_mode": "TEXT",
            "assumptions_json": "TEXT",
            "unknowns_json": "TEXT",
        },
    }
    for table, columns in additions.items():
        existing = {
            row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
        }
        for column, definition in columns.items():
            if column not in existing:
                # Column and table names are from the static mapping above, not user input.
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def create_analysis(owner: str, repo_name: str, repo_url: str, branch: str | None = None) -> int:
    with get_db() as conn:
        cursor = conn.execute(
            """
            INSERT INTO analysis_logs
                (repo_url, owner, repo_name, branch, created_at, status)
            VALUES (?, ?, ?, ?, ?, 'processing')
            """,
            (repo_url, owner, repo_name, branch, utc_now()),
        )
        return int(cursor.lastrowid)


def mark_analysis_failed(analysis_id: int, code: str, message: str) -> None:
    with get_db() as conn:
        conn.execute(
            """
            UPDATE analysis_logs
            SET status = 'failed', error_code = ?, error_message = ?
            WHERE id = ?
            """,
            (code, message, analysis_id),
        )


def save_analysis(
    analysis_id: int,
    *,
    overview: dict[str, Any],
    tree: dict[str, Any],
    important_files: list[dict[str, Any]],
    execution_flow: dict[str, Any],
    setup_guide: dict[str, Any],
    setup_guide_text: str,
    warnings: list[dict[str, Any]],
    file_summaries: list[dict[str, Any]],
    ai_metadata: dict[str, Any],
    repo_context: dict[str, Any] | None = None,
) -> None:
    """Save all generated results and mark the log completed in one transaction."""
    now = utc_now()
    languages = overview.get("languages", {})
    with get_db() as conn:
        conn.execute(
            """
            UPDATE analysis_logs
            SET branch = ?, description = ?, primary_language = ?,
                languages_json = ?, file_count = ?, folder_count = ?,
                analysis_mode = ?, status = 'completed',
                error_code = NULL, error_message = NULL
            WHERE id = ?
            """,
            (
                overview.get("default_branch"),
                overview.get("description"),
                overview.get("primary_language"),
                _json(languages, {}),
                int(overview.get("file_count") or 0),
                int(overview.get("folder_count") or 0),
                overview.get("analysis_mode", "heuristic"),
                analysis_id,
            ),
        )

        conn.execute(
            """
            INSERT INTO analysis_outputs
                (analysis_id, execution_flow_json, setup_guide_text, warnings_json,
                 tree_json, overview_json, important_files_json, setup_json,
                 architecture_summary, ai_metadata_json, repo_context_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(analysis_id) DO UPDATE SET
                execution_flow_json = excluded.execution_flow_json,
                setup_guide_text = excluded.setup_guide_text,
                warnings_json = excluded.warnings_json,
                tree_json = excluded.tree_json,
                overview_json = excluded.overview_json,
                important_files_json = excluded.important_files_json,
                setup_json = excluded.setup_json,
                architecture_summary = excluded.architecture_summary,
                ai_metadata_json = excluded.ai_metadata_json,
                repo_context_json = excluded.repo_context_json,
                created_at = excluded.created_at
            """,
            (
                analysis_id,
                _json(execution_flow, {}),
                setup_guide_text,
                _json(warnings, []),
                _json(tree, {}),
                _json(overview, {}),
                _json(important_files, []),
                _json(setup_guide, {}),
                overview.get("architecture_summary"),
                _json(ai_metadata, {}),
                _json(repo_context, {}),
                now,
            ),
        )

        for item in file_summaries:
            _upsert_file_summary(conn, analysis_id, item, now)


def upsert_file_summary(analysis_id: int, summary: dict[str, Any]) -> None:
    with get_db() as conn:
        _upsert_file_summary(conn, analysis_id, summary, utc_now())


def _upsert_file_summary(
    conn: sqlite3.Connection, analysis_id: int, item: dict[str, Any], now: str
) -> None:
    conn.execute(
        """
        INSERT INTO file_summaries
            (analysis_id, file_path, summary_text, file_type, purpose,
             symbols_json, imports_json, related_files_json, importance_reason,
             confidence, is_ai, updated_at, detail_level)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(analysis_id, file_path) DO UPDATE SET
            summary_text = excluded.summary_text,
            file_type = excluded.file_type,
            purpose = excluded.purpose,
            symbols_json = excluded.symbols_json,
            imports_json = excluded.imports_json,
            related_files_json = excluded.related_files_json,
            importance_reason = excluded.importance_reason,
            confidence = excluded.confidence,
            is_ai = excluded.is_ai,
            updated_at = excluded.updated_at,
            detail_level = excluded.detail_level
        """,
        (
            analysis_id,
            item.get("path", ""),
            item.get("summary", ""),
            item.get("file_type", "unknown"),
            item.get("purpose", ""),
            _json(item.get("important_symbols"), []),
            _json(item.get("imports"), []),
            _json(item.get("related_files"), []),
            item.get("importance_reason", ""),
            item.get("confidence", "medium"),
            1 if item.get("is_ai") else 0,
            now,
            item.get("detail_level", "brief"),
        ),
    )


def get_analysis(analysis_id: int) -> dict[str, Any] | None:
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM analysis_logs WHERE id = ?", (analysis_id,)
        ).fetchone()
        return dict(row) if row else None


def get_outputs(analysis_id: int) -> dict[str, Any] | None:
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM analysis_outputs WHERE analysis_id = ?", (analysis_id,)
        ).fetchone()
        return dict(row) if row else None


def get_repo_context(analysis_id: int) -> dict[str, Any] | None:
    """Return the bounded repository context captured during the analysis."""
    outputs = get_outputs(analysis_id)
    if not outputs:
        return None
    raw = outputs.get("repo_context_json")
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
    return value if isinstance(value, dict) else None


def replace_repo_context(analysis_id: int, context: dict[str, Any]) -> None:
    """Attach or refresh repository context on an existing analysis."""
    with get_db() as conn:
        conn.execute(
            "UPDATE analysis_outputs SET repo_context_json = ? WHERE analysis_id = ?",
            (_json(context, {}), analysis_id),
        )


def get_file_summary(analysis_id: int, file_path: str) -> dict[str, Any] | None:
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT * FROM file_summaries
            WHERE analysis_id = ? AND file_path = ?
            """,
            (analysis_id, file_path),
        ).fetchone()
    if not row:
        return None
    item = dict(row)
    item["symbols"] = json.loads(item.pop("symbols_json") or "[]")
    item["imports"] = json.loads(item.pop("imports_json") or "[]")
    item["related_files"] = json.loads(item.pop("related_files_json") or "[]")
    item["is_ai"] = bool(item.get("is_ai"))
    item["summary"] = item.pop("summary_text")
    return item


def list_history(
    limit: int = 100, offset: int = 0, query: str | None = None
) -> tuple[list[dict[str, Any]], int]:
    """Return saved analyses, newest first, optionally filtered by a search term."""
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    term = (query or "").strip()
    where = ""
    params: list[Any] = []
    if term:
        where = (
            " WHERE (l.owner LIKE ? OR l.repo_name LIKE ? OR l.repo_url LIKE ? "
            "OR l.description LIKE ? OR l.primary_language LIKE ? OR l.branch LIKE ?)"
        )
        like = f"%{term}%"
        params = [like] * 6
    with get_db() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) AS n FROM analysis_logs l{where}", params
        ).fetchone()["n"]
        rows = conn.execute(
            f"""
            SELECT l.id, l.repo_url, l.owner, l.repo_name, l.branch, l.created_at,
                   l.status, l.description, l.primary_language, l.file_count,
                   l.folder_count, l.analysis_mode, l.error_code, l.error_message
            FROM analysis_logs l
            {where}
            ORDER BY l.created_at DESC, l.id DESC
            LIMIT ? OFFSET ?
            """,
            [*params, limit, offset],
        ).fetchall()
    return [dict(row) for row in rows], int(total)


def delete_analysis(analysis_id: int) -> bool:
    """Delete one analysis and every row that belongs to it.

    The child tables use ON DELETE CASCADE, but they are removed explicitly so
    the operation also works on databases created before foreign keys were
    enforced.
    """
    with get_db() as conn:
        conn.execute("DELETE FROM file_summaries WHERE analysis_id = ?", (analysis_id,))
        conn.execute("DELETE FROM analysis_outputs WHERE analysis_id = ?", (analysis_id,))
        conn.execute("DELETE FROM chat_messages WHERE analysis_id = ?", (analysis_id,))
        conn.execute("DELETE FROM pr_content WHERE analysis_id = ?", (analysis_id,))
        cursor = conn.execute("DELETE FROM analysis_logs WHERE id = ?", (analysis_id,))
        return cursor.rowcount > 0


def save_chat_message(
    analysis_id: int,
    role: str,
    message: str,
    references: list[Any] | None = None,
    confidence: str | None = None,
    role_mode: str | None = None,
    assumptions: list[str] | None = None,
    unknowns: list[str] | None = None,
) -> None:
    """Append one turn of the repository conversation.

    ``references`` may be a list of paths or a list of
    ``{"path": ..., "type": "file" | "folder"}`` objects.
    """
    stored: list[dict[str, Any]] = []
    for item in references or []:
        if isinstance(item, dict) and item.get("path"):
            stored.append({"path": str(item["path"]), "type": item.get("type") or "file"})
        elif isinstance(item, str) and item:
            stored.append({"path": item, "type": "file"})
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO chat_messages
                (analysis_id, role, message, references_json, confidence,
                 role_mode, assumptions_json, unknowns_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                analysis_id,
                role,
                message,
                _json(stored, []),
                confidence,
                role_mode,
                _json(assumptions, []),
                _json(unknowns, []),
                utc_now(),
            ),
        )


def get_chat_messages(analysis_id: int, limit: int = 40) -> list[dict[str, Any]]:
    """Return the most recent turns of the repository conversation."""
    limit = max(1, min(int(limit or 40), 200))
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT id, analysis_id, role, message, references_json, confidence,
                   role_mode, assumptions_json, unknowns_json, created_at
            FROM chat_messages
            WHERE analysis_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (analysis_id, limit),
        ).fetchall()
    items = []
    for row in rows:
        item = dict(row)
        raw = json.loads(item.pop("references_json") or "[]")
        paths: list[str] = []
        kinds: dict[str, str] = {}
        for entry in raw if isinstance(raw, list) else []:
            if isinstance(entry, dict) and entry.get("path"):
                paths.append(str(entry["path"]))
                kinds[str(entry["path"])] = str(entry.get("type") or "file")
            elif isinstance(entry, str) and entry:
                paths.append(entry)
                kinds[entry] = "file"
        item["references"] = paths
        item["reference_kinds"] = kinds
        for key, target in (("assumptions_json", "assumptions"), ("unknowns_json", "unknown")):
            try:
                parsed = json.loads(item.pop(key) or "[]")
            except (json.JSONDecodeError, TypeError):
                parsed = []
            item[target] = parsed if isinstance(parsed, list) else []
        items.append(item)
    items.reverse()
    return items


def clear_chat_messages(analysis_id: int) -> None:
    """Remove the conversation for one analysis (used when a chat is restarted)."""
    with get_db() as conn:
        conn.execute("DELETE FROM chat_messages WHERE analysis_id = ?", (analysis_id,))


def create_pr_content(
    analysis_id: int,
    *,
    module: str,
    tone: str,
    length: str,
    content: str,
    user_details: str = "",
    verified_facts: list[str] | None = None,
    unknowns: list[str] | None = None,
) -> int:
    now = utc_now()
    with get_db() as conn:
        cursor = conn.execute(
            """
            INSERT INTO pr_content
                (analysis_id, module, tone, length, content, user_details,
                 verified_facts_json, unknowns_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                analysis_id,
                module,
                tone,
                length,
                content,
                user_details,
                _json(verified_facts, []),
                _json(unknowns, []),
                now,
                now,
            ),
        )
        return int(cursor.lastrowid)


def list_pr_content(analysis_id: int, limit: int = 50) -> list[dict[str, Any]]:
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT id, analysis_id, module, tone, length, content, user_details,
                   verified_facts_json, unknowns_json, created_at, updated_at
            FROM pr_content WHERE analysis_id = ? ORDER BY id DESC LIMIT ?
            """,
            (analysis_id, max(1, min(limit, 100))),
        ).fetchall()
    return [_deserialize_pr(dict(row)) for row in rows]


def get_pr_content(content_id: int) -> dict[str, Any] | None:
    with get_db() as conn:
        row = conn.execute("SELECT * FROM pr_content WHERE id = ?", (content_id,)).fetchone()
    return _deserialize_pr(dict(row)) if row else None


def update_pr_content(content_id: int, *, content: str | None = None, tone: str | None = None) -> bool:
    fields: list[str] = []
    params: list[Any] = []
    if content is not None:
        fields.append("content = ?")
        params.append(content)
    if tone is not None:
        fields.append("tone = ?")
        params.append(tone)
    if not fields:
        return False
    fields.append("updated_at = ?")
    params.append(utc_now())
    params.append(content_id)
    with get_db() as conn:
        cursor = conn.execute(
            f"UPDATE pr_content SET {', '.join(fields)} WHERE id = ?", params
        )
        return cursor.rowcount > 0


def delete_pr_content(content_id: int) -> bool:
    with get_db() as conn:
        cursor = conn.execute("DELETE FROM pr_content WHERE id = ?", (content_id,))
        return cursor.rowcount > 0


def _deserialize_pr(item: dict[str, Any]) -> dict[str, Any]:
    for key, target in (("verified_facts_json", "verified_facts"), ("unknowns_json", "unknown")):
        try:
            parsed = json.loads(item.pop(key) or "[]")
        except (json.JSONDecodeError, TypeError):
            parsed = []
        item[target] = parsed if isinstance(parsed, list) else []
    return item


def history_stats() -> dict[str, int]:
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed,
                COUNT(DISTINCT owner || '/' || repo_name) AS repositories
            FROM analysis_logs
            """
        ).fetchone()
    return {
        "total": int(row["total"] or 0),
        "completed": int(row["completed"] or 0),
        "repositories": int(row["repositories"] or 0),
    } 
